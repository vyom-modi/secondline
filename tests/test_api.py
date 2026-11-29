"""The HTTP surface against the real job runner (rules reviewer): pages render, a run goes through to signed."""

import os
import time

os.environ.setdefault("SECONDLINE_EMBEDDER", "hash")
os.environ.setdefault("LLM_PROVIDER", "mock")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from secondline.api import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _wait(client, run_id, timeout=90):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/runs/{run_id}").json()
        if r["status"] in ("awaiting_qa", "error", "signed"):
            return r
        time.sleep(0.2)
    raise AssertionError("run did not finish")


def test_health_and_pages(client):
    h = client.get("/api/health").json()
    assert h["ok"] and h["provider"] == "mock"
    for path in ("/", "/policy", "/cases", "/cases/ALT-2026-0101", "/policy?q=correspondent+exemption"):
        r = client.get(path)
        assert r.status_code == 200, path
    assert "TM-3.3" in client.get("/api/policy/search?q=correspondent+exemption&k=3").text
    assert len(client.get("/api/policy/clauses").json()) == 36
    assert len(client.get("/api/alerts").json()) == 41
    assert client.get("/api/alerts/ALT-2026-0102").json()["kind"] == "sanctions"
    assert client.get("/api/alerts/NOPE").status_code == 404
    assert client.get("/api/runs/nope").status_code == 404


def test_run_lifecycle_over_http(client):
    created = client.post("/api/runs", json={"mode": "pick", "picks": ["ALT-2026-0129", "ALT-2026-0128"]})
    assert created.status_code in (200, 201), created.text
    run_id = created.json()["id"]
    run = _wait(client, run_id)
    assert run["status"] == "awaiting_qa", run.get("error")
    assert set(run["reviews"]) == {"ALT-2026-0129", "ALT-2026-0128"}
    assert run["reviews"]["ALT-2026-0128"]["verdict"]["agrees_with_disposition"] is True  # TM-3.3 trap stays clean
    ch = run["reviews"]["ALT-2026-0129"]["verdict"]["challenges"]
    assert ch and ch[0]["clause_id"] == "TM-3.3" and ch[0]["status"] == "bound"
    page = client.get(f"/runs/{run_id}")
    assert page.status_code == 200 and "TM-3.3" in page.text
    assert client.get(f"/runs/{run_id}/fragment").status_code == 200
    case = client.get(f"/runs/{run_id}/cases/ALT-2026-0129")
    assert case.status_code == 200 and "Correspondent exemption" in case.text
    # the gate: unnamed lead refused, named lead signs
    bad = client.post(f"/api/runs/{run_id}/qa", json={"qa_lead": "", "decisions": []})
    assert bad.status_code in (400, 422)
    ok = client.post(f"/api/runs/{run_id}/qa", json={"qa_lead": "Ines Varga", "decisions": [
        {"alert_id": "ALT-2026-0129", "challenge_id": ch[0]["id"], "decision": "upheld", "reason": "cap exceeded"}]})
    assert ok.status_code == 200, ok.text
    signed = client.get(f"/api/runs/{run_id}").json()
    assert signed["status"] == "signed" and signed["qa_lead"] == "Ines Varga"
    report = client.get(f"/api/runs/{run_id}/report.md")
    assert report.status_code == 200 and "Upheld findings" in report.text and "TM-3.3" in report.text
    assert "Ines Varga" in client.get(f"/runs/{run_id}").text


def test_empty_or_unknown_picks_are_refused(client):
    assert client.post("/api/runs", json={"mode": "pick", "picks": []}).status_code == 400
    assert client.post("/api/runs", json={"mode": "pick", "picks": ["ALT-9999-0000"]}).status_code == 400
    assert client.post("/api/runs", json={"mode": "nonsense"}).status_code in (400, 422)
