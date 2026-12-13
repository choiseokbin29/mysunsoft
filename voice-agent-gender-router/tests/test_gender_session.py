"""세션 래퍼 테스트 — 네트워크·API 키 없이 '오디오 → 판정 → 세션 시작' 흐름을 검증한다."""

from __future__ import annotations

import asyncio
import pathlib
import sys
import unittest
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from koreaaitel.agent.pipeline import Session  # noqa: E402

from gender_analyzer import GenderToneAnalyzer, VoiceProfile  # noqa: E402
from gender_session import METADATA_KEY, GenderAwareSession  # noqa: E402
from ulaw import silence_ulaw, tone_ulaw  # noqa: E402


class FakeCall:
    """CallSession 대역 — SDK 의 실제 객체 대신 필요한 표면만 흉내낸다."""

    def __init__(self, call_id: str = "CA_test") -> None:
        self.call_id = call_id
        self.from_number = "01012345678"
        self.to_number = "07052370744"
        self.metadata: dict[str, Any] = {}
        self.sent_audio: list[bytes] = []
        self.transfers: list[dict[str, Any]] = []
        self.hung_up = False

    async def send_audio(self, audio: bytes) -> None:
        self.sent_audio.append(audio)

    async def transfer(self, to: str, **kwargs: Any) -> dict[str, Any]:
        self.transfers.append({"to": to, **kwargs})
        return {"status": "initiated"}

    async def hangup(self) -> None:
        self.hung_up = True


class FakeInner:
    """내부 세션 대역 — Session 프로토콜을 만족한다."""

    def __init__(self) -> None:
        self.started = False
        self.stopped = False
        self.audio: list[bytes] = []
        self.dtmf: list[str] = []
        self.timestamps: list[int] = []

    async def prewarm(self) -> None: ...
    async def attach(self, call: Any) -> None: ...
    async def start(self, call: Any) -> None:
        self.started = True

    async def feed_audio(self, audio: bytes, timestamp: int) -> None:
        self.audio.append(audio)
        self.timestamps.append(timestamp)

    async def feed_dtmf(self, digits: str) -> None:
        self.dtmf.append(digits)

    async def stop(self) -> None:
        self.stopped = True

    def get_telemetry(self) -> dict[str, Any] | None:
        return {"model": "fake-realtime"}


