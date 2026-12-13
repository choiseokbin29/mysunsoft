"""호 전환 판단 테스트 — warm transfer 인자·라우팅·whisper·중복 방지."""

from __future__ import annotations

import asyncio
import pathlib
import sys
import unittest
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import prompts  # noqa: E402
from escalation import EscalationManager, TransferPolicy  # noqa: E402
from gender_analyzer import VoiceProfile  # noqa: E402
from gender_session import METADATA_KEY  # noqa: E402


class FakeCall:
    def __init__(
        self, profile: VoiceProfile | None = None, call_id: str = "CA_esc", *, slow_transfer: bool = False
    ) -> None:
        self.call_id = call_id
        self.metadata: dict[str, Any] = {}
        if profile is not None:
            self.metadata[METADATA_KEY] = profile.to_dict()
        self.transfers: list[dict[str, Any]] = []
        self._slow_transfer = slow_transfer

    async def transfer(self, to: str, **kwargs: Any) -> dict[str, Any]:
        self.transfers.append({"to": to, **kwargs})
        if self._slow_transfer:
            # 실제 SDK 는 control WS 로 요청을 보내며 await 한다(취소되면 전환이 날아간다).
            await asyncio.sleep(0.02)
        return {"status": "initiated", "transferSequence": 1}


MALE = VoiceProfile(gender="male", tone="calm", f0_hz=118.0, confidence=0.8, decided=True)
FEMALE = VoiceProfile(gender="female", tone="urgent", f0_hz=235.0, confidence=0.7, decided=True)


def policy(**overrides: Any) -> TransferPolicy:
    base = dict(
        number_default="01011112222",
        number_male="01033334444",
        number_female="01055556666",
        ack_wait_s=4.0,
        max_unresolved=3,
        failure_message="잠시 후 다시 전화 주세요.",
    )
    base.update(overrides)
    return TransferPolicy(**base)


