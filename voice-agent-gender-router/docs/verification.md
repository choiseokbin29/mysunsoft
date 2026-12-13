# SDK 사실 확인 기록 (2026-12-13)

이 프로젝트가 **추측한 메서드 없이** 실제 SDK 표면에 맞춰졌다는 근거입니다.
확인 방법: 공식 문서 + PyPI 배포본(`koreaaitel==1.1.0`, 하위 `clawops==1.1.0`)의 실제 소스·시그니처.

## 1. 설치·임포트

```python
pip install "koreaaitel[agent,openai]"
from koreaaitel.agent import KATAgent, BuiltinTool, Session
from koreaaitel.agent.pipeline import OpenAIRealtime, Session
```

- `koreaaitel` 은 메타 패키지이고 실제 코드는 `clawops` 1.1.0 에 들어 있습니다
  (`import clawops`, `ClawOps` 같은 옛 이름도 계속 동작).
- `koreaaitel.agent.__all__` 에 `Session` 이 포함돼 있습니다 — 커스텀 세션이 **공개 인터페이스**입니다.

## 2. 인바운드 오디오 경로

`koreaaitel/agent/_agent.py` (통화 1건 처리부):

```python
async def on_audio(ulaw: bytes, ts: int) -> None:
    ...
    ulaw = apply_ulaw_gain(ulaw, self._rx_gain)
    ...
    await session.feed_audio(ulaw, ts)
```

`koreaaitel/agent/_media_ws.py`:

```python
"""Media WebSocket: per-call 오디오 스트림.
connected -> start -> media (G.711 ulaw 8kHz base64) -> mark -> stop
"""
```

→ **오디오는 `Session.feed_audio` 로만 들어오고, 포맷은 PCM16 이 아니라 G.711 μ-law 8kHz** 입니다.
`CallSession` 에는 오디오 콜백이 없고 `@agent.on("transcript")` 는 텍스트만 줍니다.
그래서 `gender_session.GenderAwareSession` 이 `Session` 을 구현해 오디오를 가로챕니다.

## 3. 세션 프로토콜 (실측)

```python
Session.__protocol_attrs__ == ['get_telemetry', 'start', 'prewarm', 'attach', 'feed_dtmf', 'stop', 'feed_audio']
```

`isinstance(GenderAwareSession(...), Session)` 이 `True` 인 것을 테스트로 확인했습니다
(`tests/test_gender_session.py`, `tests/test_server_wiring.py`).

## 4. 통화 중 지침 변경 API 는 없다

`koreaaitel/agent/pipeline/realtime/_openai.py`:
`prewarm()` 에서 `session.update(... "instructions": self._config.system_prompt ...)` 를 **한 번** 보내고,
이후 지침을 바꾸는 메서드가 없습니다(`update_instructions` 같은 이름은 존재하지 않음).

→ '중립 인사 후 말투만 변경' 은 불가능하므로, **판정이 끝난 뒤 세션을 시작**하는 설계를 택했습니다.

## 5. 호 전환 API

문서(진행 중 통화 전환)와 SDK 시그니처가 일치합니다.

```python
async def transfer(self, to: str, *, destination_type="pstn", mode="blind",
                   after_transfer="terminate", hold_media="ringback",
                   whisper=None, context=None, caller_id=None, caller_id_mode=None,
                   timeout=30, failure_message=None, failure_voice=None) -> dict
```

- `mode="warm"` + `whisper` : 담당자가 받은 뒤 **담당자에게만** 안내를 들려주고 연결
- `failure_message` : 전환이 실패했을 때 **손님에게** 들려줄 문장
- REST 경로: `POST /v1/accounts/{accountId}/calls/{callId}/actions/transfer` (202 Accepted, 결과는 Status Callback `transfer` 이벤트)
- `afterTransfer=return` 은 이어받을 에이전트가 전환 결과를 받을 수 있을 때만 성립(대시보드 에이전트/연결 끊김은 terminate 로 내려앉음)

## 6. 모델·과금

`OpenAIRealtime.__init__` 은 `OPENAI_API_KEY` 가 없으면 `ValueError` 를 던집니다.
즉 **SDK 자체 호스팅은 사용자 OpenAI 키로 직접 호출**하며, 대시보드 매니지드 에이전트처럼
한국AI통신 크레딧으로 처리되지 않습니다.

## 7. 인바운드 연결 방식

- Control WS: `wss://api.koreaaitel.com/v1/accounts/{accountId}/agent/listen?number={070번호}`
- `agent.serve()` 가 연결·재연결·drain 을 담당. `KATAgent(from_="070...")` + `serve()` 만으로
  그 번호의 수신 통화를 처리한다고 문서에 적혀 있습니다.
- 상태 콜백/이벤트: `call.incoming`, `call.ended`, `call.outbound_ready`, `agent.ready` 등.

## 8. 내장 도구

`BuiltinTool` = `HANG_UP`, `COLLECT_DTMF`, `SEND_DTMF`, `TRANSFER_CALL`.
`TRANSFER_CALL` 스키마는 모델이 `to`(전화번호)를 직접 고르게 되어 있어 **이 프로젝트에서는 끕니다**
(성별 라우팅·whisper 를 코드로 통제하기 위해).
