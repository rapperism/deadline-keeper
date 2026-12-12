"""오프라인(규칙 스텁) 파이프라인 테스트 — 키 없이 전 구간이 도는지 확인한다."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from deadline_keeper.pipeline import run_scenario  # noqa: E402
from deadline_keeper.scenarios import build_scenarios  # noqa: E402

DATA = ROOT / "data"


def _scn(run_id: str) -> dict:
    return next(s for s in build_scenarios(DATA) if s["id"] == run_id)


def test_approve_flow_writes_calendar(tmp_path):
    summary = run_scenario(_scn("run-01"), data_dir=DATA, runs_dir=tmp_path, offline=True)
    event = summary["events"][0]
    assert event["outcome"] == "acted"
    assert event["calendar_events_added"] >= 1

    cal = json.loads((tmp_path / "run-01" / "artifacts" / "p-001.calendar.json").read_text(encoding="utf-8"))
    assert cal["approved"] is True
    assert len(cal["after"]) > len(cal["before"])
    assert (tmp_path / "run-01" / "artifacts" / "p-001.draft.md").exists()
    trace = [json.loads(line) for line in (tmp_path / "run-01" / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [t["stage"] for t in trace][:2] == ["run_start", "ingest"]
    assert any(t["stage"] == "approval_requested" for t in trace)


def test_reject_changes_nothing(tmp_path):
    summary = run_scenario(_scn("run-05"), data_dir=DATA, runs_dir=tmp_path, offline=True)
    assert summary["events"][0]["outcome"] == "rejected"
    cal = json.loads((tmp_path / "run-05" / "artifacts" / "p-005.calendar.json").read_text(encoding="utf-8"))
    assert cal["approved"] is False
    assert cal["before"] == cal["after"]
    trace = [json.loads(line) for line in (tmp_path / "run-05" / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    decision = [t for t in trace if t["stage"] == "approval_decision"][0]
    assert decision["approved"] is False
    assert "캘린더 등록은 하지 말고" in decision["note"]
    # 초안은 '제안' 산출물로 남지만, 캘린더·원장 같은 외부 상태는 그대로다
    assert summary["events"][0]["calendar_events_added"] == 0


def test_duplicate_stays_silent(tmp_path):
    summary = run_scenario(_scn("run-02"), data_dir=DATA, runs_dir=tmp_path, offline=True)
    assert [e["outcome"] for e in summary["events"]] == ["silent", "silent"]
    trace = [json.loads(line) for line in (tmp_path / "run-02" / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
    assert not any(t["stage"] == "agent" for t in trace)


def test_personalization_changes_outcome(tmp_path):
    before = run_scenario(_scn("run-06a"), data_dir=DATA, runs_dir=tmp_path, offline=True)
    after = run_scenario(_scn("run-06b"), data_dir=DATA, runs_dir=tmp_path, offline=True)
    assert before["events"][0]["decision"] == "SKIP"
    assert after["events"][0]["decision"] == "ACT"
