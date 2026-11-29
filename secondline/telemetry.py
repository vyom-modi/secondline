"""Optional OpenTelemetry. No-op unless OTEL_EXPORTER_OTLP_ENDPOINT is set (Langfuse, Phoenix, any OTLP/HTTP)."""

from __future__ import annotations

import os
from contextlib import contextmanager

_tracer = None
_configured = False


def _setup():
    global _tracer, _configured
    if _configured:
        return
    _configured = True
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") and not os.environ.get("SECONDLINE_OTEL_INMEMORY"):
        return
    from opentelemetry import trace
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "secondline"}))
    if os.environ.get("SECONDLINE_OTEL_INMEMORY"):
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

        global memory_exporter
        memory_exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(memory_exporter))
    else:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    _tracer = trace.get_tracer("secondline")


memory_exporter = None


@contextmanager
def span(name: str, **attrs):
    _setup()
    if _tracer is None:
        yield None
        return
    with _tracer.start_as_current_span(name) as s:
        for k, v in attrs.items():
            if v is not None:
                s.set_attribute(k, v)
        yield s


@contextmanager
def model_span(provider: str, model: str, kind: str):
    with span("gen_ai.chat", **{"gen_ai.system": provider, "gen_ai.request.model": model, "secondline.call_kind": kind}) as s:
        yield s
