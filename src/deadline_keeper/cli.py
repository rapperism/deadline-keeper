"""마감지기 CLI.

예)
  python -m deadline_keeper.cli list
  python -m deadline_keeper.cli gate p-001
  python -m deadline_keeper.cli run --all
  python -m deadline_keeper.cli run --id run-01
  python -m deadline_keeper.cli run --all --offline      # 키 없이 규칙 스텁으로 재현
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .gate import evaluate, fingerprint
from .models import LedgerEntry
from .pipeline import load_calendar, load_inbox, load_ledger, load_profile, run_scenario
from .scenarios import build_scenarios
from .trace import enable_langsmith


def _root() -> Path:
    return Path(os.environ.get("DEADLINE_KEEPER_ROOT", Path.cwd()))


def cmd_list(args: argparse.Namespace) -> int:
    inbox = load_inbox(Path(args.data) / "inbox")
    for pid, p in inbox.items():
        deadline = p.apply_by.isoformat() if p.apply_by else "-"
        print(f"{pid}  {deadline}  {p.source:9s} {p.title}")
    return 0


def cmd_gate(args: argparse.Namespace) -> int:
    data = Path(args.data)
    inbox = load_inbox(data / "inbox")
    posting = inbox[args.posting_id]
    decision = evaluate(posting, load_profile(data / "profile.yaml"), load_ledger(data / "ledger.json"), [])
    print(json.dumps({"posting_id": posting.posting_id, "fingerprint": fingerprint(posting), **decision.to_dict()}, ensure_ascii=False, indent=2))
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    data = Path(args.data)
    runs = Path(args.runs)
    scenarios = build_scenarios(data)
    if not args.all:
        wanted = args.id or [s["id"] for s in scenarios]
        scenarios = [s for s in scenarios if s["id"] in wanted]
    if not scenarios:
        print("실행할 시나리오가 없습니다.", file=sys.stderr)
        return 2

    traced = enable_langsmith()
    if traced:
        print("LangSmith 추적: 켜짐")

    results = []
    for scn in scenarios:
        print(f"▶ {scn['id']} — {scn['situation']}")
        summary = run_scenario(
            scn,
            data_dir=data,
            runs_dir=runs,
            model=args.model,
            offline=args.offline,
        )
        for e in summary["events"]:
            print(
                f"   {e['posting_id']}: gate={e['gate']['verdict']}({e['gate']['code']}) "
                f"decision={e['decision']} outcome={e['outcome']} "
                f"cal+{e['calendar_events_added']} tools={e['tool_calls']}"
            )
        results.append(summary)

    if args.all:
        write_index(runs, results)
    return 0


def cmd_index(args: argparse.Namespace) -> int:
    runs_dir = Path(args.runs)
    summaries = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(runs_dir.glob("run-*/run.json"))]
    write_index(runs_dir, summaries)
    print(f"{len(summaries)}건으로 runs/INDEX.md 를 갱신했습니다.")
    return 0


def write_index(runs_dir: Path, summaries: list[dict]) -> None:
    lines = [
        "# 핵심 실행 기록 (runs/INDEX.md)",
        "",
        "각 실행은 `runs/<id>/` 에 들어 있습니다:",
        "`input/`(그때의 프로필·원장·캘린더 스냅샷) · `trace.jsonl`(단계별 기록) · `artifacts/`(제안·초안·캘린더 전후) · `result.md`(요약)",
        "",
        "| # | 실행 | 상황 | 기대 | 결과 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for s in summaries:
        outs = ", ".join(f"{e['posting_id']}→{e['outcome']}" for e in s["events"])
        lines.append(f"| {s.get('run_id')} | {s['run_id']} | {s['situation']} | {s['expect']} | {outs} |")
    lines.append("")
    lines.append("마지막 갱신: " + __import__("datetime").datetime.now().isoformat(timespec="seconds"))
    (runs_dir / "INDEX.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="deadline-keeper", description="마감지기 — 공고 필터 + 초안 비서")
    parser.add_argument("--data", default=str(_root() / "data"))
    parser.add_argument("--runs", default=str(_root() / "runs"))
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="inbox 공고 목록").set_defaults(func=cmd_list)

    p_gate = sub.add_parser("gate", help="규칙 게이트만 확인")
    p_gate.add_argument("posting_id")
    p_gate.set_defaults(func=cmd_gate)

    p_run = sub.add_parser("run", help="시나리오 실행")
    p_run.add_argument("--all", action="store_true")
    p_run.add_argument("--id", action="append")
    p_run.add_argument("--model", default=None)
    p_run.add_argument("--offline", action="store_true", help="모델 없이 규칙 스텁으로 실행(테스트·재현)")
    p_run.set_defaults(func=cmd_run)

    sub.add_parser("index", help="runs/*/run.json 으로 INDEX.md 다시 만들기").set_defaults(func=cmd_index)

    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
