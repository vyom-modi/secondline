"""Model providers behind one tool-calling loop: `anthropic` (native tool use), `openai_compat` (native tools, with a
prompt-protocol fallback for endpoints that reject the tools parameter), `mock` (the rules reviewer).

The loop is the agent: the model calls tools until it calls `submit_review`. The caller supplies `on_tool`, which
executes a tool and returns its JSON result (and records the trace). When the call budget is spent, the model is
told so and asked to submit; if it still does not, the review is recorded as an error, never invented.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from .config import settings
from .models import VerdictDraft
from .telemetry import model_span
from .tools import anthropic_tools, openai_tools, tool_manual

OnTool = Callable[[str, dict], dict]
OnUsage = Callable[[int, int, int], None]  # input_tokens, output_tokens, ms

_PRICES = {  # USD per million tokens, Anthropic first-party; free tiers are 0 via settings
    "claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50),
    "claude-opus-5": (5.0, 25.0), "claude-sonnet-5": (2.0, 10.0),
}



def _timeout() -> float:
    """Seconds to wait for one model call. 600 by default; a slow self-hosted model needs more (SECONDLINE_LLM_TIMEOUT)."""
    return float(os.environ.get("SECONDLINE_LLM_TIMEOUT", "600"))

def price_for(model: str) -> tuple[float, float]:
    return _PRICES.get(model, (settings.price_in_per_mtok, settings.price_out_per_mtok))


@dataclass
class LoopResult:
    verdict: VerdictDraft | None
    rounds: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    forced_submit: bool = False
    protocol: str = "native"  # native | prompt | none
    error: str | None = None
    final_text: str = ""
    notes: list[str] = field(default_factory=list)


BUDGET_MESSAGE = ("You have used your tool-call budget. Do not call any other tool. Call submit_review now with your best "
                  "verdict from what you have already read; if you could not verify something, say so in observations.")


def _parse_verdict(args: dict) -> VerdictDraft:
    return VerdictDraft.model_validate(args)


def _json_from_text(text: str) -> dict | None:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\n?", "", t)
        t = re.sub(r"\n?```$", "", t)
    i, j = t.find("{"), t.rfind("}")
    if i < 0 or j <= i:
        return None
    try:
        return json.loads(t[i : j + 1])
    except json.JSONDecodeError:
        return None


# =========================================================================== anthropic


def run_anthropic(system: str, user: str, on_tool: OnTool, on_usage: OnUsage, max_calls: int, model: str | None = None,
                  max_tokens: int = 8000) -> LoopResult:
    import anthropic

    model = model or settings.model
    client = anthropic.Anthropic()
    tools = anthropic_tools()
    messages: list[dict] = [{"role": "user", "content": user}]
    res = LoopResult(verdict=None)
    calls = 0
    nudges = 0
    while True:
        t0 = time.time()
        with model_span("anthropic", model, "review_turn"):
            try:
                resp = client.messages.create(model=model, max_tokens=max_tokens, system=system, messages=messages, tools=tools,
                                              tool_choice={"type": "auto"})
            except anthropic.RateLimitError as e:
                res.error = f"rate limited (retry after {e.response.headers.get('retry-after', '?')}s)"
                return res
            except anthropic.APIStatusError as e:
                res.error = f"model API error {e.status_code}: {e.message}"
                return res
            except anthropic.APIConnectionError:
                res.error = "could not reach the model API"
                return res
        ms = int((time.time() - t0) * 1000)
        res.rounds += 1
        res.input_tokens += resp.usage.input_tokens
        res.output_tokens += resp.usage.output_tokens
        on_usage(resp.usage.input_tokens, resp.usage.output_tokens, ms)
        if resp.stop_reason == "refusal":
            res.error = "the model declined this request"
            return res
        if resp.stop_reason == "max_tokens":
            res.error = "the output was cut off (max_tokens)"
            return res
        messages.append({"role": "assistant", "content": resp.content})
        tool_uses = [b for b in resp.content if b.type == "tool_use"]
        texts = [b.text for b in resp.content if b.type == "text"]
        if texts:
            res.final_text = texts[-1]
        if not tool_uses:
            parsed = _json_from_text(res.final_text) if res.final_text else None
            if parsed:
                try:
                    res.verdict = _parse_verdict(parsed)
                    res.notes.append("verdict was returned as text, not via submit_review")
                    return res
                except Exception:
                    pass
            if nudges >= 1:
                res.error = "the model stopped without calling submit_review"
                return res
            nudges += 1
            messages.append({"role": "user", "content": "Please finish by calling the submit_review tool with your verdict."})
            continue
        results = []
        for tu in tool_uses:
            args = tu.input if isinstance(tu.input, dict) else json.loads(tu.input)
            if tu.name == "submit_review":
                try:
                    res.verdict = _parse_verdict(args)
                    results.append({"type": "tool_result", "tool_use_id": tu.id, "content": json.dumps({"submitted": True})})
                    messages.append({"role": "user", "content": results})
                    return res
                except Exception as e:
                    results.append({"type": "tool_result", "tool_use_id": tu.id, "is_error": True,
                                    "content": f"verdict did not validate: {str(e)[:600]}. Fix the fields and call submit_review again."})
                    continue
            calls += 1
            out = on_tool(tu.name, args)
            results.append({"type": "tool_result", "tool_use_id": tu.id, "content": json.dumps(out, default=str)[:12000], "is_error": "error" in out})
        messages.append({"role": "user", "content": results})
        if calls >= max_calls and not res.forced_submit:
            res.forced_submit = True
            messages.append({"role": "user", "content": BUDGET_MESSAGE})
            tools = [t for t in anthropic_tools() if t["name"] == "submit_review"]


# =========================================================================== openai-compatible


def _openai_client():
    from openai import OpenAI

    if not settings.openai_base_url:
        raise RuntimeError("OPENAI_BASE_URL is not set")
    if settings.openai_api_key:
        return OpenAI(base_url=settings.openai_base_url, api_key=settings.openai_api_key, timeout=_timeout(), max_retries=1)
    import httpx

    def _strip_auth(request: httpx.Request) -> None:  # anonymous tiers reject any Authorization header
        request.headers.pop("authorization", None)

    return OpenAI(base_url=settings.openai_base_url, api_key="anonymous", max_retries=1,
                  http_client=httpx.Client(event_hooks={"request": [_strip_auth]}, timeout=httpx.Timeout(_timeout(), connect=20.0)))


def run_openai_compat(system: str, user: str, on_tool: OnTool, on_usage: OnUsage, max_calls: int, model: str | None = None,
                      max_tokens: int = 8000, force_prompt_protocol: bool = False) -> LoopResult:
    from openai import APIConnectionError, APIStatusError, BadRequestError, NotFoundError, RateLimitError

    model = model or settings.model
    client = _openai_client()
    res = LoopResult(verdict=None)
    protocol = "prompt" if force_prompt_protocol else "native"

    def chat(messages, tools=None, tool_choice="auto"):
        kwargs = {"model": model, "messages": messages, "max_tokens": max_tokens}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = tool_choice
        return client.chat.completions.create(**kwargs)

    def call(messages, tools):
        nonlocal protocol
        t0 = time.time()
        with model_span("openai_compat", model, "review_turn"):
            try:
                resp = chat(messages, tools if protocol == "native" else None)
            except (BadRequestError, NotFoundError) as e:
                if protocol == "native" and tools:
                    res.notes.append(f"endpoint rejected native tools ({str(e)[:80]}); switched to the prompt protocol")
                    protocol = "prompt"
                    return None
                raise RuntimeError(f"model API error {e.status_code}: {e.message}") from e
            except RateLimitError as e:
                raise RuntimeError(f"rate limited by {settings.openai_base_url} (retry after {e.response.headers.get('retry-after', '?')}s)") from e
            except APIStatusError as e:
                raise RuntimeError(f"model API error {e.status_code}: {e.message}") from e
            except APIConnectionError as e:
                raise RuntimeError(f"could not reach {settings.openai_base_url}") from e
        ms = int((time.time() - t0) * 1000)
        res.rounds += 1
        u = getattr(resp, "usage", None)
        pin, pout = (u.prompt_tokens or 0, u.completion_tokens or 0) if u else (0, 0)
        res.input_tokens += pin
        res.output_tokens += pout
        on_usage(pin, pout, ms)
        return resp

    # ---- native tools ------------------------------------------------------------------------
    calls = 0
    try:
        if protocol == "native":
            messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
            tools = openai_tools()
            nudges = 0
            while protocol == "native":
                resp = call(messages, tools)
                if resp is None:
                    break  # fell back
                choice = resp.choices[0]
                if choice.finish_reason == "length":
                    res.error = "the output was cut off (max_tokens)"
                    return res
                msg = choice.message
                res.final_text = msg.content or res.final_text
                tcs = msg.tool_calls or []
                assistant_entry = {"role": "assistant", "content": msg.content or ""}
                if tcs:
                    assistant_entry["tool_calls"] = [
                        {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"}} for tc in tcs
                    ]
                messages.append(assistant_entry)
                if not tcs:
                    parsed = _json_from_text(msg.content or "")
                    if parsed and "agrees_with_disposition" in parsed:
                        try:
                            res.verdict = _parse_verdict(parsed)
                            res.notes.append("verdict was returned as text, not via submit_review")
                            res.protocol = "native"
                            return res
                        except Exception:
                            pass
                    if nudges >= 1:
                        res.error = "the model stopped without calling submit_review"
                        res.protocol = "native"
                        return res
                    nudges += 1
                    messages.append({"role": "user", "content": "Please finish by calling the submit_review tool with your verdict."})
                    continue
                for tc in tcs:
                    try:
                        args = json.loads(tc.function.arguments or "{}")
                    except json.JSONDecodeError:
                        messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps({"error": "arguments were not valid JSON"})})
                        continue
                    if tc.function.name == "submit_review":
                        try:
                            res.verdict = _parse_verdict(args)
                            res.protocol = "native"
                            return res
                        except Exception as e:
                            messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps({"error": f"verdict did not validate: {str(e)[:600]}. Fix the fields and call submit_review again."})})
                            continue
                    calls += 1
                    out = on_tool(tc.function.name, args)
                    messages.append({"role": "tool", "tool_call_id": tc.id, "content": json.dumps(out, default=str)[:12000]})
                if calls >= max_calls and not res.forced_submit:
                    res.forced_submit = True
                    messages.append({"role": "user", "content": BUDGET_MESSAGE})
                    tools = [t for t in openai_tools() if t["function"]["name"] == "submit_review"]

        # ---- prompt protocol ----------------------------------------------------------------------
        res.protocol = "prompt"
        proto_system = system + (
            "\n\nTOOLS. You do not have native tool calling here. To call a tool, reply with ONLY a JSON object:\n"
            '{"tool": "<name>", "arguments": {...}}\n'
            "One tool per reply, no prose around it. I will reply with the tool's result as JSON. When you are done, call\n"
            '{"tool": "submit_review", "arguments": {<the verdict fields>}}.\nAvailable tools:\n' + tool_manual()
        )
        messages = [{"role": "system", "content": proto_system}, {"role": "user", "content": user}]
        bad = 0
        while True:
            resp = call(messages, None)
            choice = resp.choices[0]
            if choice.finish_reason == "length":
                res.error = "the output was cut off (max_tokens)"
                return res
            text = choice.message.content or ""
            res.final_text = text
            messages.append({"role": "assistant", "content": text})
            parsed = _json_from_text(text)
            if not parsed or "tool" not in parsed:
                if parsed and "agrees_with_disposition" in parsed:
                    try:
                        res.verdict = _parse_verdict(parsed)
                        return res
                    except Exception:
                        pass
                bad += 1
                if bad > 2:
                    res.error = "the model did not follow the tool protocol"
                    return res
                messages.append({"role": "user", "content": 'Reply with exactly one JSON object of the form {"tool": name, "arguments": {...}}.'})
                continue
            name, args = parsed.get("tool"), parsed.get("arguments") or {}
            if name == "submit_review":
                try:
                    res.verdict = _parse_verdict(args)
                    return res
                except Exception as e:
                    messages.append({"role": "user", "content": json.dumps({"tool_result": {"error": f"verdict did not validate: {str(e)[:600]}"}})})
                    continue
            calls += 1
            out = on_tool(name, args)
            messages.append({"role": "user", "content": "TOOL RESULT " + name + ":\n" + json.dumps(out, default=str)[:12000]})
            if calls >= max_calls and not res.forced_submit:
                res.forced_submit = True
                messages.append({"role": "user", "content": BUDGET_MESSAGE})
    except RuntimeError as e:
        res.error = str(e)
        return res
