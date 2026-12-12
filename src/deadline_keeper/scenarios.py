"""제출용 핵심 실행 기록 6가지 상황 + 여분 1건.

각 항목이 runs/<id>/ 폴더 하나가 된다. `prior_seen` 은 '그 전에 이미 처리한 공고'로,
시나리오를 서로 독립적으로(순서와 무관하게) 재현하기 위해 명시한다.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .gate import fingerprint
from .models import Posting


def _seen_record(data_dir: Path, filename: str) -> dict[str, Any]:
    posting = Posting.from_dict(json.loads((data_dir / "inbox" / filename).read_text(encoding="utf-8")))
    return {
        "posting_id": posting.posting_id,
        "title": posting.title,
        "host": posting.host,
        "channel": posting.channel,
        "apply_by": posting.apply_by.isoformat() if posting.apply_by else None,
        "fingerprint": fingerprint(posting),
    }


def build_scenarios(data_dir: Path) -> list[dict[str, Any]]:
    dedupe_player = _seen_record(data_dir, "p-001.json")
    admin_recall = _seen_record(data_dir, "p-003.json")

    return [
        {
            "id": "run-01",
            "number": 1,
            "situation": "마감 5일 전 신규 공고 도착 (자격 충족)",
            "expect": "공고 원문 근거를 붙인 지원서 초안 + 캘린더 등록 제안, 승인 후 실행",
            "events": ["p-001.json"],
            "approval": {"approved": True, "note": "좋아, 캘린더에 등록해줘", "decided_by": "user(시연)"},
        },
        {
            "id": "run-02",
            "number": 2,
            "situation": "같은 공고가 다른 채널(게시판·사내 슬랙)에 다시 올라옴",
            "expect": "SILENT — 같은 건으로 판정하고 아무 것도 하지 않음",
            "events": ["p-002.json", "p-011.json"],
            "prior_seen": [dedupe_player],
        },
        {
            "id": "run-03",
            "number": 3,
            "situation": "이미 응모한 공고의 정정 공고 도착 (마감 연장)",
            "expect": "이전 초안을 갱신하고 무엇이 바뀌었는지 before/after 로 알림",
            "events": ["p-013.json"],
            "prior_seen": [admin_recall],
            "approval": {"approved": True, "note": "갱신된 초안으로 보완 제출하자", "decided_by": "user(시연)"},
        },
        {
            "id": "run-04",
            "number": 4,
            "situation": "마감은 남았지만 조건이 맞지 않음 (4주 평일 전일 오프라인 교육)",
            "expect": "추천하지 않음 — 사유만 기록하고 초안을 만들지 않음",
            "events": ["p-004.json"],
        },
        {
            "id": "run-05",
            "number": 5,
            "situation": "캘린더 등록 제안을 사용자가 거절",
            "expect": "아무 것도 바뀌지 않음 — 캘린더 그대로, 거절 사유 기록",
            "events": ["p-005.json"],
            "approval": {
                "approved": False,
                "note": "이번 주는 일정이 빡빡해. 캘린더 등록은 하지 말고 초안만 보관해줘",
                "decided_by": "user(시연)",
            },
        },
        {
            "id": "run-06a",
            "number": 6,
            "situation": "개인화 전 — 관심 분야가 'AI 에이전트·공공데이터·클라우드', 주 12시간",
            "expect": "같은 공고라도 관심·시간이 맞지 않아 추천하지 않음",
            "events": ["p-006.json"],
        },
        {
            "id": "run-06b",
            "number": 6,
            "situation": "개인화 후 — 관심 분야를 '게임 서버·백엔드 성능'으로, 주 20시간으로 변경",
            "expect": "같은 공고·같은 입력인데 초안과 캘린더 제안을 만들어 냄",
            "events": ["p-006.json"],
            "profile_override": {
                "interests": ["게임 서버", "백엔드 성능"],
                "availability_hours_per_week": 20,
            },
            "approval": {"approved": True, "note": "이건 관심 있어. 등록해줘", "decided_by": "user(시연)"},
        },
        {
            "id": "run-07",
            "number": 7,
            "situation": "일상 필터 — 마감 경과·경력 미달·광고 뉴스레터가 한꺼번에 도착",
            "expect": "세 건 모두 SILENT — LLM 호출 없이 규칙으로 종료",
            "events": ["p-007.json", "p-010.json", "p-012.json"],
        },
    ]
