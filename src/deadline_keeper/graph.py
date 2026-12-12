"""LangGraph 파이프라인: ingest → gate → agent → approval → execute → record.

- 게이트가 결정적으로 끝낼 수 있는 건은 에이전트를 부르지 않고 닫는다(침묵).
- 에이전트가 SKIP 하면 승인 단계도 열지 않는다(개입 이유 없음).
- 외부에 영향을 주는 실행(캘린더 등록)은 interrupt 로 사용자 승인을 받은 뒤에만 한다.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .agent import run_agent, run_offline
from .execute import apply as apply_calendar
from .gate import evaluate
from .models import KST, Posting
from .tools import RunContext


class RunState(TypedDict, total=False):
    event: dict
    gate: dict
    proposal: dict
    agent_meta: dict
    approval: dict
    execution: dict
    outcome: str
    outcome_reason: str


def build_graph(ctx: RunContext, *, model: str | None = None, offline: bool = False):
    """한 실행(run)에 묶인 그래프를 만든다. ctx 는 이 실행의 자료 묶음이다."""

    def gate_node(state: RunState) -> dict:
        posting = Posting.from_dict(state["event"])
        decision = evaluate(posting, ctx.profile, ctx.ledger, ctx.seen)
        return {"gate": {**decision.to_dict(), "posting_id": posting.posting_id}}

    def route_after_gate(state: RunState) -> str:
        verdict = (state.get("gate") or {}).get("verdict")
        return "agent" if verdict in ("PASS", "CORRECTION") else "close_silent"

    def agent_node(state: RunState) -> dict:
        posting = Posting.from_dict(state["event"])
        from .gate import GateDecision

        g = state["gate"]
        decision = GateDecision(
            verdict=g["verdict"],
            code=g["code"],
            reason=g["reason"],
            evidence=g.get("evidence", {}),
            soft_flags=g.get("soft_flags", []),
        )
        ctx.proposal = None
        if offline:
            meta = run_offline(ctx, posting, decision)
        else:
            meta = run_agent(ctx, posting, decision, model=model)
        return {
            "proposal": meta.get("proposal") or {},
            "agent_meta": {
                "ok": meta.get("ok"),
                "model": meta.get("model"),
                "attempts": meta.get("attempts"),
                "usage": meta.get("usage"),
                "tool_calls": meta.get("tool_calls"),
                "final_message": meta.get("final_message"),
                "errors": meta.get("errors"),
            },
        }

    def route_after_agent(state: RunState) -> str:
        proposal = state.get("proposal") or {}
        if not proposal or proposal.get("decision") != "ACT":
            return "close_skip"
        return "approval"

    def approval_node(state: RunState) -> dict:
        proposal = state.get("proposal") or {}
        posting = state["event"]
        payload = {
            "kind": "approval_request",
            "posting_id": posting.get("posting_id"),
            "title": posting.get("title"),
            "draft_preview": (proposal.get("draft") or {}).get("intro", ""),
            "calendar_proposals": proposal.get("calendar_proposals", []),
            "question": "초안을 저장하고 캘린더에 등록할까요?",
        }
        decision = interrupt(payload)
        if not isinstance(decision, dict):
            decision = {"approved": bool(decision)}
        return {"approval": {**decision, "requested_at": datetime.now(KST).isoformat()}}

    def execute_node(state: RunState) -> dict:
        approval = state.get("approval") or {}
        proposal = state.get("proposal") or {}
        approved = bool(approval.get("approved"))
        result = apply_calendar(ctx.calendar, proposal.get("calendar_proposals") or [], approved)
        execution = {
            "approved": approved,
            "note": approval.get("note", ""),
            "calendar_before": result["calendar_before"],
            "calendar_after": result["calendar_after"],
            "calendar_events_added": result["calendar_events_added"],
            "calendar_changed": result["calendar_changed"],
            "draft_saved": bool(approved and proposal.get("draft")),
        }
        return {
            "execution": execution,
            "outcome": "acted" if approved else "rejected",
            "outcome_reason": "" if approved else "사용자가 승인을 거절해 아무 것도 바꾸지 않음",
        }

    def close_silent(state: RunState) -> dict:
        gate = state.get("gate") or {}
        return {
            "proposal": {},
            "execution": {"approved": False, "calendar_changed": False, "draft_saved": False, "calendar_events_added": []},
            "outcome": "silent" if gate.get("verdict") == "SILENT" else "ineligible",
            "outcome_reason": gate.get("reason", ""),
        }

    def close_skip(state: RunState) -> dict:
        proposal = state.get("proposal") or {}
        return {
            "execution": {"approved": False, "calendar_changed": False, "draft_saved": False, "calendar_events_added": []},
            "outcome": "skipped",
            "outcome_reason": proposal.get("reason", ""),
        }

    graph = StateGraph(RunState)
    graph.add_node("gate", gate_node)
    graph.add_node("agent", agent_node)
    graph.add_node("approval", approval_node)
    graph.add_node("execute", execute_node)
    graph.add_node("close_silent", close_silent)
    graph.add_node("close_skip", close_skip)

    graph.add_edge(START, "gate")
    graph.add_conditional_edges("gate", route_after_gate, {"agent": "agent", "close_silent": "close_silent"})
    graph.add_conditional_edges("agent", route_after_agent, {"approval": "approval", "close_skip": "close_skip"})
    graph.add_edge("approval", "execute")
    graph.add_edge("execute", END)
    graph.add_edge("close_silent", END)
    graph.add_edge("close_skip", END)

    return graph.compile(checkpointer=MemorySaver())


def run_event(
    ctx: RunContext,
    posting: Posting,
    *,
    thread_id: str,
    model: str | None = None,
    offline: bool = False,
    approval: dict[str, Any] | None = None,
    on_interrupt: Any = None,
) -> dict[str, Any]:
    """공고 1건을 그래프에 통과시킨다. 승인 단계에서 멈추면 approval 로 재개한다."""
    from langgraph.types import Command

    graph = build_graph(ctx, model=model, offline=offline)
    config = {"configurable": {"thread_id": thread_id}}
    state = graph.invoke({"event": posting.to_dict()}, config)

    interrupts = state.get("__interrupt__") or ()
    if interrupts:
        payload = interrupts[0].value if hasattr(interrupts[0], "value") else interrupts[0]
        if on_interrupt is not None:
            on_interrupt(payload)
        decision = approval or {"approved": False, "note": "승인 응답 없음"}
        state = graph.invoke(Command(resume=decision), config)
        state["_interrupt_payload"] = payload
    else:
        state["_interrupt_payload"] = None
    return state
