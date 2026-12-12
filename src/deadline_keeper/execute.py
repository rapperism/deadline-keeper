"""실행 단계 — 승인된 제안만 외부 상태(캘린더)에 반영한다.

제출본은 dry-run 기록기로 실행해 `artifacts/*.calendar.json` 에 전후 상태를 남긴다.
실제 Google Calendar 쓰기를 붙일 자리는 `CalendarWriter` 구현을 갈아 끼우는 곳이다.
"""
from __future__ import annotations

from typing import Any, Protocol


class CalendarWriter(Protocol):
    def add_events(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]: ...


class FileCalendarWriter:
    """캘린더 dict 를 그대로 들고 있는 dry-run 구현(파일 저장은 pipeline 이 한다)."""

    def __init__(self, calendar: dict[str, Any]):
        self.calendar = calendar

    def add_events(self, events: list[dict[str, Any]]) -> list[dict[str, Any]]:
        existing = list(self.calendar.get("events", []))
        added: list[dict[str, Any]] = []
        for i, ev in enumerate(events):
            entry = {
                "event_id": f"cal-new-{len(existing) + i + 1}",
                "title": ev.get("title"),
                "start": ev.get("date"),
                "end": ev.get("date"),
                "source": "deadline-keeper",
                "memo": ev.get("memo", ""),
            }
            added.append(entry)
        self.calendar["events"] = existing + added
        return added


def apply(calendar: dict[str, Any], proposals: list[dict[str, Any]], approved: bool) -> dict[str, Any]:
    """승인 여부에 따라 캘린더 반영 결과를 만든다. 거절이면 아무 것도 바뀌지 않는다."""
    before = [dict(e) for e in calendar.get("events", [])]
    if not approved:
        return {
            "approved": False,
            "calendar_before": before,
            "calendar_after": before,
            "calendar_events_added": [],
            "calendar_changed": False,
        }
    writer = FileCalendarWriter({"events": before})
    added = writer.add_events(proposals)
    after = writer.calendar["events"]
    return {
        "approved": True,
        "calendar_before": before,
        "calendar_after": after,
        "calendar_events_added": added,
        "calendar_changed": bool(added),
    }
