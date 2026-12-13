"""웹 승인 UI — 브라우저에서 승인 카드를 읽고 승인/거절한다.

왜 별도 세션 저장소가 필요한가:
    `run_event()` 는 호출마다 그래프를 새로 만들어 MemorySaver 째로 버린다.
    승인 단계(interrupt)에서 멈춘 상태를 이어가려면 **같은 그래프 객체**로
    `Command(resume=...)` 를 보내야 하므로, 실행 1건을 ApprovalSession 으로
    붙잡아 둔다. 세션은 메모리에만 있고 프로세스가 끝나면 사라진다(데모용).

역할 분담:
    판단(게이트·에이전트)은 그래프가 하고, 이 모듈은 **보여주고 결정을 받는 일만**
    한다. 승인 없이는 달력이 바뀌지 않는다는 규칙은 graph.py 의 execute 노드에 있다.
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from langgraph.types import Command

from .graph import build_graph
from .ingest import load_calendar, load_inbox, load_ledger, load_profile
from .models import Posting
from .tools import RunContext

DATA_DIR = Path(os.environ.get("DEADLINE_KEEPER_DATA", "data"))


@dataclass
class ApprovalSession:
    sid: str
    posting_id: str
    payload: dict[str, Any]
    graph: Any
    config: dict[str, Any]
    state: dict[str, Any]
    outcome: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)


SESSIONS: dict[str, ApprovalSession] = {}


def _load_context() -> tuple[dict[str, Posting], dict[str, Any], list[Any], dict[str, Any]]:
    inbox = load_inbox(DATA_DIR / "inbox")
    profile = load_profile(DATA_DIR / "profile.yaml")
    ledger = load_ledger(DATA_DIR / "ledger.json")
    calendar = load_calendar(DATA_DIR / "calendar.json")
    return inbox, profile, ledger, calendar


def start_session(posting_id: str, *, offline: bool = True, model: str | None = None) -> ApprovalSession:
    """게이트·에이전트를 돌려 승인 카드에서 멈춘 세션을 만든다. 승인 카드가 없으면 ValueError."""
    inbox, profile, ledger, calendar = _load_context()
    posting = inbox.get(posting_id)
    if posting is None:
        raise KeyError(posting_id)

    ctx = RunContext(
        postings=dict(inbox),
        profile=profile,
        ledger=ledger,
        calendar=calendar,
        previous_drafts={e.posting_id: e.draft for e in ledger if e.draft},
        seen=[],
        run_dir="",
    )
    sid = uuid.uuid4().hex[:12]
    graph = build_graph(ctx, model=model, offline=offline)
    config = {"configurable": {"thread_id": f"web-{sid}-{posting_id}"}}
    state = graph.invoke({"event": posting.to_dict()}, config)

    interrupts = state.get("__interrupt__") or ()
    if not interrupts:
        # 게이트가 닫았거나(SILENT/INELIGIBLE) 에이전트가 SKIP 했다 — 승인할 것이 없다.
        raise ValueError(state.get("outcome") or "approval_not_reached")

    payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
    session = ApprovalSession(
        sid=sid, posting_id=posting_id, payload=payload or {}, graph=graph, config=config, state=state
    )
    SESSIONS[sid] = session
    return session


def decide(sid: str, *, approved: bool, note: str = "") -> ApprovalSession:
    """승인 카드에 답해 그래프를 재개한다. 이미 결정된 세션이면 그대로 돌려준다."""
    session = SESSIONS.get(sid)
    if session is None:
        raise KeyError(sid)
    if session.outcome is not None:
        return session

    decision = {"approved": approved, "note": note}
    state = session.graph.invoke(Command(resume=decision), session.config)
    session.state = state
    session.outcome = {
        "approved": approved,
        "note": note,
        "outcome": state.get("outcome"),
        "outcome_reason": state.get("outcome_reason"),
        "execution": state.get("execution") or {},
    }
    return session


app = FastAPI(title="마감지기 승인 UI", docs_url=None, redoc_url=None)


def _page(body: str, title: str = "마감지기") -> HTMLResponse:
    return HTMLResponse(
        f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
 body{{font-family:system-ui,-apple-system,'Apple SD Gothic Neo',sans-serif;margin:0;background:#f6f7f9;color:#17181c}}
 main{{max-width:760px;margin:0 auto;padding:24px 18px 64px}}
 h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#6b7280;font-size:13px;margin-bottom:20px}}
 .card{{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:16px;margin:12px 0}}
 .card h2{{font-size:16px;margin:0 0 8px}} .muted{{color:#6b7280;font-size:13px}}
 .quote{{border-left:3px solid #d1d5db;padding-left:10px;color:#4b5563;font-size:13px;white-space:pre-wrap}}
 .row{{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}}
 button{{font:inherit;padding:10px 16px;border-radius:10px;border:1px solid #d1d5db;background:#fff;cursor:pointer}}
 button.primary{{background:#111827;color:#fff;border-color:#111827}}
 button.danger{{color:#b91c1c;border-color:#fca5a5}}
 .ok{{background:#ecfdf5;border-color:#a7f3d0}} .no{{background:#fef2f2;border-color:#fecaca}}
 code{{background:#f3f4f6;padding:1px 5px;border-radius:5px;font-size:12px}}
 ul{{margin:6px 0 0;padding-left:18px}} li{{margin:4px 0;font-size:14px}}
</style></head><body><main>{body}</main></body></html>""",
        headers={"cache-control": "no-store"},
    )


