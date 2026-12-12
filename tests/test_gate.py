"""1차 규칙 게이트 단위 테스트."""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import pytest  # noqa: E402

from deadline_keeper.gate import (  # noqa: E402
    canon_title,
    evaluate,
    fingerprint,
    title_similarity,
)
from deadline_keeper.models import KST, LedgerEntry, Posting  # noqa: E402

DATA = ROOT / "data"


def load(name: str) -> Posting:
    return Posting.from_dict(json.loads((DATA / "inbox" / f"{name}.json").read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def profile() -> dict:
    import yaml

    return yaml.safe_load((DATA / "profile.yaml").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def ledger() -> list[LedgerEntry]:
    from deadline_keeper.pipeline import load_ledger

    return load_ledger(DATA / "ledger.json")


NOW = datetime(2026, 12, 12, 14, 0, tzinfo=KST)


def test_new_posting_passes_to_agent(profile, ledger):
    d = evaluate(load("p-001"), profile, ledger, [], now=NOW)
    assert d.verdict == "PASS"
    assert d.code == "pass"


def test_repost_same_host_and_deadline_is_duplicate(profile, ledger):
    seen = [
        {
            "posting_id": "p-001",
            "title": load("p-001").title,
            "host": load("p-001").host,
            "channel": "mail",
            "apply_by": load("p-001").apply_by.isoformat(),
            "fingerprint": fingerprint(load("p-001")),
        }
    ]
    # 지문이 같은 재공지 / 제목을 바꾼 재공지 — 둘 다 '중복'으로 닫힌다
    d = evaluate(load("p-002"), profile, ledger, seen, now=NOW)
    assert d.verdict == "SILENT"
    assert d.code.startswith("duplicate")

    # 제목을 새로 쓴 슬랙 공유 — 지문은 다르지만 같은 주최·같은 마감
    d2 = evaluate(load("p-011"), profile, ledger, seen, now=NOW)
    assert d2.verdict == "SILENT"
    assert d2.code == "duplicate_other_channel"
    assert d2.evidence["matched_posting_id"] == "p-001"


def test_correction_is_not_duplicate(profile, ledger):
    seen = [
        {
            "posting_id": "p-003",
            "title": load("p-003").title,
            "host": load("p-003").host,
            "channel": "mail",
            "apply_by": load("p-003").apply_by.isoformat(),
            "fingerprint": fingerprint(load("p-003")),
        }
    ]
    d = evaluate(load("p-013"), profile, ledger, seen, now=NOW)
    assert d.verdict == "CORRECTION"
    assert d.evidence["revision_of"] == "p-003"


def test_deadline_passed_is_silent(profile, ledger):
    d = evaluate(load("p-007"), profile, ledger, [], now=NOW)
    assert d.verdict == "SILENT"
    assert d.code == "deadline_passed"


def test_already_applied_is_silent(profile, ledger):
    d = evaluate(load("p-008"), profile, ledger, [], now=NOW)
    assert d.verdict == "SILENT"
    assert d.code == "already_resolved"
    assert d.evidence["status"] == "applied"


def test_experience_shortfall_is_ineligible(profile, ledger):
    d = evaluate(load("p-010"), profile, ledger, [], now=NOW)
    assert d.verdict == "INELIGIBLE"
    assert d.code == "ineligible_experience"
    assert d.evidence["required_years"] > d.evidence["profile_years"]


def test_work_authorization_is_ineligible(profile, ledger):
    d = evaluate(load("p-009"), profile, ledger, [], now=NOW)
    assert d.verdict == "INELIGIBLE"
    assert d.code == "ineligible_work_authorization"


def test_advertisement_is_not_a_posting(profile, ledger):
    d = evaluate(load("p-012"), profile, ledger, [], now=NOW)
    assert d.verdict == "SILENT"
    assert d.code == "not_a_posting"


def test_soft_flags_leave_judgement_to_agent(profile, ledger):
    d = evaluate(load("p-004"), profile, ledger, [], now=NOW)
    assert d.verdict == "PASS"
    assert any(f.startswith("time_over_budget") for f in d.soft_flags)
    assert any(f.startswith("onsite_conflict") for f in d.soft_flags)


def test_title_normalisation():
    assert canon_title("[재공지] 2027 AI 에이전트 챌린지 참가자 모집") == canon_title("2027 AI 에이전트 챌린지")
    assert title_similarity("AI 에이전트 챌린지 같이 나가실 분? (12/17 마감)", "2027 AI 에이전트 챌린지 — 예선 참가자 모집") > 0.5


def test_fingerprint_is_stable():
    assert fingerprint(load("p-001")) == fingerprint(load("p-001"))
    assert fingerprint(load("p-001")) != fingerprint(load("p-005"))
