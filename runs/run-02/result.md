# run-02 — 같은 공고가 다른 채널(게시판·사내 슬랙)에 다시 올라옴

- 기대 동작: SILENT — 같은 건으로 판정하고 아무 것도 하지 않음
- 모델: default
- 시작: 2026-12-12T14:44:07.097116+09:00

| 공고 | 게이트 | 에이전트 판단 | 최종 | 근거 |
| --- | --- | --- | --- | --- |
| p-002 [재공지] 2027 AI 에이전트 챌린지 참가자 모집 | SILENT (duplicate_other_channel) | - | silent | p-001(news@korea-ai-foundation.example)와 같은 공고 — 채널만 다름 |
| p-011 AI 에이전트 챌린지 같이 나가실 분? (12/17 마감) | SILENT (duplicate_other_channel) | - | silent | p-001(news@korea-ai-foundation.example)와 같은 공고 — 채널만 다름 |

자세한 단계는 `trace.jsonl`, 제안 원문은 `artifacts/` 를 보세요.
