"""실행 기록 — 모든 단계를 JSONL 한 줄씩 남긴다.

키가 있으면 같은 실행이 LangSmith 로도 전송된다(LANGCHAIN_TRACING_V2). 이 파일은
키가 없어도 남으므로, 제출물의 '핵심 실행 기록'은 이 JSONL 만으로 재현·검증된다.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from .models import KST


def enable_langsmith(project: str | None = None) -> bool:
    """환경변수에 LangSmith 키가 있으면 추적을 켠다. 켰는지 여부를 돌려준다."""
    api_key = os.environ.get("LANGSMITH_API_KEY") or os.environ.get("LANGCHAIN_API_KEY")
    if not api_key:
        return False
    os.environ.setdefault("LANGSMITH_TRACING", "true")
    os.environ.setdefault("LANGSMITH_PROJECT", project or os.environ.get("LANGSMITH_PROJECT", "deadline-keeper"))
    os.environ.setdefault("LANGCHAIN_TRACING_V2", os.environ["LANGSMITH_TRACING"])
    return True


class TraceWriter:
    """runs/<run_id>/trace.jsonl 을 쓰는 기록기."""

    def __init__(self, path: str | Path, run_id: str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.run_id = run_id
        self._fh = self.path.open("a", encoding="utf-8")

    def write(self, stage: str, event_id: str | None = None, **fields: Any) -> None:
        entry = {
            "ts": datetime.now(KST).isoformat(timespec="milliseconds"),
            "run_id": self.run_id,
            "stage": stage,
            "event_id": event_id,
            **fields,
        }
        self._fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()

    def __enter__(self) -> "TraceWriter":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
