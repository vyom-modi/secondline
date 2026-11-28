"""Runtime settings, read once from the environment (and from a gitignored .env next to the repo root)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class Settings:
    llm_provider: str  # mock | anthropic | openai_compat
    model: str
    openai_base_url: str | None
    openai_api_key: str | None
    data_dir: Path
    policy_path: Path
    casebook_path: Path
    qdrant_url: str | None  # None -> embedded Qdrant on disk under data_dir
    embedder: str  # fastembed | hash
    max_tool_calls: int  # per review, before the reviewer is forced to submit
    concurrency: int  # parallel reviews in a run (free tiers: keep at 1-2)
    tools_via: str  # inprocess | mcp (the agent talks to the MCP server over stdio)
    quote_threshold: int  # rapidfuzz partial ratio below which a clause quote is "unbound"
    price_in_per_mtok: float  # USD, for the cost column; 0 for free tiers
    price_out_per_mtok: float

    @property
    def app_db(self) -> Path:
        return self.data_dir / "secondline.sqlite"

    @property
    def checkpoint_db(self) -> Path:
        return self.data_dir / "checkpoints.sqlite"

    @property
    def qdrant_path(self) -> Path:
        return self.data_dir / "qdrant"


def load_settings() -> Settings:
    _load_dotenv()
    data_dir = Path(os.environ.get("SECONDLINE_DATA_DIR", ROOT / "data"))
    data_dir.mkdir(parents=True, exist_ok=True)
    return Settings(
        llm_provider=os.environ.get("LLM_PROVIDER", "mock").lower(),
        model=os.environ.get("SECONDLINE_MODEL", "claude-opus-5-5"),
        openai_base_url=os.environ.get("OPENAI_BASE_URL"),
        openai_api_key=os.environ.get("OPENAI_API_KEY"),
        data_dir=data_dir,
        policy_path=Path(os.environ.get("SECONDLINE_POLICY", ROOT / "policy" / "northgate_fcc_policy.md")),
        casebook_path=Path(os.environ.get("SECONDLINE_CASEBOOK", ROOT / "demo" / "casebook.json")),
        qdrant_url=os.environ.get("QDRANT_URL") or None,
        embedder=os.environ.get("SECONDLINE_EMBEDDER", "fastembed").lower(),
        max_tool_calls=int(os.environ.get("SECONDLINE_MAX_TOOL_CALLS", "14")),
        concurrency=int(os.environ.get("SECONDLINE_CONCURRENCY", "2")),
        tools_via=os.environ.get("SECONDLINE_TOOLS_VIA", "inprocess").lower(),
        quote_threshold=int(os.environ.get("SECONDLINE_QUOTE_THRESHOLD", "90")),
        price_in_per_mtok=float(os.environ.get("SECONDLINE_PRICE_IN", "0")),
        price_out_per_mtok=float(os.environ.get("SECONDLINE_PRICE_OUT", "0")),
    )


settings = load_settings()
