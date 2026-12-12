"""에이전트가 쓰는 도구 — 읽기 전용 조회 + 제안 기록.

읽기 도구(read_*)는 상태를 바꾸지 않는다. 외부에 영향을 주는 실행은 그래프의
승인 단계 뒤에서만 일어나며, 에이전트는 '제안'까지만 만든다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from .models import LedgerEntry, Posting


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _loads_lenient(payload: str) -> dict[str, Any]:
    """모델이 JSON 뒤에 설명을 붙이거나 코드펜스를 두는 경우를 받아준다.

    앞에 붙은 코드펜스와 뒤에 붙은 잉여 텍스트를 짤라내고, 그래도 안 되면
    중괄호 짝을 맞춰 첫 번째 객체만 파싱한다. 그래도 실패하면 원래 오류를 낸다.
    """
    text = payload.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    if start < 0:
        raise json.JSONDecodeError("no object found", text, 0)
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise json.JSONDecodeError("unbalanced object", text, start)


@dataclass
class RunContext:
    """한 실행(run) 동안 에이전트가 볼 수 있는 자료 묶음."""

    postings: dict[str, Posting]
    profile: dict[str, Any]
    ledger: list[LedgerEntry]
    calendar: dict[str, Any]
    previous_drafts: dict[str, dict[str, Any]] = field(default_factory=dict)
    seen: list[dict[str, Any]] = field(default_factory=list)
    run_dir: str | None = None
    proposal: dict[str, Any] | None = None
    errors: list[str] = field(default_factory=list)
    calls: list[dict[str, Any]] = field(default_factory=list)

    def record(self, name: str, args: dict[str, Any], result: str) -> None:
        self.calls.append(
            {
                "tool": name,
                "args": args,
                "result_preview": result[:400],
                "result_chars": len(result),
            }
        )


def make_tools(ctx: RunContext) -> list[Callable[..., str]]:
    """이 실행에 묶인 도구 목록을 만든다."""

    def read_posting(posting_id: str) -> str:
        """공고 원문을 읽는다. 제목·주최·마감·요구 조건과 본문 전체를 돌려준다.

        Args:
            posting_id: 공고 ID (예: p-001)
        """
        posting = ctx.postings.get(posting_id)
        if posting is None:
            result = f"error: 공고 {posting_id} 를 찾을 수 없습니다. 보관된 ID: {', '.join(sorted(ctx.postings))}"
        else:
            result = posting.text_for_agent()
        ctx.record("read_posting", {"posting_id": posting_id}, result)
        return result

    def read_profile() -> str:
        """사용자 프로필(관심 분야·자격·주당 투입 가능 시간·선호)을 읽는다."""
        result = json.dumps(ctx.profile, ensure_ascii=False, indent=2)
        ctx.record("read_profile", {}, result)
        return result

    def read_ledger() -> str:
        """보유 원장(이미 응모·종결한 공고 목록)을 읽는다."""
        if not ctx.ledger:
            result = "원장이 비어 있습니다."
        else:
            result = "\n".join(e.text_for_agent() for e in ctx.ledger)
        ctx.record("read_ledger", {}, result)
        return result

    def read_calendar() -> str:
        """기존 캘린더 일정을 읽는다. 마감·발표일 제안이 기존 일정과 겹치는지 확인할 때 쓴다."""
        result = json.dumps(ctx.calendar, ensure_ascii=False, indent=2)
        ctx.record("read_calendar", {}, result)
        return result

    def read_previous_draft(posting_id: str) -> str:
        """앞서 만든 초안을 읽는다. 정정 공고에서 무엇을 고칠지 판단할 때 쓴다.

        Args:
            posting_id: 초안을 만든 원래 공고 ID (예: p-003)
        """
        draft = ctx.previous_drafts.get(posting_id)
        if draft is None:
            result = f"error: {posting_id} 의 이전 초안이 없습니다."
        else:
            result = json.dumps(draft, ensure_ascii=False, indent=2)
        ctx.record("read_previous_draft", {"posting_id": posting_id}, result)
        return result

    def propose_action(payload: str) -> str:
        """판단과 결과물을 기록한다. 실행 전 승인 단계로 넘어가므로 여기서는 아무것도 바꾸지 않는다.

        payload 는 아래 키를 가진 JSON 문자열이다.
          decision: "ACT" | "SKIP"
          reason: 판단 이유 한 문장
          evidence_quotes: [{"posting_id": "...", "quote": "원문에서 그대로 인용한 문장"}]
          draft: ACT 일 때 {"intro": str, "answers": [{"question": str, "answer": str, "evidence": str}], "why_now": [str, str, str]}
          calendar_proposals: [{"title": str, "date": "YYYY-MM-DDTHH:MM:SS+09:00", "kind": "deadline"|"announce", "memo": str}]
          changes: 정정 공고일 때 바뀐 항목 목록 [{"field": str, "before": str, "after": str}]

        Args:
            payload: 위 스키마를 만족하는 JSON 문자열
        """
        try:
            data = _loads_lenient(payload)
        except json.JSONDecodeError as exc:
            msg = f"error: JSON 파싱 실패 ({exc}). 올바른 JSON 문자열로 다시 호출하세요."
            ctx.record("propose_action", {"raw": payload[:200]}, msg)
            ctx.errors.append(msg)
            return msg

        problems = _validate_proposal(data, ctx)
        if problems:
            msg = "error: 제안을 기록하지 못했습니다.\n- " + "\n- ".join(problems)
            ctx.record("propose_action", {"raw": payload[:200]}, msg)
            ctx.errors.append(msg)
            return msg

        ctx.proposal = data
        ctx.record("propose_action", {"decision": data.get("decision")}, "제안이 기록되었습니다.")
        return "제안이 기록되었습니다. 이제 한 줄로 결과를 요약하고 끝내세요."

    return [
        read_posting,
        read_profile,
        read_ledger,
        read_calendar,
        read_previous_draft,
        propose_action,
    ]


def _validate_proposal(data: dict[str, Any], ctx: RunContext) -> list[str]:
    problems: list[str] = []
    decision = data.get("decision")
    if decision not in ("ACT", "SKIP"):
        problems.append('decision 은 "ACT" 또는 "SKIP" 이어야 합니다.')
    if not str(data.get("reason") or "").strip():
        problems.append("reason 이 비어 있습니다.")

    quotes = data.get("evidence_quotes") or []
    if not isinstance(quotes, list) or not quotes:
        problems.append("evidence_quotes 에 원문 인용을 1개 이상 넣어야 합니다.")
    else:
        for q in quotes[:6]:
            pid = str((q or {}).get("posting_id", ""))
            quote = str((q or {}).get("quote", ""))
            posting = ctx.postings.get(pid)
            if posting is None:
                problems.append(f"evidence_quotes 의 posting_id {pid} 가 이번 실행에 없습니다.")
            elif not quote.strip():
                problems.append("evidence_quotes 의 quote 가 비어 있습니다.")
            elif _norm_ws(quote) not in _norm_ws(posting.body):
                problems.append(f"인용문이 {pid} 원문에 그대로 없습니다: '{quote[:40]}...'")

    if decision == "ACT":
        draft = data.get("draft") or {}
        if not str(draft.get("intro") or "").strip():
            problems.append("ACT 인데 draft.intro 가 없습니다.")
        answers = draft.get("answers") or []
        if not answers:
            problems.append("ACT 인데 draft.answers 가 비어 있습니다.")
        for a in answers:
            if not str((a or {}).get("answer") or "").strip():
                problems.append("draft.answers 의 answer 가 비어 있습니다.")
        why = draft.get("why_now") or []
        if len(why) < 2:
            problems.append("draft.why_now 에 지금 해야 하는 이유를 2줄 이상 써야 합니다.")

    for ev in data.get("calendar_proposals") or []:
        if not str((ev or {}).get("title") or "").strip():
            problems.append("calendar_proposals 의 title 이 비어 있습니다.")
        if not str((ev or {}).get("date") or "").strip():
            problems.append("calendar_proposals 의 date 가 비어 있습니다.")
        if (ev or {}).get("kind") not in ("deadline", "announce", None):
            problems.append("calendar_proposals 의 kind 는 deadline 또는 announce 입니다.")

    return problems