def _fmt_time(value: Any) -> str:
    return str(value) if value else "-"


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    inbox, *_ = _load_context()
    items = []
    for pid, posting in inbox.items():
        items.append(
            f"""<div class="card"><h2>{posting.title}</h2>
            <div class="muted">{posting.host} · 마감 {_fmt_time(posting.apply_by)} · <code>{pid}</code></div>
            <form method="post" action="/run/{pid}" class="row">
              <button class="primary" type="submit">규칙 게이트 통과시키기</button>
            </form></div>"""
        )
    body = (
        "<h1>마감지기 승인 UI</h1>"
        '<div class="sub">공고를 고르면 게이트 → 에이전트까지 돌리고, 외부 행동 전에 여기서 멈춥니다. '
        "승인하지 않으면 달력은 바뀌지 않습니다.</div>" + "".join(items)
    )
    return _page(body)


@app.post("/run/{posting_id}")
def run_posting(posting_id: str, offline: bool = True) -> RedirectResponse:
    try:
        session = start_session(posting_id, offline=offline)
    except KeyError:
        raise HTTPException(status_code=404, detail="unknown posting")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=f"승인 카드가 열리지 않았습니다: {exc}")
    return RedirectResponse(f"/s/{session.sid}", status_code=303)


@app.get("/s/{sid}", response_class=HTMLResponse)
def show_session(sid: str) -> HTMLResponse:
    session = SESSIONS.get(sid)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")

    if session.outcome is not None:
        execution = session.outcome.get("execution") or {}
        added = execution.get("calendar_events_added") or []
        cls = "ok" if session.outcome["approved"] else "no"
        label = "승인 — 초안 저장·달력 반영" if session.outcome["approved"] else "거절 — 아무 것도 바뀌지 않음"
        added_html = "".join(
            f"<li>{_fmt_time((a.get('start') or a.get('date')) if isinstance(a, dict) else a)} — "
            f"{a.get('title', '') if isinstance(a, dict) else ''}</li>"
            for a in added
        )
        action = session.state.get("outcome") or session.outcome.get("outcome")
        body = f"""<h1>{label}</h1>
        <div class="sub">결과 <code>{action}</code>{(' · ' + session.outcome['outcome_reason']) if session.outcome.get('outcome_reason') else ''}</div>
        <div class="card {cls}"><h2>달력 변경</h2>
          <div class="muted">추가된 일정 {len(added)}건 · 달력 변경 여부 {execution.get('calendar_changed')} · 초안 저장 {execution.get('draft_saved')}</div>
          <ul>{added_html or '<li>없음</li>'}</ul></div>
        <div class="row"><a href="/"><button>목록으로</button></a></div>"""
        return _page(body)

    payload = session.payload
    proposal = session.state.get("proposal") or {}
    draft = proposal.get("draft") or {}
    calendars = proposal.get("calendar_proposals") or payload.get("calendar_proposals") or []
    cal_html = "".join(
        f"<li>{_fmt_time(c.get('date'))} · {c.get('title', '')} <span class=\"muted\">{c.get('source_quote', '')}</span></li>"
        for c in calendars
    )
    answers_html = "".join(
        f"<h2 style=\"font-size:14px;margin:14px 0 4px\">{a.get('question', '문항')}</h2>"
        f"<div>{a.get('answer', '')}</div>"
        + (f"<div class=\"quote\">근거: {a['evidence']}</div>" if a.get("evidence") else "")
        for a in (draft.get("answers") or [])
    )
    body = f"""<h1>승인 카드</h1>
    <div class="sub">{session.payload.get('title', '')} · <code>{session.posting_id}</code></div>
    <div class="card"><h2>{payload.get('question', '승인할까요?')}</h2>
      <div class="quote">{payload.get('draft_preview') or '(초안 미리보기 없음)'}</div>
      {answers_html}</div>
    <div class="card"><h2>달력 제안 {len(calendars)}건</h2><ul>{cal_html or '<li>없음</li>'}</ul></div>
    <form method="post" action="/s/{sid}/decide">
      <input type="text" name="note" placeholder="메모(선택)" style="width:100%;padding:10px;border:1px solid #d1d5db;border-radius:10px;font:inherit">
      <div class="row">
        <button class="primary" name="approved" value="1" type="submit">승인하고 실행</button>
        <button class="danger" name="approved" value="0" type="submit">거절</button>
      </div>
    </form>"""
    return _page(body)


@app.post("/s/{sid}/decide")
def decide_session(sid: str, approved: str = Form("0"), note: str = Form("")) -> RedirectResponse:
    try:
        decide(sid, approved=approved in ("1", "true", "on", "yes"), note=note.strip())
    except KeyError:
        raise HTTPException(status_code=404, detail="session not found")
    return RedirectResponse(f"/s/{sid}", status_code=303)


@app.get("/api/health")
def health() -> dict[str, Any]:
    inbox, *_ = _load_context()
    return {"ok": True, "postings": len(inbox), "sessions": len(SESSIONS)}
