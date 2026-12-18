# 마감지기 (deadline-keeper)

> 공모·공고가 메일·게시판·메신저로 흩어져 들어오는 사람을 위한 개인 에이전트.
> **중복·마감·자격을 먼저 걸러 내고, 남은 건만 Deep Agents가 원문을 직접 읽어 근거 붙은 지원서 초안과 캘린더 제안을 만들며, 외부에 영향을 주는 실행은 승인 뒤에만 한다.**

- 팀: **방울컴퍼니**
- 대회: 2026 LangChain Personal Agent Hackathon (LangChain KR · AIFactory)
- 상태: 1차 구현 (실행 기록 8건 생성 완료, 2026-12-12)

---

## 1. 어떤 수고를 없애나

**사용 전**: 새 공고가 올 때마다 원문을 다시 열어 ①이미 응모한 건인지 ②마감이 지났는지 ③내 경력·시간으로 지원 가능한지 확인하고, 통과한 건만 지원서를 처음부터 새로 쓴다. 하루에 여러 건이 겹치면 확인만 하다 하루가 간다.

**사용 후**: 공고 파일이 `data/inbox/` 에 도착하면
- 이미 본 건·마감 지난 건·자격 미달 건은 **아무 말 없이 지나간다**(로그만 남긴다).
- 개입할 가치가 있는 건만 **원문 인용이 붙은 초안 + 마감/발표일 캘린더 제안**으로 올라온다.
- 캘린더 등록 같은 외부 행동은 **승인 카드**를 거친다. 거절하면 아무 것도 바뀌지 않는다.

## 2. 5분 안에 돌려 보기

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env          # GOOGLE_API_KEY 한 줄만 채우면 됩니다
export GOOGLE_API_KEY=...     # (또는 .env 를 읽는 환경에서 실행)

export PYTHONPATH=src
python -m deadline_keeper.cli list                 # inbox 공고 12건
python -m deadline_keeper.cli gate p-001           # 규칙 게이트만 확인
python -m deadline_keeper.cli run --id run-01      # 실행 기록 1건 생성
```

- **키 없이 재현**: `--offline` 을 붙이면 같은 파이프라인이 규칙 스텁으로 돌아갑니다(테스트·CI용).
  `python -m deadline_keeper.cli run --id run-01 --offline`
- **테스트**: `python -m pytest -q` (**30개** — 웹 승인 UI 9개 포함)
- 모델 기본값: `google_genai:gemini-3.5-flash-lite` (`DEADLINE_KEEPER_MODEL` 로 변경)

## 3. 구조

```
data/
  inbox/            공고 12건 (전부 가상 데이터)
  ledger.json       이미 응모·종결한 공고 원장
  profile.yaml      관심 분야 · 자격 · 주당 투입 시간 (개인화 스위치)
  calendar.json     기존 일정
src/deadline_keeper/
  ingest.py         inbox 공고·프로필·원장·캘린더 읽기
  gate.py           중복·마감·자격 1차 규칙 게이트 (LLM 호출 없음)
  agent.py          create_deep_agent + 시스템 프롬프트 / --offline 스텁
  tools.py          읽기 도구 5개 + propose_action(근거 검증)
  graph.py          LangGraph: gate → agent → approval(interrupt) → execute
  execute.py        승인된 캘린더 반영(제출본은 dry-run 기록기)
  trace.py          JSONL 트레이스 (+ LangSmith 연동)
  pipeline.py       시나리오 1건 실행·산출물 저장
  scenarios.py      실행 기록 6가지 상황 정의
  cli.py            list / gate / run / index