class TransferTriggerTests(unittest.IsolatedAsyncioTestCase):
    async def test_owner_request_transfers_with_gender_whisper(self) -> None:
        call = FakeCall(MALE)
        mgr = EscalationManager(policy())

        await mgr.handle_transcript(call, "user", "사장님 바꿔주세요")
        self.assertEqual(call.transfers, [], "안내 문장을 말하기 전에 넘기면 안 된다")

        await mgr.handle_transcript(call, "assistant", prompts.HANDOFF_LINE)

        self.assertEqual(len(call.transfers), 1)
        sent = call.transfers[0]
        self.assertEqual(sent["to"], "01033334444")  # 남성 고객 → 남성 담당자
        self.assertEqual(sent["mode"], "warm")
        self.assertEqual(sent["after_transfer"], "terminate")
        self.assertEqual(sent["hold_media"], "ringback")
        self.assertEqual(sent["timeout"], 25)
        self.assertEqual(sent["failure_message"], "잠시 후 다시 전화 주세요.")
        self.assertIn("남성 고객님(차분한 톤)", sent["whisper"])
        self.assertIn("담당자 연결 요청", sent["whisper"])

    async def test_female_routing(self) -> None:
        call = FakeCall(FEMALE)
        mgr = EscalationManager(policy())
        await mgr.handle_transcript(call, "user", "직원분이랑 통화할래요")
        await mgr.handle_transcript(call, "assistant", "네, 담당자분께 연결해 드리겠습니다.")
        self.assertEqual(call.transfers[0]["to"], "01055556666")
        self.assertIn("여성 고객님(다급한 톤)", call.transfers[0]["whisper"])

    async def test_unknown_gender_uses_default_number(self) -> None:
        call = FakeCall(VoiceProfile())
        mgr = EscalationManager(policy())
        await mgr.handle_transcript(call, "user", "대표님 연결해 주세요")
        await mgr.handle_transcript(call, "assistant", prompts.HANDOFF_LINE)
        self.assertEqual(call.transfers[0]["to"], "01011112222")
        self.assertIn("고객님,", call.transfers[0]["whisper"])

    async def test_ack_timeout_fires_without_assistant_line(self) -> None:
        call = FakeCall(MALE)
        mgr = EscalationManager(policy(ack_wait_s=0.05))
        await mgr.handle_transcript(call, "user", "사장 좀 바꿔줘요")
        self.assertEqual(call.transfers, [])
        await asyncio.sleep(0.15)
        self.assertEqual(len(call.transfers), 1)

    async def test_ack_timeout_transfer_survives_async_transfer(self) -> None:
        """ack 대기 태스크가 자기 자신을 취소해 전환을 날리는 회귀 방지."""
        call = FakeCall(MALE, slow_transfer=True)
        mgr = EscalationManager(policy(ack_wait_s=0.02))
        await mgr.handle_transcript(call, "user", "사장 좀 바꿔줘요")
        await asyncio.sleep(0.12)
        self.assertEqual(len(call.transfers), 1)
        self.assertEqual(mgr.state(call).transfer_result, {"status": "initiated", "transferSequence": 1})

    async def test_only_one_transfer_per_call(self) -> None:
        call = FakeCall(MALE)
        mgr = EscalationManager(policy())
        await mgr.handle_transcript(call, "user", "사장님 바꿔주세요")
        await mgr.handle_transcript(call, "assistant", prompts.HANDOFF_LINE)
        await mgr.handle_transcript(call, "user", "사장님 바꿔주세요")
        await mgr.handle_transcript(call, "assistant", prompts.HANDOFF_LINE)
        await mgr.handle_transcript(call, "user", "직원 연결해 주세요")
        self.assertEqual(len(call.transfers), 1)

    async def test_repeated_frustration_escalates(self) -> None:
        call = FakeCall(MALE)
        mgr = EscalationManager(policy(ack_wait_s=0.01, max_unresolved=3))
        await mgr.handle_transcript(call, "user", "환불이 안 돼요")
        await mgr.handle_transcript(call, "user", "계속 안 된다고요")
        self.assertEqual(call.transfers, [])
        await mgr.handle_transcript(call, "user", "진짜 답답하네요")
        await asyncio.sleep(0.05)
        self.assertEqual(len(call.transfers), 1)
        self.assertIn("불만", call.transfers[0]["whisper"])

    async def test_reask_when_assistant_was_uncertain(self) -> None:
        """AI 가 '확인해서 안내' 로 답한 뒤 손님이 같은 용건을 다시 물으면 카운트된다."""
        call = FakeCall(FEMALE)
        mgr = EscalationManager(policy(ack_wait_s=0.01, max_unresolved=2))
        for _ in range(2):
            await mgr.handle_transcript(call, "user", "예약 가능한 시간 알려주세요")
            await mgr.handle_transcript(call, "assistant", "확인해서 문자로 안내드리겠습니다.")
        await mgr.handle_transcript(call, "user", "그 시간 예약 되나요?")
        await asyncio.sleep(0.05)
        self.assertEqual(len(call.transfers), 1)

    async def test_no_number_configured_does_not_transfer(self) -> None:
        call = FakeCall(MALE)
        mgr = EscalationManager(policy(number_default=None, number_male=None, number_female=None))
        await mgr.handle_transcript(call, "user", "사장님 바꿔주세요")
        with self.assertLogs("gender_router.escalation", level="ERROR"):
            await mgr.handle_transcript(call, "assistant", prompts.HANDOFF_LINE)
        self.assertEqual(call.transfers, [])
        self.assertFalse(mgr.state(call).transferred)

    async def test_greeting_does_not_trigger_transfer(self) -> None:
        """일반 문의에서는 전환하지 않는다(정상 예약 통화가 끊기면 안 된다)."""
        call = FakeCall(MALE)
        mgr = EscalationManager(policy())
        await mgr.handle_transcript(call, "user", "오늘 저녁 예약하고 싶어요")
        await mgr.handle_transcript(call, "assistant", "네, 몇 시가 좋으세요?")
        await mgr.handle_transcript(call, "user", "7시요")
        await mgr.handle_transcript(call, "assistant", "7시 예약 도와드리겠습니다.")
        self.assertEqual(call.transfers, [])

    async def test_forget_cancels_pending(self) -> None:
        call = FakeCall(MALE)
        mgr = EscalationManager(policy(ack_wait_s=0.05))
        await mgr.handle_transcript(call, "user", "사장님 바꿔주세요")
        mgr.forget(call)
        await asyncio.sleep(0.12)
        self.assertEqual(call.transfers, [])


if __name__ == "__main__":
    unittest.main()
