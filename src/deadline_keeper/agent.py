"""Deep Agents 호출 — 공고 1건에 대한 판단·초안 생성.

여기서 에이전트는 읽기 도구로 원문·프로필·원장·캘린더를 직접 확인한 뒤
propose_action 으로 '제안'만 남긴다. 실행은 그래프의 승인 단계 뒤에서 일어난다.
"""
from __future__ import annotations

import json
import os
from typing import Any

from .gate import GateDecision
from .models import Posting
from .tools import RunContext, make_tools

DEFAULT_MODEL = os.environ.get("DEADLINE_KEEPER_MODEL", "google_genai:gemini-3.5-flash-lite")

SYSTEM_PROMPT = """너는 '마감지기'다. 한 사람(사용자)에게 흩어져 들어오는 공모·공고를 대신 읽고,
지금 개입할 가치가 있는 건만 골라 '바로 쓸 수 있는 초안 + 캘린더 제안'을 만든다.

반드시 지킬 것:
1. 도구로 확인한다. 원문은 read_posting, 사용자 조건은 read_profile, 이미 응모한 건은 read_ledger,
   기존 일정은 read_calendar 로 본다. 기억이나 추측으로 판단하지 않는다.
   서로 독립적인 도구는 한 번에 여러 개를 함께 호출해도 된다.
2. 근거는 원문 그대로 인용한다. evidence_quotes 의 quote 는 공고 본문에서 글자 그대로 복사한 문장이어야 한다.
   요약하거나 바꿔 쓰면 도구가 거절한다.
3. 개입할 이유가 없으면 decision="SKIP" 으로 끝낸다. 다음에 해당하면 추천하지 않는다.
   - 사용자의 관심 분야와 공고 분야가 겹치지 않는다.
   - 공고가 요구하는 주당 투입 시간이 사용자의 가용 시간을 넘는다.
   - 현장 참석이 필수인데 사용자가 이동할 수 없다.
   - 초안을 써도 사용자가 실제로 제출할 수 없는 조건이 있다(자격·일정·비용).
4. ACT 일 때만 초안과 캘린더 제안을 만든다.
   - 초안은 사용자가 그대로 붙여넣을 수 있는 한국어 평문으로 쓴다. 과장·이모지·없는 경력은 쓰지 않는다.
   - 프로필에 있는 사실만 근거로 쓴다. 없는 실적을 만들어내지 않는다.
   - answers 는 공고가 요구하는 문항(지원 동기, 수행 계획, 차별점 등)에 맞춘다.
   - calendar_proposals 에는 접수 마감과 결과 발표를 넣는다. 기존 일정과 겹치면 memo 에 적는다.
5. 정정 공고(revision)면 read_previous_draft 로 이전 초안을 읽고, 새로 쓰지 말고 달라진 부분만 고친다.
   changes 에 무엇이 바뀌었는지 before/after 로 적는다.
6. 마지막에 propose_action 을 정확히 한 번 호출한다. 호출이 성공하면 한 줄 요약만 남기고 끝낸다.

말투: 사용자에게 보고하듯 짧고 분명하게. 근거를 먼저, 판단을 뒤에."""


def _text_of(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                if block.get("type") == "text" or "text" in block:
                    parts.append(str(block.get("text", "")))
        return "\n".join(p for p in parts if p)
    return str(content)


def _tool_calls_of(messages: list[Any]) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []
    for m in messages:
        for call in getattr(m, "tool_calls", None) or []:
            calls.append(
                {
                    "name": call.get("name"),
                    "args": call.get("args"),
                    "id": call.get("id"),
                }
            )
    return calls


def _usage_of(messages: list[Any]) -> dict[str, int]:
    totals = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0}
    for m in messages:
        usage = getattr(m, "usage_metadata", None) or {}
        if isinstance(usage, dict):
            totals["input_tokens"] += int(usage.get("input_tokens") or 0)
            totals["output_tokens"] += int(usage.get("output_tokens") or 0)
            totals["total_tokens"] += int(usage.get("total_tokens") or 0)
    return totals


def build_task_message(posting: Posting, gate: GateDecision, ctx: RunContext) -> str:
    payload = {
        "event": {
            "posting_id": posting.posting_id,
            "title": posting.title,
            "channel": f"{posting.source} / {posting.channel}",
            "received_at": posting.received_at.isoformat(),
        },
        "gate": gate.to_dict(),
        "other_postings_in_run": sorted(ctx.postings),
    }
    return (
        "새 공고가 도착했다. 아래 이벤트를 처리하라.\n\n"
        f"{json.dumps(payload, ensure_ascii=False, indent=2)}\n\n"
        "절차: read_posting 으로 원문 확인 → read_profile·read_ledger·read_calendar 확인 "
        "(정정이면 read_previous_draft) → 판단 → propose_action 호출."
    )


