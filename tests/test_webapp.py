"""웹 승인 UI 테스트 — 승인 없이는 달력이 바뀌지 않는다는 규칙을 화면 경로에서도 확인한다."""
from __future__ import annotations

from fastapi.testclient import TestClient

from deadline_keeper import webapp


def client() -> TestClient:
    webapp.SESSIONS.clear()
    return TestClient(webapp.app, follow_redirects=False)


def _start(c: TestClient, pid: str) -> str:
    res = c.post(f"/run/{pid}")
    assert res.status_code == 303, res.text
    location = res.headers["location"]
    assert location.startswith("/s/")
    return location.rsplit("/", 1)[-1]


def test_index_lists_inbox():
    c = client()
    res = c.get("/")
    assert res.status_code == 200
    assert "마감지기 승인 UI" in res.text
    assert "p-001" in res.text


def test_health_reports_postings():
    c = client()
    body = c.get("/api/health").json()
    assert body["ok"] is True
    assert body["postings"] >= 10


def test_approval_card_shows_draft_and_calendar():
    c = client()
    sid = _start(c, "p-001")
    res = c.get(f"/s/{sid}")
    assert res.status_code == 200
    assert "승인 카드" in res.text
    assert "지원 동기" in res.text  # 오프라인 스텁 초안의 문항


def test_approve_applies_calendar_and_saves_draft():
    c = client()
    sid = _start(c, "p-001")
    res = c.post(f"/s/{sid}/decide", data={"approved": "1", "note": "테스트 승인"})
    assert res.status_code == 303
    page = c.get(f"/s/{sid}")
    assert "승인 — 초안 저장·달력 반영" in page.text
    assert "달력 변경 여부 True" in page.text
    assert "초안 저장 True" in page.text
    assert webapp.SESSIONS[sid].outcome["approved"] is True
    assert webapp.SESSIONS[sid].outcome["outcome"] == "acted"


def test_reject_changes_nothing():
    c = client()
    sid = _start(c, "p-001")
    before = webapp.SESSIONS[sid].state.get("proposal", {})
    c.post(f"/s/{sid}/decide", data={"approved": "0", "note": "오늘은 안 함"})
    page = c.get(f"/s/{sid}")
    assert "거절 — 아무 것도 바뀌지 않음" in page.text
    assert "달력 변경 여부 False" in page.text
    assert webapp.SESSIONS[sid].outcome["outcome"] == "rejected"
    assert before  # 제안은 남아 있다(거절해도 기록은 보존)


def test_gate_closed_posting_has_no_approval_card():
    c = client()
    res = c.post("/run/p-003")  # 마감 지난 공고 — SILENT
    assert res.status_code == 409


def test_agent_skip_has_no_approval_card():
    c = client()
    res = c.post("/run/p-004")  # 자격·시간 조건 불일치 — SKIP
    assert res.status_code == 409


def test_unknown_posting_is_404():
    c = client()
    assert c.post("/run/p-999").status_code == 404
    assert c.get("/s/nope").status_code == 404


def test_double_decide_keeps_first_outcome():
    c = client()
    sid = _start(c, "p-001")
    c.post(f"/s/{sid}/decide", data={"approved": "0"})
    c.post(f"/s/{sid}/decide", data={"approved": "1"})
    assert webapp.SESSIONS[sid].outcome["approved"] is False
