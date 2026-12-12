"""한 시나리오(=실행 기록 1건)를 데이터 → 판단 → 승인 → 실행 → 기록까지 돌린다."""
from __future__ import annotations

import json
import shutil
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from .execute import apply as apply_calendar
from .gate import fingerprint
from .graph import run_event
from .ingest import load_calendar, load_inbox, load_ledger, load_profile
from .models import KST, LedgerEntry, Posting
from .tools import RunContext
from .trace import TraceWriter

DATA_FILES = ("profile.yaml", "ledger.json", "calendar.json")


def deep_merge(base: dict, override: dict) -> dict:
    out = deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = deepcopy(v)
    return out


def _draft_markdown(posting: Posting, proposal: dict) -> str:
    draft = proposal.get("draft") or {}
    lines = [f"# {posting.title}", "", f"- 주최: {posting.host}", f"- 마감: {posting.apply_by.isoformat() if posting.apply_by else '-'}", ""]
    if draft.get("intro"):
        lines += [draft["intro"], ""]
    for a in draft.get("answers") or []:
        lines += [f"## {a.get('question', '문항')}", "", str(a.get("answer", "")), ""]
        if a.get("evidence"):
            lines += [f"> 근거: {a['evidence']}", ""]
    if draft.get("why_now"):
        lines += ["## 지금 해야 하는 이유", ""] + [f"- {w}" for w in draft["why_now"]] + [""]
    return "\n".join(lines)