def run_agent(
    ctx: RunContext,
    posting: Posting,
    gate: GateDecision,
    *,
    model: str | None = None,
    max_attempts: int = 2,
) -> dict[str, Any]:
    """Deep Agents 를 호출해 제안을 받는다."""
    from deepagents import create_deep_agent

    model = model or DEFAULT_MODEL
    tools = make_tools(ctx)
    agent = create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=SYSTEM_PROMPT,
        name="deadline-keeper",
    )

    messages: list[Any] = []
    final_text = ""
    attempt = 0
    while attempt < max_attempts and ctx.proposal is None:
        attempt += 1
        prompt = build_task_message(posting, gate, ctx)
        if attempt > 1:
            prompt += (
                "\n\n(앞선 응답에서 propose_action 호출이 확인되지 않았다. "
                "도구 스키마에 맞춰 propose_action 을 지금 호출하라.)"
            )
        try:
            out = agent.invoke({"messages": [{"role": "user", "content": prompt}]})
        except Exception as exc:  # noqa: BLE001 - 모델 오류는 기록하고 실패로 남긴다
            ctx.errors.append(f"agent_invoke_error: {type(exc).__name__}: {exc}")
            break
        batch = out.get("messages", [])
        messages.extend(batch)
        if batch:
            final_text = _text_of(batch[-1])

    return {
        "ok": ctx.proposal is not None,
        "proposal": ctx.proposal,
        "tool_calls": _tool_calls_of(messages),
        "read_tool_calls": [c for c in ctx.calls],
        "final_message": final_text,
        "usage": _usage_of(messages),
        "attempts": attempt,
        "errors": ctx.errors,
        "model": model,
    }


# ──────────────────────────────────────────────────────────────────────
# 오프라인 스텁 — API 키 없이도 테스트·재현이 돌아가게 하는 결정적 대체 경로.
# 실제 실행 기록(runs/)은 이 스텁이 아니라 위 run_agent 로 만든 것이다.
# ──────────────────────────────────────────────────────────────────────
def run_offline(ctx: RunContext, posting: Posting, gate: GateDecision) -> dict[str, Any]:
    """모델 없이 규칙만으로 같은 스키마의 제안을 만든다 (테스트·CI 용)."""
    ctx.record("read_posting", {"posting_id": posting.posting_id}, posting.text_for_agent())
    ctx.record("read_profile", {}, json.dumps(ctx.profile, ensure_ascii=False))
    ctx.record("read_ledger", {}, f"{len(ctx.ledger)}건")
    ctx.record("read_calendar", {}, json.dumps(ctx.calendar, ensure_ascii=False))
    if posting.revision_of:
        ctx.record(
            "read_previous_draft",
            {"posting_id": posting.revision_of},
            json.dumps(ctx.previous_drafts.get(posting.revision_of) or {}, ensure_ascii=False),
        )

    blocking = [f for f in gate.soft_flags if f.startswith(("time_over_budget", "onsite_conflict", "interest_mismatch"))]
    first_line = posting.body.strip().splitlines()[0] if posting.body.strip() else posting.title
    quotes = [{"posting_id": posting.posting_id, "quote": first_line}]

    if blocking:
        proposal = {
            "decision": "SKIP",
            "reason": "사용자 조건과 맞지 않아 추천하지 않음: " + "; ".join(blocking),
            "evidence_quotes": quotes,
            "draft": None,
            "calendar_proposals": [],
            "changes": [],
        }
    else:
        profile = ctx.profile
        answers = [
            {
                "question": "지원 동기",
                "answer": f"{profile.get('interests', [])} 분야의 반복 업무를 자동화해 온 경험을 살려 "
                f"'{posting.title}' 과제를 수행하겠습니다.",
                "evidence": first_line,
            },
            {
                "question": "수행 계획",
                "answer": "1주차 문제 정의와 데이터 정리, 2주차 프로토타입, 3주차 검증, 4주차 정리를 "
                f"주 {profile.get('availability_hours_per_week')}시간 안에서 진행합니다.",
                "evidence": str(posting.requirements.get("commitment", "")),
            },
        ]
        proposal = {
            "decision": "ACT",
            "reason": "자격·마감·관심 분야를 모두 만족하고 바로 제출할 수 있는 건",
            "evidence_quotes": quotes,
            "draft": {
                "intro": f"{posting.host} 의 '{posting.title}' 에 지원합니다.",
                "answers": answers,
                "why_now": [
                    f"접수 마감이 {posting.apply_by.isoformat() if posting.apply_by else '미정'} 입니다.",
                    "요구 경력과 관심 분야가 모두 맞습니다.",
                ],
            },
            "calendar_proposals": [
                {"title": f"[마감] {posting.title}", "date": posting.apply_by.isoformat() if posting.apply_by else "", "kind": "deadline", "memo": "제출 1시간 전 알림"},
            ],
            "changes": [],
        }

    ctx.proposal = proposal
    ctx.record("propose_action", {"decision": proposal["decision"]}, "제안이 기록되었습니다.")
    return {
        "ok": True,
        "proposal": proposal,
        "tool_calls": [{"name": c["tool"], "args": c["args"]} for c in ctx.calls],
        "read_tool_calls": ctx.calls,
        "final_message": f"[offline] {proposal['decision']}: {proposal['reason']}",
        "usage": {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        "attempts": 0,
        "errors": [],
        "model": "offline-stub",
    }