runs/               실행 기록 (아래 5절)
tests/              단위 테스트 19개
```

## 4. Deep Agents가 맡은 단계

| 단계 | 누가 | 무슨 일 |
| --- | --- | --- |
| 1. 도착 | 파이프라인 | `inbox/*.json` → 이벤트 |
| 2. 1차 게이트 | **규칙** (`gate.py`) | 지문·주최+마감+제목 유사도로 중복, 마감 경과, 원장 대조, 경력·재직·취업자격 하드 조건 |
| 3. 판단·작성 | **Deep Agents** | `read_posting`·`read_profile`·`read_ledger`·`read_calendar`·`read_previous_draft` 로 **원문과 직전 상태를 직접 확인**한 뒤 `propose_action` 으로 제안 |
| 4. 승인 | 사용자 | LangGraph `interrupt()` — 승인/거절 |
| 5. 실행 | 파이프라인 | 승인일 때만 캘린더 반영 |
| 6. 기록 | 파이프라인 | `trace.jsonl` (+ LangSmith) |

에이전트가 쓰는 도구는 **읽기 전용 5개 + 제안 1개**뿐입니다. 파일 삭제·발송·결제 같은 도구는 없습니다.

**근거 검증**: `propose_action` 은 `evidence_quotes` 의 문장이 공고 원문에 **글자 그대로** 있는지 확인하고, 없으면 기록을 거절합니다(`tests/test_tools.py::test_invented_quote_is_rejected`). 그래서 초안의 모든 주장은 원문으로 되짚을 수 있습니다.

## 5. 핵심 실행 기록 (요건: 5건 이상)

`runs/INDEX.md` · 각 실행의 `trace.jsonl`·`artifacts/`·`result.md` 참고.

| # | 상황 | 결과 |
| --- | --- | --- |
| run-01 | 마감 5일 전 신규 공고(자격 충족) | ACT — 원문 인용 초안 + 마감/발표 캘린더 2건, 승인 후 반영 |
| run-02 | 같은 공고가 게시판·슬랙에 재게시 | **SILENT ×2** — 지문/주최+마감+제목 유사도로 같은 건 판정, LLM 호출 0회 |
| run-03 | 이미 응모한 공고의 정정 공고(마감 연장) | CORRECTION — 이전 초안을 읽고 `changes` 에 before/after 3건 |
| run-04 | 마감은 남았지만 4주 평일 전일 오프라인 교육 | **SKIP** — 사유·근거만 기록, 초안 없음 |
| run-05 | 사용자가 캘린더 등록을 거절 | **REJECTED** — 캘린더 before == after, 거절 사유 기록 |
| run-06a/06b | 관심 분야·투입 시간만 변경 | 같은 공고가 SKIP → ACT 로 바뀜 |
| run-07 | 마감 경과·경력 미달·광고 뉴스레터 동시 도착 | **SILENT/INELIGIBLE** 세 건 모두 규칙으로 종료 |

## 6. 개인화 (15점 항목)

`data/profile.yaml` 의 세 값이 판단을 바꿉니다.
- `interests` — 공고 분야와 겹치지 않으면 추천하지 않음
- `availability_hours_per_week` — 요구 투입 시간이 넘으면 추천하지 않음
- `eligibility` (경력·재직 형태·지역·취업 자격·이동 가능) — 하드 조건

run-06a/06b 는 **같은 공고(p-006)·같은 원장**으로 프로필 두 값만 바꿔 SKIP→ACT 가 되는 장면입니다.

## 7. 통제와 추적

- **개입하지 않는 기본값**: 규칙으로 닫히는 건은 에이전트를 부르지도 않습니다(run-02, run-07 = LLM 0회).
- **에이전트가 SKIP 하면 승인 카드도 뜨지 않습니다**(run-04).
- **승인 없이는 외부 변화 없음**: run-05 에서 캘린더 `before == after`.
- **추적**: `trace.jsonl` 한 줄에 `ts·run_id·stage·event_id` + 단계별 필드. 입력 → 게이트 근거 → 도구 호출 → 제안 → 승인 → 실행/보류가 한 파일에 이어집니다.
- **LangSmith**: `LANGSMITH_API_KEY` 를 넣으면 같은 실행이 LangSmith 프로젝트로 전송됩니다(`trace.enable_langsmith`). 키 없이도 `trace.jsonl` 로 전부 검증 가능합니다.
  - 프로젝트 `deadline-keeper` (US 리전) · run-01 trace 확보 (2026-12-12 14:48 KST, 9.31초 · 16.7K 토큰 · $0.006069)
  - 증빙 스크린샷: `docs/evidence/langsmith-trace-run01.png` · 설정·키 관리: `docs/langsmith.md`

## 8. 알려진 한계

1. **입력은 파일 재생**입니다. 메일·슬랙 실시간 연동은 `inbox/` 에 파일을 떨어뜨리는 어댑터로 대체했습니다(대회 규칙상 로컬 이벤트 재생 인정).
2. **캘린더 반영은 dry-run** 입니다. 실제 Google Calendar 쓰기는 승인 뒤 실행 노드에 어댑터를 꽂는 자리만 있고, 제출본은 `artifacts/*.calendar.json` 에 전후 상태를 남깁니다.
3. **중복 판정은 휴리스틱**입니다(지문 + 주최/마감 + 제목 유사도 0.5). 주최가 다르게 적힌 같은 공고는 놓칠 수 있습니다.
4. **자격 판정은 명시된 필드 기준**입니다. 본문에만 있는 암묵 조건은 에이전트의 판단에 맡깁니다.
5. **한국어 공고 기준**입니다. 정규화(제목 토큰 제거)가 한국어 표기에 맞춰져 있습니다.
6. `--offline` 스텁은 테스트용이며, `runs/` 의 기록은 실제 모델(`gemini-3.5-flash-lite`)로 만든 것입니다.

## 9. 데이터

`data/` 의 인물·기관·공고·원장·캘린더는 **전부 가상**입니다(가상 인물 '김하늘', 가상 기관 '한국AI진흥원(가상)' 등). 실제 개인정보·실제 API 키는 저장소에 없습니다.

## 10. 웹 승인 UI (2026-12-13 추가)

승인 카드를 터미널이 아니라 **브라우저**에서 읽고 결정합니다. 판단은 그래프가 하고, 웹은 보여주고 결정만 받습니다.

```bash
pip install -r requirements-web.txt
PYTHONPATH=src uvicorn deadline_keeper.webapp:app --reload --port 8000
# http://127.0.0.1:8000
```

- `/` — inbox 공고 목록 → `규칙 게이트 통과시키기`
- `/s/{id}` — **승인 카드**: 초안 전문(문항별 답변 + 원문 근거 인용) · 달력 제안 목록 · 승인/거절
- 승인·거절 뒤 같은 화면이 **결과**로 바뀝니다: 달력 변경 여부·추가된 일정·초안 저장 여부·아웃컴(`acted`/`rejected`)
- 기본은 `--offline` 스텁(모델 키 불필요). 실제 모델로 돌리려면 `POST /run/p-001?offline=false` + `GOOGLE_API_KEY`.
- 확인용: `GET /api/health` → `{ok, postings, sessions}`

**설계 메모(왜 세션을 들고 있나)**: `run_event()` 는 호출마다 그래프를 새로 만들어 `MemorySaver` 째로 버립니다. 승인 `interrupt` 에서 멈춘 상태를 이어가려면 **같은 그래프 객체**로 `Command(resume=...)` 를 보내야 하므로 `webapp.ApprovalSession` 이 그래프·config 를 붙잡아 둡니다. 세션은 메모리에만 있고 프로세스가 끝나면 사라집니다(데모 범위).

**규칙은 화면이 아니라 그래프에 있다**: 승인하지 않으면 달력이 바뀌지 않는다는 보장은 `execute` 노드에 있고, `tests/test_webapp.py` 가 승인·거절 두 경로에서 `calendar_changed` 를 각각 `True`/`False` 로 확인합니다.

## 11. 데모 영상 (2026-12-17 추가)

- `docs/데모영상-마감지기.mp4` — **2분 11초 · 1920×1080 · h264+aac · 한국어 나레이션**. 제목 → `profile.yaml` → 규칙 게이트 → 승인 카드(원문 인용) → 승인 결과 → 중복 `SILENT` → 정정 before/after → 거절 → `trace.jsonl` 순서.
- `docs/데모나레이션.txt` · `docs/데모영상-대본.md` — 나레이션 원문과 9장면 대본(화면·나레이션 매핑).
- `docs/demo-frames/` — 웹 승인 UI를 `--offline` 스텁으로 띄워 실제로 캡처한 장면 15장.
- 등장 데이터는 전부 가상이며, 실명·얼굴·실제 API 키는 포함하지 않습니다.
