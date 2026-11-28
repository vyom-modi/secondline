"""Parse the policy manual into clauses. Clause ids are the unit of citation everywhere else."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .config import settings
from .models import Clause

_H2 = re.compile(r"^## (.+)$")
_H3 = re.compile(r"^### ([A-Z]{2,4}-\d+\.\d+) (.+)$")
_APP = re.compile(r"^## Appendix ([A-Z]) — (.+)$")


@dataclass(frozen=True)
class Jurisdiction:
    name: str
    code: str
    rating: str  # Standard | Elevated | High


class Policy:
    def __init__(self, text: str):
        self.text = text
        self.version = self._version(text)
        self.clauses: list[Clause] = self._parse(text)
        self.by_id: dict[str, Clause] = {c.id: c for c in self.clauses}
        self.jurisdictions: dict[str, Jurisdiction] = self._parse_jurisdictions()
        self.correspondents: dict[str, str] = self._parse_correspondents()

    @staticmethod
    def _version(text: str) -> str:
        m = re.search(r"Version ([\d.]+)", text)
        return m.group(1) if m else "unknown"

    @staticmethod
    def _parse(text: str) -> list[Clause]:
        clauses: list[Clause] = []
        section = ""
        current: dict | None = None
        buf: list[str] = []

        def flush():
            nonlocal current, buf
            if current is not None:
                body = "\n".join(buf).strip()
                clauses.append(Clause(id=current["id"], section=current["section"], title=current["title"], text=body, order=len(clauses)))
            current, buf = None, []

        for line in text.splitlines():
            if (m := _APP.match(line)):
                flush()
                section = f"Appendix {m.group(1)}"
                current = {"id": f"APP-{m.group(1)}", "section": section, "title": m.group(2).strip()}
                continue
            if (m := _H2.match(line)):
                flush()
                section = m.group(1).strip()
                continue
            if (m := _H3.match(line)):
                flush()
                current = {"id": m.group(1), "section": section, "title": m.group(2).strip()}
                continue
            if current is not None:
                buf.append(line)
        flush()
        return clauses

    def _parse_jurisdictions(self) -> dict[str, Jurisdiction]:
        out: dict[str, Jurisdiction] = {}
        app = self.by_id.get("APP-A")
        if not app:
            return out
        for line in app.text.splitlines():
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) == 3 and cells[2] in {"Standard", "Elevated", "High"}:
                out[cells[1]] = Jurisdiction(name=cells[0], code=cells[1], rating=cells[2])
        return out

    def _parse_correspondents(self) -> dict[str, str]:
        app = self.by_id.get("APP-A")
        if not app:
            return {}
        return {m.group(1): re.sub(r"\s+", " ", m.group(2)).strip() for m in re.finditer(r"(CORR-[A-Z]{2}-\d{2}) \(([^)]+)\)", app.text)}

    def sections(self) -> list[dict]:
        seen: dict[str, list[str]] = {}
        for c in self.clauses:
            seen.setdefault(c.section, []).append(c.id)
        return [{"section": s, "clause_ids": ids} for s, ids in seen.items()]

    def clause_doc(self, clause: Clause) -> str:
        """The text that gets embedded: id, title and body, so that an id lookup and a semantic query both hit."""
        return f"{clause.id} {clause.title}\n{clause.text}"


@lru_cache(maxsize=1)
def load_policy(path: Path | None = None) -> Policy:
    p = path or settings.policy_path
    return Policy(p.read_text(encoding="utf-8"))
