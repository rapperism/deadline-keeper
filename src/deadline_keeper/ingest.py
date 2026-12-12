"""입력 단계 — inbox 파일과 보유 자산(프로필·원장·캘린더)을 읽어 이벤트로 만든다."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from .models import LedgerEntry, Posting


def load_profile(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_ledger(path: Path) -> list[LedgerEntry]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [LedgerEntry.from_dict(e) for e in data.get("entries", [])]


def load_calendar(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_inbox(inbox_dir: Path) -> dict[str, Posting]:
    """inbox/*.json 을 공고 ID 기준 사전으로 읽는다."""
    postings: dict[str, Posting] = {}
    for f in sorted(inbox_dir.glob("*.json")):
        posting = Posting.from_dict(json.loads(f.read_text(encoding="utf-8")))
        postings[posting.posting_id] = posting
    return postings


def scan_new(data_dir: Path, seen_fingerprints: set[str]) -> list[Posting]:
    """아직 보지 않은(지문이 없는) 공고만 도착 순서대로 돌려준다."""
    from .gate import fingerprint

    inbox = load_inbox(data_dir / "inbox")
    fresh = [p for p in inbox.values() if fingerprint(p) not in seen_fingerprints]
    return sorted(fresh, key=lambda p: p.received_at)
