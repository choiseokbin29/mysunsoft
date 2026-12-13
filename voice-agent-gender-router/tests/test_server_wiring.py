"""실제 SDK 와의 배선 테스트 (네트워크·API 호출 없음).

`KATAgent` 생성자는 키·번호 형식만 검사하고 접속은 `serve()` 에서 한다. 그래서 여기서는
**진짜 SDK 클래스**로 에이전트를 조립해, 우리 코드가 실제 시그니처와 맞물리는지 확인한다.
"""

from __future__ import annotations

import pathlib
import sys
import unittest
from dataclasses import replace

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from koreaaitel.agent import KATAgent  # noqa: E402
from koreaaitel.agent.pipeline import OpenAIRealtime, Session  # noqa: E402

from config import Settings  # noqa: E402
from gender_analyzer import VoiceProfile  # noqa: E402
from gender_session import GenderAwareSession  # noqa: E402
from server import build_agent, make_session_factory  # noqa: E402


def settings(**overrides: object) -> Settings:
    base = Settings(
        api_key="dummy-test-key",
        account_id="ACxxxxxxxxxxxxxxxx",
        from_number="07052370744",
        openai_api_key="dummy-openai-key",
        store_name="일죽 미용실",
        store_hours="10:00-20:00",
        store_address="경기도 안성시 일죽면 중앙로 1",
        owner_phone_default="01011112222",
        owner_phone_male_support="01033334444",
        voice_male="ash",
        voice_female="coral",
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


class SdkWiringTests(unittest.TestCase):
    def test_build_agent_uses_real_sdk(self) -> None:
        agent, escalation = build_agent(settings())
        self.assertIsInstance(agent, KATAgent)
        self.assertIsNotNone(escalation)

    def test_session_factory_returns_protocol_implementations(self) -> None:
        factory = make_session_factory(settings())
        first = factory()
        second = factory()
        self.assertIsInstance(first, GenderAwareSession)
        self.assertIsInstance(first, Session)
        self.assertIsNot(first, second, "통화마다 새 세션이어야 한다(동시 통화 대비)")

    def test_inner_session_uses_gender_specific_prompt_and_voice(self) -> None:
        session = make_session_factory(settings())()
        male = session.build_inner(VoiceProfile(gender="male", tone="calm"))
        female = session.build_inner(VoiceProfile(gender="female", tone="urgent"))
        neutral = session.build_inner(VoiceProfile())

        self.assertIsInstance(male, OpenAIRealtime)
        self.assertEqual(male._config.voice, "ash")
        self.assertEqual(female._config.voice, "coral")
        self.assertEqual(neutral._config.voice, "marin")
        self.assertNotEqual(male._config.system_prompt, female._config.system_prompt)
        self.assertIn("일죽 미용실", male._config.system_prompt)

    def test_female_min_hz_setting_reaches_analyzer(self) -> None:
        session = make_session_factory(settings(female_min_hz=200.0, male_max_hz=180.0))()
        analyzer = session._analyzer
        self.assertEqual(analyzer.config.female_min_hz, 200.0)
        self.assertEqual(analyzer.config.male_max_hz, 180.0)


if __name__ == "__main__":
    unittest.main()
