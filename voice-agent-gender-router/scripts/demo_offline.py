#!/usr/bin/env python3
"""오프라인 데모 — 전화·API 키 없이 전체 흐름을 눈으로 확인한다.

    python scripts/demo_offline.py            # 남성 120Hz 손님
    python scripts/demo_offline.py --female   # 여성 220Hz 손님

실제 전화 대신 합성 음성을 μ-law 8kHz 로 만들어 `GenderAwareSession.feed_audio` 에 넣고,
판정 → 맞춤 인사 → "사장 바꿔줘" → warm transfer 인자까지 그대로 출력한다.
"""

from __future__ import annotations

import argparse
import asyncio
import pathlib
import sys
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from escalation import EscalationManager, TransferPolicy  # noqa: E402
from gender_analyzer import AnalyzerConfig, GenderToneAnalyzer, VoiceProfile  # noqa: E402
from gender_session import METADATA_KEY, GenderAwareSession  # noqa: E402
from prompts import HANDOFF_LINE, build_system_prompt, build_whisper, greeting_for  # noqa: E402
from ulaw import tone_ulaw  # noqa: E402


class DemoCall:
    call_id = "CA_demo"

    def __init__(self) -> None:
        self.metadata: dict[str, Any] = {}
        self.transfers: list[dict[str, Any]] = []

    async def send_audio(self, audio: bytes) -> None:
        print(f"  [송신] 연결음 {len(audio)} bytes (μ-law 8kHz)")

    async def transfer(self, to: str, **kwargs: Any) -> dict[str, Any]:
        self.transfers.append({"to": to, **kwargs})
        print(f"  [호 전환] → {to}")
        for key, value in kwargs.items():
            print(f"      {key}: {value!r}")
        return {"status": "initiated", "transferSequence": 1}


class DemoInner:
    """내부 세션 대역 — 실제로는 OpenAIRealtime 이 붙는다."""

    def __init__(self, profile: VoiceProfile) -> None:
        self.profile = profile
        self.audio_bytes = 0

    async def prewarm(self) -> None: ...
    async def attach(self, call: Any) -> None: ...
    async def start(self, call: Any) -> None:
        print(f"  [세션 시작] 지침 첫마디: \"{greeting_for(self.profile, '일죽 미용실')}\"")

    async def feed_audio(self, audio: bytes, timestamp: int) -> None:
        self.audio_bytes += len(audio)

    async def feed_dtmf(self, digits: str) -> None: ...

    async def stop(self) -> None: ...

    def get_telemetry(self) -> dict[str, Any]:
        return {"model": "demo"}


async def run(female: bool) -> None:
    freq = 220.0 if female else 120.0
    call = DemoCall()
    inner_holder: dict[str, DemoInner] = {}

    def factory(profile: VoiceProfile) -> DemoInner:
        inner = DemoInner(profile)
        inner_holder["inner"] = inner
        return inner

    session = GenderAwareSession(
        inner_factory=factory,
        analyzer=GenderToneAnalyzer(AnalyzerConfig()),
        max_wait_ms=1800,
        pickup_tone=True,
        pickup_tone_delay_ms=100,
    )
    print(f"1) 전화 연결 — 손님이 {freq:.0f}Hz 목소리로 '여보세요?' (μ-law 20ms 프레임)")
    await session.attach(call)

    voice = tone_ulaw(freq, 1000, volume=0.3)
    for offset in range(0, len(voice), 160):
        await session.feed_audio(voice[offset : offset + 160], offset * 1000 // 8000)

    profile = session.profile
    assert profile is not None
    print(f"\n2) 판정 결과: {profile.customer_label}  (F0 {profile.f0_hz:.0f}Hz, 신뢰도 {profile.confidence})")
    print(f"   손님 metadata: {call.metadata[METADATA_KEY]}")
    print(f"   손님 첫 마디 {voice and inner_holder['inner'].audio_bytes} bytes 가 모델로 전달됨\n")

    policy = TransferPolicy(
        number_default="01011112222",
        number_male="01033334444",
        number_female="01055556666",
        failure_message="잠시 후 다시 전화 주세요.",
    )
    mgr = EscalationManager(policy)
    print("3) 손님: \"사장님 바꿔주세요\"")
    await mgr.handle_transcript(call, "user", "사장님 바꿔주세요")
    print(f"4) AI: \"{HANDOFF_LINE}\"")
    await mgr.handle_transcript(call, "assistant", HANDOFF_LINE)
    await asyncio.sleep(0)

    print("\n5) 담당자가 듣는 whisper:")
    print("   " + build_whisper(profile, "owner_request"))
    print("\n6) AI 에 전달된 지침(앞부분):")
    print("\n".join("   " + line for line in _system_prompt_preview(profile).splitlines()[:8]))
    await session.stop()


def _system_prompt_preview(profile: VoiceProfile) -> str:
    from config import Settings

    settings = Settings(
        api_key="demo",
        account_id="demo",
        from_number="07052370744",
        openai_api_key="demo",
        store_name="일죽 미용실",
        store_hours="10:00-20:00",
        store_address="경기도 안성시 일죽면 중앙로 1",
        store_parking="건물 뒤 3대",
        store_services="커트, 펌, 염색",
    )
    return build_system_prompt(settings=settings, profile=profile)


def main() -> int:
    parser = argparse.ArgumentParser(description="오프라인 데모")
    parser.add_argument("--female", action="store_true", help="여성 220Hz 손님으로 시뮬레이션")
    args = parser.parse_args()
    asyncio.run(run(args.female))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
