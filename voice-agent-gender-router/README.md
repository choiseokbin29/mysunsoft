# 매장 전화 AI — 첫 발화 성별·톤 판별 + 담당자 warm transfer

한국AI통신(팀러너스, `koreaaitel.com`) **Voice Agent SDK(자체 호스팅)** 로 만든 매장 전화응대 서버입니다.

전화가 오면 **손님의 첫 마디("여보세요")를 먼저 듣고** 목소리의 기본주파수(F0)와 톤을 분석해서
`남성/여성`, `차분한/다급한` 을 판정한 뒤, 그 결과에 맞는 **인사·말투·AI 음성**으로 응대합니다.
손님이 "사장 바꿔줘"라고 하거나 같은 문의가 2~3회 해결되지 않으면, **담당자에게 먼저 브리핑을
들려주고(warm transfer whisper)** 연결합니다. 브리핑에는 판정 결과가 들어갑니다.

```
담당자 귀에만:  "남성 고객님(차분한 톤), 예약 문의로 연결합니다."
손님 귀에는:    (연결음)
```

---

## 1. 무엇이 실제로 동작하나 (공식 문서로 확인한 구조)

이 프로젝트는 **추측한 SDK 메서드를 쓰지 않습니다.** 2026-12-13 기준 공식 문서와 PyPI 배포본
(`koreaaitel` 1.1.0 / 하위 `clawops` 1.1.0)의 실제 코드로 확인한 사실만 사용했습니다.

