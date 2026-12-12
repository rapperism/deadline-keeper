# LangSmith 추적 연동

## 계정과 프로젝트

| 항목 | 값 |
| --- | --- |
| 서비스 | LangSmith (smith.langchain.com) |
| 로그인 | Google 계정 (소유자 개인 계정, 구글 로그인) |
| 데이터 리전 | US (계정 생성 시 선택, 이후 변경 불가) |
| 플랜 | Free (개발자 1명, 월 5,000 traces) |
| 추적 프로젝트 | `deadline-keeper` |

이 저장소에는 계정 식별자·조직 ID·키 값을 넣지 않았습니다.

## API 키

- 종류: **Tracing** (조직 소유 write-only, `lsv2_tr_` 접두) — trace 쓰기만 가능하고 조회 권한은 없습니다.
- 만료: 3개월
- 보관: 소유자 비밀 보관함(named secret `LANGSMITH_API_KEY`). **저장소·문서·로그에 값이 없습니다.**

> Tracing 키는 LangSmith API로 trace를 읽을 수 없습니다
> (`Permission projects:read is not allowed for tracing keys`).
> 조회는 웹 화면에서 합니다. 자동 검증이 필요하면 Personal Access Key를 따로 발급해야 합니다.

## 실행 방법

```bash
export LANGSMITH_TRACING=true
export LANGSMITH_PROJECT=deadline-keeper
export LANGSMITH_API_KEY=...        # 본인 키
export GOOGLE_API_KEY=...           # Gemini 키
export PYTHONPATH=src
python -m deadline_keeper.cli run --id run-01
```

`trace.enable_langsmith()` 가 `LANGSMITH_API_KEY` 존재 여부만 보고 추적을 켭니다.
키가 없으면 추적 없이 `runs/<id>/trace.jsonl` 만 남습니다(심사 재현용).

## 확보한 trace

- **run-01** (2026-12-12 14:48 KST): `LangGraph` → `gate` → `route_after_gate` → `agent` → `deadline-keeper`(Deep Agents) → `model(gemini-3.5-flash-lite)` → `tools` → `read_posting`·`read_profile`·`read_ledger`·`read_calendar` → `model` → `propose_action` → `model`
  - 하위 run 50개 · 9.31초 · 16.7K 토큰 · $0.006069
- 승인 interrupt 이후 재개도 별도 trace 로 남습니다(`resume: {"approved": true, ...}`).
- 화면 증빙: `docs/evidence/langsmith-trace-run01.png`