def run_scenario(
    scenario: dict[str, Any],
    *,
    data_dir: Path,
    runs_dir: Path,
    model: str | None = None,
    offline: bool = False,
    clean: bool = True,
) -> dict[str, Any]:
    run_id = scenario["id"]
    run_dir = runs_dir / run_id
    if clean and run_dir.exists():
        shutil.rmtree(run_dir)
    (run_dir / "artifacts").mkdir(parents=True, exist_ok=True)

    base_profile = load_profile(data_dir / "profile.yaml")
    profile = deep_merge(base_profile, scenario.get("profile_override") or {})
    ledger = load_ledger(data_dir / "ledger.json")
    calendar = load_calendar(data_dir / "calendar.json")
    inbox = load_inbox(data_dir / "inbox")

    previous_drafts = {e.posting_id: e.draft for e in ledger if e.draft}
    seen = [dict(s) for s in scenario.get("prior_seen") or []]

    (run_dir / "input").mkdir(exist_ok=True)
    (run_dir / "input" / "profile.yaml").write_text(
        yaml.safe_dump(profile, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    (run_dir / "input" / "ledger.json").write_text(
        json.dumps({"entries": [e.to_dict() for e in ledger]}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (run_dir / "input" / "calendar.json").write_text(json.dumps(calendar, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "input" / "seen.json").write_text(json.dumps(seen, ensure_ascii=False, indent=2), encoding="utf-8")

    events = [inbox[Path(f).stem] for f in scenario["events"]]
    summary: dict[str, Any] = {
        "run_id": run_id,
        "situation": scenario.get("situation", ""),
        "expect": scenario.get("expect", ""),
        "model": "offline-stub" if offline else (model or "default"),
        "started_at": __import__("datetime").datetime.now(KST).isoformat(),
        "events": [],
    }

    with TraceWriter(run_dir / "trace.jsonl", run_id) as trace:
        trace.write(
            "run_start",
            situation=summary["situation"],
            expect=summary["expect"],
            model=summary["model"],
            profile_interests=profile.get("interests"),
            availability_hours_per_week=profile.get("availability_hours_per_week"),
            ledger_ids=[e.posting_id for e in ledger],
            prior_seen=[s.get("posting_id") for s in seen],
        )

        for posting in events:
            pid = posting.posting_id
            trace.write(
                "ingest",
                pid,
                source=posting.source,
                channel=posting.channel,
                title=posting.title,
                host=posting.host,
                received_at=posting.received_at.isoformat(),
                apply_by=posting.apply_by.isoformat() if posting.apply_by else None,
                fingerprint=fingerprint(posting),
            )

            ctx = RunContext(
                postings=dict(inbox),
                profile=profile,
                ledger=ledger,
                calendar=calendar,
                previous_drafts=previous_drafts,
                seen=seen,
                run_dir=str(run_dir),
            )

            def _capture_interrupt(payload: dict | None, _pid: str = pid) -> None:
                nonlocal interrupt_payload
                interrupt_payload = payload

            interrupt_payload: dict | None = None
            state = run_event(
                ctx,
                posting,
                thread_id=f"{run_id}-{pid}",
                model=model,
                offline=offline,
                approval=scenario.get("approval"),
                on_interrupt=_capture_interrupt,
            )

            gate = state.get("gate") or {}
            trace.write("gate", pid, **gate)

            agent_meta = state.get("agent_meta") or {}
            if agent_meta:
                trace.write(
                    "agent",
                    pid,
                    ok=agent_meta.get("ok"),
                    model=agent_meta.get("model"),
                    attempts=agent_meta.get("attempts"),
                    usage=agent_meta.get("usage"),
                    tool_calls=agent_meta.get("tool_calls"),
                    final_message=agent_meta.get("final_message"),
                    errors=agent_meta.get("errors"),
                )

            proposal = state.get("proposal") or {}
            if proposal:
                trace.write(
                    "proposal",
                    pid,
                    decision=proposal.get("decision"),
                    reason=proposal.get("reason"),
                    evidence_quotes=proposal.get("evidence_quotes"),
                    calendar_proposals=proposal.get("calendar_proposals"),
                    changes=proposal.get("changes"),
                )

            approval = state.get("approval")
            if approval:
                trace.write("approval_requested", pid, payload=interrupt_payload)
                trace.write("approval_decision", pid, **approval)

            execution = state.get("execution") or {}
            trace.write(
                "execute",
                pid,
                approved=execution.get("approved"),
                calendar_changed=execution.get("calendar_changed"),
                calendar_events_added=execution.get("calendar_events_added"),
                draft_saved=execution.get("draft_saved"),
                note=execution.get("note"),
            )
            trace.write(
                "outcome",
                pid,
                outcome=state.get("outcome"),
                reason=state.get("outcome_reason"),
            )

            # 산출물 저장 (제안은 승인 여부와 무관하게 '제안'으로 보관)
            if proposal:
                (run_dir / "artifacts" / f"{pid}.proposal.json").write_text(
                    json.dumps(proposal, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            if proposal.get("draft"):
                (run_dir / "artifacts" / f"{pid}.draft.md").write_text(
                    _draft_markdown(posting, proposal), encoding="utf-8"
                )
            if execution:
                (run_dir / "artifacts" / f"{pid}.calendar.json").write_text(
                    json.dumps(
                        {
                            "approved": execution.get("approved"),
                            "before": execution.get("calendar_before"),
                            "after": execution.get("calendar_after"),
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

            summary["events"].append(
                {
                    "posting_id": pid,
                    "title": posting.title,
                    "gate": {"verdict": gate.get("verdict"), "code": gate.get("code"), "reason": gate.get("reason")},
                    "decision": proposal.get("decision"),
                    "outcome": state.get("outcome"),
                    "outcome_reason": state.get("outcome_reason"),
                    "approved": execution.get("approved"),
                    "calendar_events_added": len(execution.get("calendar_events_added") or []),
                    "tool_calls": [c.get("name") for c in (agent_meta.get("tool_calls") or [])],
                }
            )

            # 같은 실행 안에서 다음 이벤트는 '이미 본 공고'로 취급한다
            seen.append(
                {
                    "posting_id": pid,
                    "title": posting.title,
                    "host": posting.host,
                    "channel": posting.channel,
                    "apply_by": posting.apply_by.isoformat() if posting.apply_by else None,
                    "fingerprint": fingerprint(posting),
                }
            )

    (run_dir / "run.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (run_dir / "result.md").write_text(_render_result(summary), encoding="utf-8")
    return summary


def _render_result(summary: dict[str, Any]) -> str:
    lines = [
        f"# {summary['run_id']} — {summary['situation']}",
        "",
        f"- 기대 동작: {summary['expect']}",
        f"- 모델: {summary['model']}",
        f"- 시작: {summary['started_at']}",
        "",
        "| 공고 | 게이트 | 에이전트 판단 | 최종 | 근거 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for e in summary["events"]:
        gate = e["gate"]
        lines.append(
            f"| {e['posting_id']} {e['title']} | {gate['verdict']} ({gate['code']}) | "
            f"{e['decision'] or '-'} | {e['outcome']} | {e['outcome_reason'] or ''} |"
        )
    lines += [
        "",
        "자세한 단계는 `trace.jsonl`, 제안 원문은 `artifacts/` 를 보세요.",
        "",
    ]
    return "\n".join(lines)