| 확인한 사실 | 근거 |
| --- | --- |
| Python SDK 는 `pip install "koreaaitel[agent,openai]"`, 코드에서는 `from koreaaitel.agent import KATAgent, OpenAIRealtime` | [Python SDK 문서](https://docs.koreaaitel.com/sdk/python) |
| 인바운드는 **Control WS(역방향)** 로 받고, 통화마다 **Media WS** 가 열린다. 오디오는 **G.711 μ-law 8kHz mono** | [KAT Agent 문서](https://koreaaitel.com/docs/sdk/python/agent) · [아키텍처](https://platform.koreaaitel.com/docs/voice-agent.md) |
| 수신 오디오는 `Session.feed_audio(ulaw: bytes, timestamp: int)` 로만 들어온다. **`CallSession` 에는 오디오 콜백이 없고, `@agent.on("transcript")` 는 텍스트만 준다** | SDK 소스 `koreaaitel/agent/_agent.py` (`on_audio` → `session.feed_audio`), `Session` 프로토콜 |
| 그래서 성별을 직접 판별하려면 **`Session` 프로토콜을 구현해 오디오를 가로채야** 한다 (`Session` 은 `koreaaitel.agent.pipeline.Session` 으로 공개 export) | `koreaaitel.agent.__all__` 에 `Session` 포함 |
| SDK 는 **통화 중 지침(프롬프트)·음성 변경 API 를 제공하지 않는다**(`OpenAIRealtime` 은 `prewarm()` 에서 `session.update` 로 한 번 보내고 끝) | `koreaaitel/agent/pipeline/realtime/_openai.py` |
| 그래서 **인사는 판정이 끝난 뒤** 시작한다(중립 멘트로 먼저 인사하고 말투만 바꾸는 방식은 불가) | 이 프로젝트의 설계 결정 |
| 호 전환은 `call.transfer(to, mode="warm", whisper=..., hold_media=..., after_transfer=..., timeout=..., failure_message=...)` 또는 `POST /v1/accounts/{accountId}/calls/{callId}/actions/transfer` | [진행 중 통화 전환](https://docs.koreaaitel.com/api-reference/claw-ops-api/calls/transfer-call) |
| `whisper` 는 **받는 사람(담당자)에게만** 들리고, `failureMessage` 는 **손님에게** 들린다 | 같은 문서 |
| 매니지드(대시보드) 에이전트와 달리 **SDK 자체 호스팅은 내 OpenAI 키로 모델을 직접 호출**한다 (`OPENAI_API_KEY` 필요) | `OpenAIRealtime` 생성자: 키 없으면 `ValueError` |
| 매니지드 에이전트(대시보드)는 **말의 뜻(텍스트)만** 다루므로 오디오 톤·성별 분기를 할 수 없다 | 위 구조상 오디오 접근점이 SDK 세션에만 있음 |

> **정직하게 남기는 미확인 사항**: 070 번호에 매니지드 에이전트가 이미 물려 있는 상태에서
> 같은 번호로 SDK 가 붙으면 어느 쪽이 받는지는 문서에 명시돼 있지 않습니다. 이 프로젝트는
> 번호 라우팅을 바꾸지 않으며, 실제 적용 전에 `scripts/probe_number.py` 로 현재 상태를 확인하고
> 짧게 시험 발신해 보는 것을 전제로 합니다(6장).

---

## 2. 폴더 구조

```
voice-agent-gender-router/
├─ server.py              # 엔트리: KATAgent 조립 + 이벤트 핸들러 + --check
├─ config.py              # .env 로딩·검증 (비밀값 마스킹)
├─ prompts.py             # 성별×톤 인사말, 시스템 프롬프트, whisper 문구
├─ gender_analyzer.py     # F0(자기상관) + 톤(에너지 엔벨로프) 판별
├─ gender_session.py      # Session 프로토콜 구현: 첫 발화 대기 → 맞춤 세션 시작
├─ escalation.py          # 담당자 연결 판단 + warm transfer 실행
├─ ulaw.py                # G.711 μ-law ↔ PCM16
├─ scripts/probe_number.py# 번호·착신 라우팅 조회(읽기 전용)
├─ tests/                 # 62개 단위 테스트 (네트워크·키 불필요)
├─ docs/verification.md   # 이 구현이 근거한 SDK 사실 확인 기록
├─ requirements.txt
└─ .env.example
```

---

## 3. 설치

Python 3.9+ (권장 3.11+).

```bash
cd voice-agent-gender-router
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## 4. `.env` 설정

```bash
cp .env.example .env
# 편집기로 .env 를 열어 아래 3개는 반드시 채웁니다.
#   CLAWOPS_API_KEY      : platform.koreaaitel.com → API 키 화면에서 발급
#   CLAWOPS_ACCOUNT_ID   : 계정의 Account ID (예시 값 ACxxxxxxxxxxxxxxxx 를 실제 값으로 교체)
#   OPENAI_API_KEY       : SDK 가 직접 호출하는 음성 모델 키
```

`.env.example` 의 값은 모두 **예시·플레이스홀더**입니다. 실제 키와 계정 ID, 담당자 번호는
이 저장소에 올리지 말고 `.env` 에만 채우세요( `.env` 는 `.gitignore` 에 들어 있습니다).
`AGENT_PHONE_NUMBER=07052370744` 는 공개 시연용 070 번호입니다.
담당자 번호(`OWNER_PHONE_*`)를 비워 두면 "사장 바꿔줘" 요청이 와도 전환하지 못하므로 꼭 채우세요.

설정만 검사(연결하지 않음):

```bash
python server.py --check
```

```
── 한국AI통신 ─────────────────────────────
  Account ID     : ACxxxxxxxxxxxxxxxx
  API Key        : (가림 처리됨)
  수신 번호(070) : 07052370744
...
✅ 설정 형식 검사 통과 (실제 연결은 하지 않았습니다)
```

## 5. 실행

```bash
python server.py
```

```
16:32:10 INFO    gender_router | 수신 대기 — 번호 07052370744 (Ctrl+C 로 종료)
16:33:02 INFO    gender_router.session | 성별·톤 판별 — 남성 고객님(차분한 톤) (근거: F0 118Hz ≤ 165Hz, 신뢰도 0.86)
16:33:02 INFO    gender_router | [CA...] 남성 고객님(차분한 톤) → 멘트 '여보세요? 네~ 우리 매장이에요. 어디세요?…'
16:33:21 INFO    gender_router | [CA...] user: 사장님 바꿔주세요
16:33:22 INFO    gender_router.escalation | [CA...] warm transfer → 01033334444 / whisper='남성 고객님(차분한 톤), 담당자 연결 요청으로 연결합니다.'
```

- `serve()` 는 SIGINT/SIGTERM 까지 대기하며, 진행 중인 통화를 마치고 종료합니다.
- `RECORDING=true` 로 두면 통화가 `./recordings` 에 wav 로 남습니다(현장 튜닝·검증용).

### 테스트 (API 키 없이 실행 가능)

```bash
python -m unittest discover -s tests -t . -v
```

62개 테스트가 **합성 사인파(120Hz 남성음 / 220Hz 여성음)** 를 μ-law 8kHz 로 만들어
`전화에서 오는 바이트 → 판정 → 세션 시작 → 전환` 경로를 검증합니다.
---

## 6. `070-5237-0744` 번호로 실제 전화 받기

### ① 현재 번호 상태 확인 (읽기 전용)

```bash
python scripts/probe_number.py
```

```
• 07052370744 ← 이 서버가 받을 번호
    routingType : agent
    agentId     : (대시보드 확인)  (매니지드 에이전트가 착신)
```

### ② 매니지드 에이전트와의 관계 정리

현재 이 번호에는 대시보드에서 만든 **매니지드 에이전트**가 연결돼 있습니다.
SDK 자체 호스팅 에이전트는 `KATAgent(from_="07052370744")` 로 Control WS 에 붙으면
그 번호의 수신 통화를 처리하도록 설계돼 있지만([빠른 시작](https://koreaaitel.com/docs/sdk/python/agent/quickstart):
"이것만으로 `07012341234` 번호로 걸려오는 전화를 AI가 처리합니다") **두 방식이 같은 번호에
겹칠 때의 우선순위는 문서에 없습니다.** 그래서 다음 순서를 권합니다.

1. `python server.py` 를 켠다 (Control WS 연결).
2. 다른 휴대폰으로 `070-5237-0744` 에 전화한다.
3. **이 서버 로그에 `통화 시작` 이 찍히면** SDK 가 받은 것입니다 → 그대로 사용.
4. 로그가 비어 있고 기존 AI(대시보드)가 받으면 → 대시보드에서 그 번호의 매니지드 에이전트
   연결을 해제하거나, 고객센터(**1866-3039**)에 "동일 번호를 SDK 자체 호스팅으로 전환" 문의.

> 번호를 반납·재발급하지 않았으므로 `070-5237-0744` 는 그대로 씁니다. 위 3번이 확인되면
> 별도 설정 없이 이 서버가 1차 응대를 맡습니다.

### ③ `010` 으로 걸려도 받게 하기 (선택)

전용 `010` 발급은 상담 후 월 50,000원(통신료 별도)이고, **가장 싸고 빠른 방법은 통신사 착신전환**입니다.
사장님 휴대폰(또는 매장 010)에서 **착신전환을 `070-5237-0744` 로** 켜면
고객은 010으로 걸고 실제 응대는 이 서버가 합니다.
(착신전환으로 들어온 통화는 `call.forwarded_from` 에 원래 걸려온 번호가 담겨 옵니다 — 로그에 표시됩니다.)

---

## 7. 동작 흐름과 지연

```
전화 연결
  │  attach() 는 즉시 반환 (SDK 가 이어서 Media WS 를 연다)
  ├─ 0.2s: 짧은 연결음 (PICKUP_TONE)
  │
  ├─ 손님 "여보세요?"  ─────────────┐  μ-law 20ms 프레임을 버퍼링
  │                                  │  400ms 부터 F0 분석 시작(200ms 간격 재분석)
  ├─ 판정 완료 (보통 0.9~1.2s) ◀─────┘  톤까지 보려고 최소 0.9s 는 들어본다
  │     · 성별: F0 중앙값 ≤165Hz 남성 / ≥175Hz 여성 / 그 사이·근거부족 = 미상
  │     · 톤  : 음절 기점 빈도·음량 다이내믹·피치 흔들림 → 차분/다급
  │
  ├─ 내부 세션 시작 (OpenAI Realtime WS, 0.3~0.8s)
  │     · 지침 = 첫마디( A 밝은 직원 / B 자연스러운 반문 / C 전문 비서 ) + 매장 안내 + 담당자 연결 규칙
  │              + 통화 맨 마지막 인사 한 줄에서만 하는 AI 고지
  │     · 음성 = VOICE_MALE / VOICE_FEMALE / VOICE_DEFAULT
  │
  ├─ 들고 있던 손님 첫 마디를 그대로 모델에 전달 → 맞춤 인사
  │
  ├─ 대화 (예약·위치·가격 안내)
  │
  └─ 전환 조건 충족 → "네, 담당자분께 바로 연결해 드리겠습니다" → warm transfer
```

첫 AI 음성까지 대략 **2~3초**입니다(손님이 말하기 시작하는 시점 기준).
`ANALYZE_MAX_WAIT_MS` 를 줄이면 빨라지지만 판정 근거가 줄고, 늘리면 정확도가 올라갑니다.

### 전환 조건 (`escalation.py`)

| 조건 | 동작 |
| --- | --- |
| "사장/대표/원장/직원/담당자" + "바꿔/연결/통화/받아" (또는 "사람 바꿔") | 즉시 전환 준비 |
| 해결되지 않은 발화 누적 `ESCALATE_MAX_TURNS`(기본 3)회 — 불만 표현, 또는 AI 가 "확인해서 안내" 로 답한 뒤 같은 용건 재질문 | 전환 |
| AI 가 안내 문장("연결"/"기다려")을 말함 | 그 시점에 전환 (최대 `ESCALATE_ACK_WAIT_S` 대기) |

전환은 **한 통화에 한 번만** 일어나고, 대상 번호는 판정된 성별로 고릅니다
(`OWNER_PHONE_MALE_SUPPORT` / `OWNER_PHONE_FEMALE_SUPPORT` → 없으면 `OWNER_PHONE_DEFAULT`).
모델이 임의 번호로 걸지 못하도록 SDK 내장 `transfer_call` 도구는 **끄고**
(`builtin_tools=[HANG_UP, COLLECT_DTMF, SEND_DTMF]`) `call.transfer(...)` 를 코드에서만 호출합니다.

---

## 8. 주요 설정

| 변수 | 기본값 | 설명 |
| --- | --- | --- |
| `CLAWOPS_API_KEY` / `CLAWOPS_ACCOUNT_ID` | – | 한국AI통신 인증 (SDK 는 `KAT_*` 도 읽음) |
| `AGENT_PHONE_NUMBER` | `07052370744` | 수신 070 번호 |
| `OPENAI_API_KEY` | – | SDK 가 직접 호출하는 음성 모델 키 |
| `OPENAI_REALTIME_MODEL` | `gpt-realtime-2` | Realtime 모델 |
| `VOICE_MALE` / `VOICE_FEMALE` / `VOICE_DEFAULT` | `ash` / `coral` / `marin` | 성별별 AI 음성. **취향 설정**이며 성별 판정의 정답이 아님 |
| `STORE_NAME` / `STORE_HOURS` / `STORE_ADDRESS` / `STORE_PARKING` / `STORE_SERVICES` | – | AI 가 안내할 매장 정보. 여기 없는 내용은 지어내지 않도록 지침에 명시 |
| `OWNER_PHONE_MALE_SUPPORT` / `OWNER_PHONE_FEMALE_SUPPORT` / `OWNER_PHONE_DEFAULT` | – | 전환 대상 |
| `TRANSFER_AFTER` | `terminate` | 담당자 통화가 끝난 뒤 `terminate`(종료) / `return`(AI 복귀) |
| `TRANSFER_HOLD_MEDIA` | `ringback` | 손님이 듣는 대기음 |
| `TRANSFER_TIMEOUT_S` | `25` | 담당자 응답 대기 |
| `ANALYZE_MAX_WAIT_MS` | `1800` | 첫 발화 대기 상한(초과 시 중립 멘트) |
| `ANALYZE_TONE_PATIENCE_MS` | `900` | 성별이 정해져도 톤을 이만큼 더 들어보고 판정(0.4초에 끊으면 톤이 '미상') |
| `ANALYZE_MIN_VOICED_MS` | `250` | 성별 판정 최소 유성 구간 |
| `MALE_MAX_HZ` / `FEMALE_MIN_HZ` | `165` / `175` | 성별 경계(그 사이는 '미상') |
| `PICKUP_TONE` | `true` | 대기 중 짧은 연결음 |
| `ESCALATE_MAX_TURNS` | `3` | 전환까지 누적 실패 횟수 |
| `RECORDING` | `false` | 통화 녹음 저장 |

---

## 9. 한계와 주의 (꼭 읽어 주세요)

1. **목소리만으로 성별을 가르는 일은 100%가 아닙니다.** 중성 톤, 작은 소리, 주변 소음에서
   오차가 납니다. 그래서 165~175Hz 는 단정하지 않고 '미상'으로 처리해 **중립 멘트**로 응대합니다.
   판정 결과·근거·신뢰도는 로그와 `call.metadata["voice_profile"]` 에 남습니다.
   현장 녹음을 모아 `MALE_MAX_HZ`/`FEMALE_MIN_HZ`/톤 임계값을 조정하세요.
2. **톤(차분/다급)은 휴리스틱**입니다. 학습된 분류 모델이 아니라 음절 기점 빈도·음량 다이내믹·
   피치 흔들림 규칙입니다. 고객에게 불쾌감을 줄 수 있는 표현(성별 추정을 말로 하는 것)은
   지침에서 금지했고, 판정 결과는 **담당자 whisper 에만** 씁니다.
3. **AI 가 첫 마디를 듣고 나서야 인사합니다.** 그 전에는 짧은 연결음만 들립니다.
   손님이 아무 말 없이 기다리면 `ANALYZE_MAX_WAIT_MS` 뒤 중립 멘트로 시작합니다.
4. **SDK 자체 호스팅은 내 OpenAI 키로 과금**됩니다(한국AI통신 크레딧과 별개). 통화량이 많으면
   `gpt-realtime-2-mini` 계열로 낮추고, 필요하면 `PipelineSession`(STT→LLM→TTS)으로 바꾸세요.
   전화 쪽은 현재 **Trial(7일 체험, 동시통화 2개, 수신 무제한)** 이므로, 체험 종료 후 계속 받으려면
   Individual(월 5,000원) 이상 플랜이 필요합니다.
5. **녹음·분석 고지**: 통화를 녹음하거나 음성을 분석한다면 상대에게 알리는 것이 안전합니다.
   이 프로젝트는 AI 가 먼저 꺼내지 않도록만 해 두었으니, 운영 정책에 맞게 멘트를 추가하세요.
   (`prompts.build_system_prompt` 의 [말하지 말 것] 항목 참고)
   또한 이 프로젝트는 대화 중에 스스로를 AI 라고 밝히지 않고 **통화 맨 마지막 인사 한 줄**
   ("… AI 비서가 바로 전달해 드릴게요. 감사합니다~")에서만 고지합니다. 국내 AI 기본법상 상대가
   AI 와 대화 중임을 알 수 있게 해야 하므로, 첫 응대에서 사람으로 오인될 여지와 마지막 한 줄만으로
   충분한지는 운영 전에 검토하세요. 손님이 "AI세요?"라고 직접 물으면 숨기지 않고 인정하도록
   지침에 넣어 두었습니다.
6. **성별에 따라 다른 담당자에게 연결하는 것은 인력 배치 정책**입니다. 성별에 따른 응대 차이는
   말투·호칭 수준에 그치게 두고, 서비스 내용(가격·예약 가능 여부)은 동일하게 유지하도록
   지침을 구성했습니다.

---

## 10. 트러블슈팅

| 증상 | 확인 |
| --- | --- |
| `python server.py` 가 401/403 으로 종료 | `CLAWOPS_API_KEY` 만료·오타, 또는 API 키에 `write:calls` 권한·번호 지정이 걸려 있는지 확인 |
| 전화가 오는데 로그에 `통화 시작` 이 없음 | 6장 ② — 매니지드 에이전트가 번호를 잡고 있는지 `scripts/probe_number.py` 로 확인 |
| 연결되지만 손님이 아무 말도 못 듣는다 | 로그에 `음성 세션 시작 실패` 가 있는지 확인(대개 `OPENAI_API_KEY` 문제). 실패 시 통화는 무음이 됩니다 |
| 성별이 자주 '미상' | `ANALYZE_MAX_WAIT_MS` 를 2200~2500 으로, `ANALYZE_MIN_VOICED_MS` 를 200 으로 조정 |
| "사장 바꿔줘"에 반응 없음 | `OWNER_PHONE_DEFAULT`(또는 성별 번호) 미설정 — 로그에 `전환 대상 번호가 없습니다` |
| 전환이 안 되고 통화가 끊김 | 담당자가 응답하지 않음 → `TRANSFER_TIMEOUT_S`, `TRANSFER_AFTER=return` 검토 |
| 톤이 늘 '차분'으로 나옴 | 샘플이 짧음. `TONE` 임계값(`urgent_onset_rate` 등)을 현장 녹음으로 조정 |

---

## 11. 참고 링크

- Python SDK: <https://docs.koreaaitel.com/sdk/python>
- KAT Agent(동작 원리·세션 타입): <https://koreaaitel.com/docs/sdk/python/agent>
- 이벤트 & CallSession (`call.transfer`, `call.send_audio`): <https://koreaaitel.com/docs/sdk/python/agent/events>
- 진행 중 통화 전환 API(whisper·afterTransfer·failureMessage): <https://docs.koreaaitel.com/api-reference/claw-ops-api/calls/transfer-call>
- 번호·착신 라우팅: <https://docs.koreaaitel.com/numbers>
- 배포(무중단·인스턴스): <https://koreaaitel.com/docs/sdk/python/agent/deployment>
