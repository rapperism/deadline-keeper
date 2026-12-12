"""1차 규칙 게이트.

에이전트를 부르기 전에 결정적으로 끝낼 수 있는 것(중복·마감·이미 응모)을 먼저 걸러
LLM 호출을 아끼고, 남은 판단(관심·투입 시간·자격 해석)만 Deep Agents 에 넘긴다.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any

from .models import KST, LedgerEntry, Posting

# 제목 정규화에서 지우는 토큰 — 채널마다 제목에 붙는 수식어
_NOISE_TOKENS = [
    "재공지", "정정공고", "정정", "긴급", "마감임박", "마감 임박", "신규", "추가모집",
    "참가자", "참가", "모집", "공고", "안내", "공지", "알림", "공유", "같이나가실분",
]
_BRACKET_RE = re.compile(r"[\[\(【<](.*?)[\]\)】>]")


def canon_title(title: str) -> str:
    """제목 비교용 정규화: 대괄호 수식어·노이즈 토큰·기호를 제거한다."""
    t = unicodedata.normalize("NFKC", title)

    def _drop(m: re.Match[str]) -> str:
        inner = m.group(1)
        # (정정공고) 처럼 수식어만 든 괄호는 통째로 버리고, (12/17 마감) 도 버린다
        return " "

    t = _BRACKET_RE.sub(_drop, t)
    for tok in _NOISE_TOKENS:
        t = t.replace(tok, " ")
    t = re.sub(r"[^0-9a-zA-Z가-힣]+", "", t)
    return t.lower()


def title_similarity(a: str, b: str) -> float:
    ca, cb = canon_title(a), canon_title(b)
    if not ca or not cb:
        return 0.0
    return SequenceMatcher(None, ca, cb).ratio()


def fingerprint(posting: Posting) -> str:
    """(주최 · 마감일 · 정규화 제목) 해시 — 같은 공고인지 보는 1차 키."""
    apply_date = posting.apply_by.date().isoformat() if posting.apply_by else "-"
    raw = f"{posting.host.strip().lower()}|{apply_date}|{canon_title(posting.title)}"
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def loose_match(a: Posting, b: Posting) -> tuple[bool, float]:
    """해시가 달라도 같은 공고로 볼 수 있는 완화 조건.

    같은 주최·같은 마감 시각이고 제목 유사도가 0.5 이상이면 같은 건으로 본다.
    (채널마다 제목을 새로 써 붙이는 경우를 잡기 위한 것)
    """
    sim = title_similarity(a.title, b.title)
    same_host = a.host.strip().lower() == b.host.strip().lower()
    same_deadline = (a.apply_by == b.apply_by) if (a.apply_by and b.apply_by) else False
    if sim >= 0.85:
        return True, sim
    if same_host and same_deadline and sim >= 0.5:
        return True, sim
    return False, sim


@dataclass
class GateDecision:
    """게이트 판단 1건. verdict: PASS | CORRECTION | SILENT | INELIGIBLE"""

    verdict: str
    code: str
    reason: str
    evidence: dict[str, Any] = field(default_factory=dict)
    soft_flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "code": self.code,
            "reason": self.reason,
            "evidence": self.evidence,
            "soft_flags": self.soft_flags,
        }


def _profile_years(profile: dict) -> int:
    return int(((profile.get("eligibility") or {}).get("years_experience")) or 0)


def _profile_employment(profile: dict) -> str:
    return str(((profile.get("eligibility") or {}).get("employment")) or "")


def _profile_auth(profile: dict) -> str:
    return str(((profile.get("eligibility") or {}).get("work_authorization")) or "KR")


def _availability(profile: dict) -> float:
    return float(profile.get("availability_hours_per_week") or 0)


def evaluate(
    posting: Posting,
    profile: dict,
    ledger: list[LedgerEntry],
    seen: list[dict],
    now: datetime | None = None,
) -> GateDecision:
    """공고 1건을 규칙으로 판정한다."""
    now = now or datetime.now(KST)
    req = posting.requirements or {}
    fp = fingerprint(posting)

    # 1) 공고가 아닌 것 (광고·뉴스레터) — 마감이 없고 요구 조건도 비어 있음
    if posting.apply_by is None and not req:
        return GateDecision(
            verdict="SILENT",
            code="not_a_posting",
            reason="접수 마감과 요구 조건이 없는 메일(광고·뉴스레터)이라 공고로 다루지 않음",
            evidence={"title": posting.title, "source": posting.source, "apply_by": None},
        )

    # 2) 정정 공고 — 이전 원문·초안이 있으면 '갱신' 대상
    if posting.revision_of:
        target = next((e for e in ledger if e.posting_id == posting.revision_of), None)
        prev = next((s for s in seen if s.get("posting_id") == posting.revision_of), None)
        if target or prev:
            return GateDecision(
                verdict="CORRECTION",
                code="correction",
                reason=f"{posting.revision_of} 의 정정 공고 — 앞선 초안을 갱신해야 함",
                evidence={
                    "revision_of": posting.revision_of,
                    "ledger_status": target.status if target else None,
                    "previous_title": (target.title if target else (prev or {}).get("title")),
                    "previous_apply_by": (target.apply_by if target else (prev or {}).get("apply_by")),
                    "new_apply_by": posting.apply_by.isoformat() if posting.apply_by else None,
                    "matched_by": "ledger" if target else "seen",
                },
            )

    # 3) 마감 경과
    if posting.apply_by and posting.apply_by < now:
        return GateDecision(
            verdict="SILENT",
            code="deadline_passed",
            reason=f"접수 마감({posting.apply_by.isoformat()})이 이미 지남",
            evidence={
                "apply_by": posting.apply_by.isoformat(),
                "now": now.isoformat(),
                "hours_passed": round((now - posting.apply_by).total_seconds() / 3600, 1),
            },
        )

    # 4) 중복 — 이미 본 공고(다른 채널 재게시)
    for s in seen:
        if s.get("fingerprint") == fp:
            return GateDecision(
                verdict="SILENT",
                code="duplicate_same_fingerprint",
                reason=f"{s.get('posting_id')} 와 같은 공고(지문 일치) — 이미 처리함",
                evidence={
                    "matched_posting_id": s.get("posting_id"),
                    "matched_channel": s.get("channel"),
                    "fingerprint": fp,
                    "title_similarity": 1.0,
                },
            )

    # 5) 중복 / 이미 응모 — 원장과 대조
    for entry in ledger:
        if entry.fingerprint == fp:
            same = _same_as_posting(posting, entry)
            return GateDecision(
                verdict="SILENT",
                code="already_resolved",
                reason=f"원장에 {entry.posting_id} 로 {entry.status} 상태 — 다시 개입하지 않음",
                evidence={
                    "matched_posting_id": entry.posting_id,
                    "status": entry.status,
                    "fingerprint": fp,
                    "title_similarity": round(same, 3),
                    "applied_at": entry.applied_at,
                },
            )

    for s in seen:
        if s.get("posting_id") is None:
            continue
        prev_posting = _pseudo_posting(s)
        is_same, sim = loose_match(posting, prev_posting)
        if is_same:
            return GateDecision(
                verdict="SILENT",
                code="duplicate_other_channel",
                reason=f"{s.get('posting_id')}({s.get('channel')})와 같은 공고 — 채널만 다름",
                evidence={
                    "matched_posting_id": s.get("posting_id"),
                    "matched_channel": s.get("channel"),
                    "title_similarity": round(sim, 3),
                    "same_host": prev_posting.host.strip().lower() == posting.host.strip().lower(),
                    "same_deadline": prev_posting.apply_by == posting.apply_by,
                    "canon_title": canon_title(posting.title),
                    "matched_canon_title": canon_title(str(s.get("title", ""))),
                },
            )

    # 6) 자격 하드 조건
    years = _profile_years(profile)
    min_years = int(req.get("min_years_experience") or 0)
    if min_years and years < min_years:
        return GateDecision(
            verdict="INELIGIBLE",
            code="ineligible_experience",
            reason=f"요구 경력 {min_years}년 > 보유 {years}년 — 추천하지 않음",
            evidence={"required_years": min_years, "profile_years": years},
        )

    employment = _profile_employment(profile)
    allowed_employment = req.get("employment") or []
    if allowed_employment and employment and employment not in allowed_employment:
        return GateDecision(
            verdict="INELIGIBLE",
            code="ineligible_employment",
            reason=f"지원 자격({', '.join(allowed_employment)})에 '{employment}' 이(가) 없음",
            evidence={"required_employment": allowed_employment, "profile_employment": employment},
        )

    required_auth = req.get("work_authorization")
    if required_auth and required_auth != _profile_auth(profile):
        return GateDecision(
            verdict="INELIGIBLE",
            code="ineligible_work_authorization",
            reason=f"거주·취업 자격이 {required_auth} 로 한정된 공고 — 추천하지 않음",
            evidence={"required_authorization": required_auth, "profile_authorization": _profile_auth(profile)},
        )

    # 7) 통과 — 남은 판단(투입 시간·관심·현장 조건)은 에이전트가 원문을 읽고 판단
    soft: list[str] = []
    avail = _availability(profile)
    effort = posting.effort_hours_per_week
    if effort is not None and avail and effort > avail:
        soft.append(f"time_over_budget: 요구 주 {effort}시간 > 가용 {avail}시간")
    onsite = str(req.get("onsite") or "")
    can_travel = bool((profile.get("eligibility") or {}).get("can_travel", True))
    if onsite and ("서울" in onsite or "오프라인" in onsite) and not can_travel:
        soft.append(f"onsite_conflict: '{onsite}' 이지만 이동 가능 시간 없음")
    fields = req.get("fields") or []
    interests = profile.get("interests") or []
    if fields and interests and not set(fields) & set(interests):
        soft.append(f"interest_mismatch: 공고 분야 {fields} ∩ 관심 {interests} = 없음")

    return GateDecision(
        verdict="PASS",
        code="pass",
        reason="중복·마감·자격 하드 조건 통과 — Deep Agents 판단으로 넘김",
        evidence={"fingerprint": fp, "days_left": round(posting.days_left or 0, 2)},
        soft_flags=soft,
    )


def _same_as_posting(posting: Posting, entry: LedgerEntry) -> float:
    pseudo = Posting(
        posting_id=entry.posting_id,
        title=entry.title,
        host=entry.host,
        source="ledger",
        channel="ledger",
        received_at=datetime.now(KST),
        body="",
        apply_by=None,
    )
    return title_similarity(posting.title, pseudo.title)


def _pseudo_posting(record: dict) -> Posting:
    from .models import parse_dt

    return Posting(
        posting_id=str(record.get("posting_id")),
        title=str(record.get("title", "")),
        host=str(record.get("host", "")),
        source="seen",
        channel=str(record.get("channel", "")),
        received_at=datetime.now(KST),
        body="",
        apply_by=parse_dt(record.get("apply_by")),
    )
