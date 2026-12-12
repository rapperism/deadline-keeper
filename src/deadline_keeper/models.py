"""마감지기(deadline-keeper) — 공고 원문·원장·프로필 데이터 모델."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Any

KST = timezone(timedelta(hours=9))


def parse_dt(value: str | None) -> datetime | None:
    """ISO-8601 문자열을 KST aware datetime 으로 바꾼다."""
    if not value:
        return None
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return dt.astimezone(KST)


@dataclass
class Posting:
    """inbox/ 에 도착한 공고 1건."""

    posting_id: str
    title: str
    host: str
    source: str
    channel: str
    received_at: datetime
    body: str
    url: str = ""
    apply_by: datetime | None = None
    announce_at: str | None = None
    requirements: dict[str, Any] = field(default_factory=dict)
    effort_hours_per_week: float | None = None
    revision_of: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Posting":
        return cls(
            posting_id=str(d["posting_id"]),
            title=str(d.get("title", "")),
            host=str(d.get("host", "")),
            source=str(d.get("source", "")),
            channel=str(d.get("channel", "")),
            received_at=parse_dt(d.get("received_at")) or datetime.now(KST),
            body=str(d.get("body", "")),
            url=str(d.get("url", "")),
            apply_by=parse_dt(d.get("apply_by")),
            announce_at=d.get("announce_at"),
            requirements=dict(d.get("requirements") or {}),
            effort_hours_per_week=d.get("effort_hours_per_week"),
            revision_of=d.get("revision_of"),
            raw=d,
        )

    def to_dict(self) -> dict[str, Any]:
        d = dict(self.raw)
        d.update(
            {
                "posting_id": self.posting_id,
                "title": self.title,
                "host": self.host,
                "source": self.source,
                "channel": self.channel,
                "received_at": self.received_at.isoformat(),
                "body": self.body,
                "url": self.url,
                "apply_by": self.apply_by.isoformat() if self.apply_by else None,
                "announce_at": self.announce_at,
                "requirements": self.requirements,
                "effort_hours_per_week": self.effort_hours_per_week,
                "revision_of": self.revision_of,
            }
        )
        return d

    @property
    def days_left(self) -> float | None:
        if not self.apply_by:
            return None
        return (self.apply_by - datetime.now(KST)).total_seconds() / 86400

    def text_for_agent(self) -> str:
        """에이전트의 읽기 도구가 돌려주는 원문 텍스트."""
        lines = [
            f"[공고 ID] {self.posting_id}",
            f"[제목] {self.title}",
            f"[주최] {self.host}",
            f"[채널] {self.source} / {self.channel}",
            f"[도착] {self.received_at.isoformat()}",
            f"[접수 마감] {self.apply_by.isoformat() if self.apply_by else '없음'}",
            f"[발표] {self.announce_at or '-'}",
            f"[주당 투입] {self.effort_hours_per_week if self.effort_hours_per_week is not None else '-'}시간",
            f"[요구 조건] {json.dumps(self.requirements, ensure_ascii=False)}",
        ]
        if self.revision_of:
            lines.append(f"[정정 대상] {self.revision_of}")
        lines += ["", "----- 원문 -----", self.body]
        return "\n".join(lines)


@dataclass
class LedgerEntry:
    """보유 원장(ledger.json)의 한 줄 — 이미 응모했거나 종결된 공고."""

    posting_id: str
    status: str  # applied | won | rejected | withdrawn
    title: str
    host: str
    fingerprint: str = ""
    apply_by: str | None = None
    applied_at: str | None = None
    draft: dict[str, Any] | None = None
    note: str = ""

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "LedgerEntry":
        return cls(
            posting_id=str(d["posting_id"]),
            status=str(d.get("status", "applied")),
            title=str(d.get("title", "")),
            host=str(d.get("host", "")),
            fingerprint=str(d.get("fingerprint", "")),
            apply_by=d.get("apply_by"),
            applied_at=d.get("applied_at"),
            draft=d.get("draft"),
            note=str(d.get("note", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "posting_id": self.posting_id,
            "status": self.status,
            "title": self.title,
            "host": self.host,
            "fingerprint": self.fingerprint,
            "apply_by": self.apply_by,
            "applied_at": self.applied_at,
            "draft": self.draft,
            "note": self.note,
        }

    def text_for_agent(self) -> str:
        head = f"{self.posting_id} · {self.status} · {self.host} · {self.title} (마감 {self.apply_by or '-'})"
        if self.note:
            head += f"\n  메모: {self.note}"
        if self.draft:
            head += "\n  이전 초안: " + json.dumps(self.draft, ensure_ascii=False)
        return head