def feed(session: GenderAwareSession, ulaw: bytes, chunk: int = 160) -> Any:
    async def _run() -> None:
        for offset in range(0, len(ulaw), chunk):
            await session.feed_audio(ulaw[offset : offset + chunk], offset * 1000 // 8000)

    return _run()


class ProtocolTests(unittest.TestCase):
    def test_implements_session_protocol(self) -> None:
        session = GenderAwareSession(inner_factory=lambda profile: FakeInner())
        self.assertIsInstance(session, Session)


class GenderAwareSessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_attach_returns_immediately_and_waits_for_first_utterance(self) -> None:
        call = FakeCall()
        created: dict[str, Any] = {}

        def factory(profile: VoiceProfile) -> FakeInner:
            inner = FakeInner()
            created["profile"] = profile
            created["inner"] = inner
            return inner

        session = GenderAwareSession(
            inner_factory=factory, analyzer=GenderToneAnalyzer(), max_wait_ms=1500, pickup_tone=False
        )
        await session.attach(call)

        # attach 는 즉시 끝나야 한다(끝나지 않으면 SDK 가 미디어 연결을 열지 못한다)
        self.assertIsNone(session.inner)
        self.assertEqual(created, {})

        male = tone_ulaw(120.0, 1000, volume=0.3)
        await feed(session, male)

        self.assertIn("profile", created)
        self.assertEqual(created["profile"].gender, "male")
        self.assertEqual(created["profile"].tone, "calm", created["profile"].to_dict())
        self.assertTrue(created["inner"].started)
        self.assertIs(session.inner, created["inner"])
        self.assertEqual(call.metadata[METADATA_KEY]["gender"], "male")

        # 판정 전에 들은 손님 첫 마디가 그대로 모델에 전달돼야 한다
        replayed = sum(len(chunk) for chunk in created["inner"].audio)
        self.assertGreaterEqual(replayed, len(male) - 320)

        await session.stop()

    async def test_female_path_and_forwarding_after_start(self) -> None:
        call = FakeCall()
        created: dict[str, Any] = {}

        def factory(profile: VoiceProfile) -> FakeInner:
            inner = FakeInner()
            created["profile"] = profile
            created["inner"] = inner
            return inner

        session = GenderAwareSession(inner_factory=factory, max_wait_ms=1500, pickup_tone=False)
        await session.attach(call)
        await feed(session, tone_ulaw(220.0, 1000, volume=0.3))
        self.assertEqual(created["profile"].gender, "female")

        before = len(created["inner"].audio)
        await feed(session, tone_ulaw(220.0, 200, volume=0.3))
        self.assertGreater(len(created["inner"].audio), before)

        # 두 번째 판정이 일어나 내부 세션이 다시 만들어지면 안 된다
        self.assertIs(session.inner, created["inner"])
        await session.stop()

    async def test_watchdog_falls_back_to_neutral(self) -> None:
        call = FakeCall()
        created: dict[str, Any] = {}

        def factory(profile: VoiceProfile) -> FakeInner:
            inner = FakeInner()
            created["profile"] = profile
            created["inner"] = inner
            return inner

        session = GenderAwareSession(inner_factory=factory, max_wait_ms=300, pickup_tone=False)
        await session.attach(call)
        await session.feed_audio(silence_ulaw(200), 0)
        await asyncio.sleep(0.45)

        self.assertIn("profile", created)
        self.assertEqual(created["profile"].gender, "unknown")
        self.assertTrue(created["inner"].started)
        await session.stop()

    async def test_pickup_tone_is_played_while_waiting(self) -> None:
        call = FakeCall()
        session = GenderAwareSession(
            inner_factory=lambda profile: FakeInner(),
            max_wait_ms=1500,
            pickup_tone=True,
            pickup_tone_delay_ms=10,
        )
        await session.attach(call)
        await asyncio.sleep(0.08)
        self.assertTrue(call.sent_audio, "연결음이 재생되지 않았다")
        self.assertEqual(len(call.sent_audio[0]), 1600)  # 200ms @ 8kHz
        await session.stop()

    async def test_factory_failure_does_not_crash(self) -> None:
        call = FakeCall()

        def factory(profile: VoiceProfile) -> FakeInner:
            raise RuntimeError("OPENAI_API_KEY 없음(테스트)")

        session = GenderAwareSession(inner_factory=factory, max_wait_ms=1500, pickup_tone=False)
        await session.attach(call)
        with self.assertLogs("gender_router.session", level="ERROR"):
            await feed(session, tone_ulaw(120.0, 1000, volume=0.3))  # 예외가 새어나오면 실패
        self.assertIsNone(session.inner)
        await session.stop()

    async def test_dtmf_before_start_is_delivered_later(self) -> None:
        call = FakeCall()
        created: dict[str, Any] = {}

        def factory(profile: VoiceProfile) -> FakeInner:
            inner = FakeInner()
            created["inner"] = inner
            return inner

        session = GenderAwareSession(inner_factory=factory, max_wait_ms=1500, pickup_tone=False)
        await session.attach(call)
        await session.feed_dtmf("1")
        await feed(session, tone_ulaw(120.0, 1000, volume=0.3))
        self.assertEqual(created["inner"].dtmf, ["1"])
        await session.stop()

    async def test_stop_during_session_start_cleans_up_inner(self) -> None:
        """세션을 여는 사이 통화가 끊기면 열린 세션을 닫고 버린다(누수 방지)."""
        gate = asyncio.Event()
        inner = FakeInner()

        async def slow_start(call: Any) -> None:
            await gate.wait()
            inner.started = True

        inner.start = slow_start  # type: ignore[method-assign]

        call = FakeCall()
        session = GenderAwareSession(
            inner_factory=lambda profile: inner, max_wait_ms=1500, pickup_tone=False
        )
        await session.attach(call)

        task = asyncio.ensure_future(feed(session, tone_ulaw(120.0, 1000, volume=0.3)))
        await asyncio.sleep(0.1)
        await session.stop()
        gate.set()
        await task

        self.assertTrue(inner.stopped)
        self.assertIsNone(session.inner)

    async def test_telemetry_and_stop(self) -> None:
        call = FakeCall()
        inner = FakeInner()
        session = GenderAwareSession(inner_factory=lambda profile: inner, max_wait_ms=1500, pickup_tone=False)
        await session.attach(call)
        await feed(session, tone_ulaw(120.0, 1000, volume=0.3))

        telemetry = session.get_telemetry()
        self.assertEqual(telemetry["model"], "fake-realtime")
        self.assertEqual(telemetry["genderRouter"]["profile"]["gender"], "male")

        await session.stop()
        self.assertTrue(inner.stopped)


if __name__ == "__main__":
    unittest.main()
