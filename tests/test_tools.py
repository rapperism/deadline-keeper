"""propose_action 도구의 근거 검증 테스트 — 근거 없는 초안은 기록되지 않는다."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deadline_keeper.models import Posting  # noqa: E402
from deadline_keeper.tools import RunContext, make_tools  # noqa: E402

DATA = ROOT / "data"
POSTING = Posting.from_dict(json.loads((DATA / "inbox" / "p-001.json").read_text(encoding="utf-8")))


def make_ctx() -> RunContext:
    return RunContext(
        postings={"p-001": POSTING},
        profile={"interests": ["AI 에이전트"], "availability_hours_per_week": 12},
        ledger=[],
        calendar={"events": []},
    )


def propose_tool(ctx: RunContext):
    return [t for t in make_tools(ctx) if t.__name__ == "propose_action"][0]


def test_valid_proposal_is_recorded():
    ctx = make_ctx()
    payload = {
        "decision": "ACT",
        "reason": "자격과 관심이 맞음",
        "evidence_quotes": [{"posting_id": "p-001", "quote": "소프트웨어 개발 경력 3년 이상인 재직자 또는 프리랜서"}],
        "draft": {
            "intro": "지원합니다.",
            "answers": [{"question": "지원 동기", "answer": "반복 업무 자동화 경험을 살려 참가합니다."}],
            "why_now": ["마감이 12월 17일입니다.", "요구 경력이 맞습니다."],
        },
        "calendar_proposals": [{"title": "[마감] AI 에이전트 챌린지", "date": "2026-12-17T18:00:00+09:00", "kind": "deadline"}],
    }
    result = propose_tool(ctx)(json.dumps(payload, ensure_ascii=False))
    assert "기록되었습니다" in result
    assert ctx.proposal["decision"] == "ACT"
    assert any(c["tool"] == "propose_action" for c in ctx.calls)


def test_invented_quote_is_rejected():
    ctx = make_ctx()
    payload = {
        "decision": "ACT",
        "reason": "좋아 보임",
        "evidence_quotes": [{"posting_id": "p-001", "quote": "상금 1억 원을 드립니다"}],
        "draft": {"intro": "지원", "answers": [{"question": "동기", "answer": "..."}], "why_now": ["a", "b"]},
    }
    result = propose_tool(ctx)(json.dumps(payload, ensure_ascii=False))
    assert result.startswith("error:")
    assert "원문에 그대로 없습니다" in result
    assert ctx.proposal is None


def test_skip_needs_no_draft_but_needs_reason():
    ctx = make_ctx()
    ok = {"decision": "SKIP", "reason": "관심 분야 불일치", "evidence_quotes": [{"posting_id": "p-001", "quote": "■ 대회 개요"}]}
    assert "기록되었습니다" in propose_tool(ctx)(json.dumps(ok, ensure_ascii=False))

    ctx2 = make_ctx()
    bad = {"decision": "SKIP", "reason": "", "evidence_quotes": []}
    result = propose_tool(ctx2)(json.dumps(bad, ensure_ascii=False))
    assert result.startswith("error:")
    assert ctx2.proposal is None


def test_broken_json_is_rejected():
    ctx = make_ctx()
    result = propose_tool(ctx)("{not json")
    assert result.startswith("error:")
    assert ctx.proposal is None


def test_trailing_text_after_json_is_tolerated():
    ctx = make_ctx()
    good = {
        "decision": "SKIP",
        "reason": "관심 분야 불일치",
        "evidence_quotes": [{"posting_id": "p-001", "quote": "■ 대회 개요"}],
    }
    messy = json.dumps(good, ensure_ascii=False) + "\n\n위와 같이 제안합니다."
    assert "기록되었습니다" in propose_tool(ctx)(messy)
    assert ctx.proposal["decision"] == "SKIP"


def test_code_fenced_json_is_tolerated():
    ctx = make_ctx()
    good = {
        "decision": "SKIP",
        "reason": "관심 분야 불일치",
        "evidence_quotes": [{"posting_id": "p-001", "quote": "■ 대회 개요"}],
    }
    fenced = "```json\n" + json.dumps(good, ensure_ascii=False) + "\n```"
    assert "기록되었습니다" in propose_tool(ctx)(fenced)
