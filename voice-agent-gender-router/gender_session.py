"""첫 발화를 먼저 듣고, 그 결과로 인사·지침·음성을 고르는 세션 래퍼.

왜 이렇게 만드나
---------------
한국AI통신 Voice Agent SDK(`koreaaitel.agent`)는 `Session` 프로토콜
(`start` / `prewarm` / `attach` / `feed_audio` / `feed_dtmf` / `stop` / `get_telemetry`)을
공개 인터페이스로 내보낸다. 수신 오디오도 이 인터페이스의 `feed_audio(ulaw, timestamp)` 로만
전달된다 — `CallSession` 에는 오디오 콜백이 없고, `@agent.on("transcript")` 는 텍스트만 준다.
그래서 **성별을 직접 판별하려면 이 프로토콜을 구현해 오디오를 가로채는 것이 정석**이다.

문제는 SDK 가 통화 중 지침(프롬프트)·음성 변경 API 를 제공하지 않는다는 점이다
(`OpenAIRealtime` 은 `prewarm()` 에서 `session.update` 로 지침을 한 번 보내고, 이후 바꾸는
메서드가 없다). 그래서 처음부터 '중립 멘트' 로 인사한 뒤 성별에 맞춰 말투를 바꾸는 방식은
불가능하고, 대신 **손님이 첫 마디("여보세요")를 말할 때까지 기다렸다가, 판정이 끝난 시점에
성별·톤에 맞는 지침과 음성으로 세션을 시작**한다.

타임라인
--------
    전화 연결 → (연결음 0.2s) → 손님 "여보세요?" (0.5~1.5s)
                                    │  feed_audio 로 버퍼링 + F0 분석
                                    ▼
    판정 완료(보통 0.6~1.0s) → 내부 세션 시작(WS 연결 0.3~0.8s) → 맞춤 인사
                                    │
                                    ▼  듣던 오디오를 그대로 전달
                              정상 대화 + 필요 시 warm transfer

판정이 안 되면(무음·잡음) `ANALYZE_MAX_WAIT_MS`(기본 1.8s) 뒤 중립 멘트로 시작한다.
`prewarm()` 을 쓰지 않으므로 콜드 스타트 지연은 그대로 남는다 — `server.py` 에서
`prewarm_enabled=False` 로 두는 이유다(쓰지 않는 prewarm 을 켜 두면 로그만 헷갈린다).
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

from koreaaitel.agent.pipeline import Session

from gender_analyzer import AnalyzerConfig, GenderToneAnalyzer, VoiceProfile
from ulaw import tone_ulaw

log = logging.getLogger("gender_router.session")

METADATA_KEY = "voice_profile"
FRAME_BYTES_8K = 160          # 20ms @ 8kHz μ-law
ANALYZE_MIN_BUFFER_MS = 400   # 이만큼 모이면 1차 분석
ANALYZE_STEP_MS = 200         # 이후 이 간격으로 재분석


class GenderAwareSession:
    """`koreaaitel.agent.pipeline.Session` 구현체.

    내부 세션은 `inner_factory(profile)` 로 만들어진다. 예를 들어 `OpenAIRealtime` 을
    성별·톤에 맞는 `system_prompt` / `voice` 로 생성하는 함수를 넘긴다.
    """

    def __init__(
        self,
        *,
        inner_factory: Callable[[VoiceProfile], Session],
        analyzer: GenderToneAnalyzer | None = None,
        max_wait_ms: int = 1800,
        tone_patience_ms: int = 900,
        pickup_tone: bool = True,
        pickup_tone_delay_ms: int = 200,
        sample_rate: int = 8000,
        on_profile: Callable[[Any, VoiceProfile], Awaitable[None]] | None = None,
    ) -> None:
        if max_wait_ms < 300:
            raise ValueError("max_wait_ms 는 300 이상이어야 합니다")
        self._inner_factory = inner_factory
        self._analyzer = analyzer or GenderToneAnalyzer(AnalyzerConfig())
        self._max_wait_ms = int(max_wait_ms)
        self._tone_patience_ms = max(int(tone_patience_ms), 300)
        self._pickup_tone = pickup_tone
        self._pickup_tone_delay_ms = int(pickup_tone_delay_ms)
        self._sample_rate = sample_rate
        self._on_profile = on_profile

        self._call: Any | None = None
        self._inner: Session | None = None
        self._profile: VoiceProfile | None = None
        self._buffer = bytearray()
        self._pending_dtmf: list[str] = []
        self._decided = False
        self._replaying = False
        self._closed = False
        self._last_analyzed_len = 0
        self._lock = asyncio.Lock()
        self._tasks: list[asyncio.Task[Any]] = []

    # ── Session 프로토콜 ────────────────────────────────────────
    async def prewarm(self) -> None:
        """사용하지 않는다.

        내부 세션은 성별이 정해진 뒤에 만들어야 지침·음성을 고를 수 있다. 미리 연결해 두면
        그 설정을 통화 중에 바꿀 방법이 SDK 에 없다.
        """
        return None

    async def attach(self, call: Any) -> None:
        self._begin(call)

    async def start(self, call: Any) -> None:
        self._begin(call)

    async def feed_audio(self, audio: bytes, timestamp: int) -> None:
        if not audio:
            return
        inner = self._inner
        if inner is not None and not self._replaying:
            await inner.feed_audio(audio, timestamp)
            return
        self._buffer.extend(audio)
        if self._decided or self._closed:
            return
        buffered_ms = len(self._buffer) * 1000 / self._sample_rate
        if buffered_ms < ANALYZE_MIN_BUFFER_MS:
            return
        if len(self._buffer) - self._last_analyzed_len < int(
            self._sample_rate * ANALYZE_STEP_MS / 1000
        ):
            return
        await self._try_decide()

    async def feed_dtmf(self, digits: str) -> None:
        if self._inner is not None:
            await self._inner.feed_dtmf(digits)
        else:
            self._pending_dtmf.append(digits)

    async def stop(self) -> None:
        self._closed = True
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
        inner = self._inner
        self._inner = None
        if inner is not None:
            try:
                await inner.stop()
            except Exception:  # pragma: no cover - 종료 중 예외는 통화 종료를 막지 않는다
                log.exception("내부 세션 종료 실패")

    def get_telemetry(self) -> dict[str, Any]:
        telemetry: dict[str, Any] = {}
        if self._inner is not None:
            try:
                inner_telemetry = self._inner.get_telemetry()
            except Exception:  # pragma: no cover
                inner_telemetry = None
            if isinstance(inner_telemetry, dict):
                telemetry.update(inner_telemetry)
        telemetry["genderRouter"] = {
            "profile": self._profile.to_dict() if self._profile else None,
            "decided": self._decided,
            "maxWaitMs": self._max_wait_ms,
        }
        return telemetry

    # ── 편의 ────────────────────────────────────────────────────
    @property
    def profile(self) -> VoiceProfile | None:
        return self._profile

    @property
    def inner(self) -> Session | None:
        return self._inner

    def build_inner(self, profile: VoiceProfile) -> Session:
        """판별 결과로 내부 세션을 만든다(통화 없이 배선을 확인할 때도 쓴다)."""
        return self._inner_factory(profile)

    # ── 내부 흐름 ──────────────────────────────────────────────
    def _begin(self, call: Any) -> None:
        if self._call is call:
            return  # SDK 가 start/attach 를 중복 호출해도 한 번만 준비한다
        if self._call is not None:
            log.warning("이미 다른 통화에 붙은 세션에 새 통화가 attach 됨 — 이전 통화를 무시한다")
        self._call = call
        metadata = getattr(call, "metadata", None)
        if isinstance(metadata, dict) and METADATA_KEY not in metadata:
            metadata[METADATA_KEY] = None
        self._schedule(self._watchdog())
        if self._pickup_tone:
            self._schedule(self._play_pickup_tone(call))

    def _schedule(self, coro: Awaitable[None]) -> None:
        task = asyncio.ensure_future(coro)
        self._tasks.append(task)

    async def _play_pickup_tone(self, call: Any) -> None:
        """판정을 기다리는 사이의 무음이 '끊긴 것' 처럼 들리지 않게 짧은 연결음을 깐다."""
        try:
            await asyncio.sleep(self._pickup_tone_delay_ms / 1000)
            if self._decided or self._closed:
                return
            await call.send_audio(tone_ulaw(880.0, 200, sample_rate=self._sample_rate, volume=0.05))
        except asyncio.CancelledError:
            raise
        except Exception:
            log.debug("연결음 재생 실패(무시)", exc_info=True)

    async def _watchdog(self) -> None:
        try:
            await asyncio.sleep(self._max_wait_ms / 1000)
        except asyncio.CancelledError:
            raise
        if self._decided or self._closed:
            return
        profile = VoiceProfile(
            decided=True,
            reason=f"첫 발화를 {self._max_wait_ms}ms 안에 듣지 못해 중립 멘트로 응대",
        )
        log.info("첫 발화 판별 시간 초과 → 중립 응대")
        await self._decide(profile)

    async def _try_decide(self) -> None:
        if self._decided or self._closed:
            return
        data = bytes(self._buffer)
        self._last_analyzed_len = len(data)
        profile = await asyncio.to_thread(self._analyzer.analyze_ulaw, data, self._sample_rate)
        buffered_ms = len(data) * 1000 / self._sample_rate

        # 성별만 정해지고 톤이 아직 '미상'이면 조금 더 듣고 판정한다.
        # 첫 0.4초에 바로 결정하면 톤 판정에 필요한 음성(약 0.4초)이 모자라 whisper 가
        # "톤 미상" 이 되기 때문이다. tone_patience_ms 를 넘기면 톤 없이라도 진행한다.
        if profile.decided and profile.tone == "unknown" and buffered_ms < self._tone_patience_ms:
            log.debug("톤을 더 듣는 중(%.0fms)", buffered_ms)
            return
        if not profile.decided and buffered_ms < self._max_wait_ms:
            log.debug("아직 판정 보류(%.0fms 버퍼): %s", buffered_ms, profile.reason)
            return
        await self._decide(profile)

    async def _decide(self, profile: VoiceProfile) -> None:
        """판정을 확정하고 내부 세션을 시작한다.

        락은 '판정 확정' 플래그만 잠그고 바로 놓는다. 세션 시작(WS 연결)은 네트워크
        대기라서 락을 잡은 채 기다리면 수신 오디오 콜백이 막힌다.
        """
        async with self._lock:
            if self._decided or self._closed:
                return
            self._decided = True
            self._profile = profile

        call = self._call
        if call is None:
            return
        metadata = getattr(call, "metadata", None)
        if isinstance(metadata, dict):
            metadata[METADATA_KEY] = profile.to_dict()
        log.info(
            "성별·톤 판별 — %s (근거: %s, 신뢰도 %.2f)",
            profile.customer_label,
            profile.reason,
            profile.confidence,
        )
        if self._on_profile is not None:
            try:
                await self._on_profile(call, profile)
            except Exception:
                log.exception("판별 결과 콜백 실패")

        if self._closed:
            return
        try:
            inner = self._inner_factory(profile)
        except Exception:
            log.exception("판별 결과로 음성 세션을 만들지 못했습니다 — 설정(OPENAI_API_KEY 등) 확인 필요")
            return

        try:
            await inner.start(call)
        except Exception:
            log.exception("음성 세션 시작 실패 — 손님은 안내를 듣지 못합니다")
            try:
                await inner.stop()
            except Exception:
                log.debug("실패한 세션 정리 중 오류", exc_info=True)
            return

        if self._closed:
            # 세션을 여는 사이 통화가 끊겼다 — 열린 세션을 그대로 두면 누수된다.
            try:
                await inner.stop()
            except Exception:
                log.debug("종료된 통화의 세션 정리 중 오류", exc_info=True)
            return

        self._inner = inner
        await self._replay_buffer(inner)

        for digits in self._pending_dtmf:
            try:
                await inner.feed_dtmf(digits)
            except Exception:
                log.debug("대기 중이던 DTMF 전달 실패", exc_info=True)
        self._pending_dtmf.clear()

    async def _replay_buffer(self, inner: Session) -> None:
        """판정 전에 들은 손님 첫 마디를 그대로 모델에 넘긴다.

        넘기지 않으면 모델은 '여보세요?' 를 듣지 못한 채 인사만 하고, 손님은 같은 말을
        두 번 해야 한다. 리플레이 중에 도착하는 새 오디오는 버퍼에 쌓아 순서를 지킨다.
        """
        self._replaying = True
        try:
            while True:
                chunk = bytes(self._buffer)
                self._buffer.clear()
                if not chunk:
                    break
                for offset in range(0, len(chunk), FRAME_BYTES_8K):
                    part = chunk[offset : offset + FRAME_BYTES_8K]
                    timestamp = offset * 1000 // self._sample_rate
                    await inner.feed_audio(part, timestamp)
        finally:
            self._replaying = False
