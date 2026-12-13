"""멘트·프롬프트 테스트 — 성별/톤 분기와 whisper 문구가 계약대로 나오는지."""

from __future__ import annotations

import pathlib
import sys
import unittest
from dataclasses import replace

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import prompts  # noqa: E402
from config import Settings  # noqa: E402
from gender_analyzer import VoiceProfile  # noqa: E402


def settings(**overrides: object) -> Settings:
    base = Settings(
        api_key="dummy-key",
        account_id="ACtest",
        from_number="07052370744",
        openai_api_key="dummy-openai",
        store_name="일죽 미용실",
        store_hours="10:00-20:00",
        store_address="경기도 안성시 일죽면 중앙로 1",
        store_parking="건물 뒤 3대",
        store_services="커트, 펌, 염색",
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


class GreetingTests(unittest.TestCase):
    def test_gender_changes_wording(self) -> None:
        male = prompts.greeting_for(VoiceProfile(gender="male", tone="calm"), "매장")
        female = prompts.greeting_for(VoiceProfile(gender="female", tone="calm"), "매장")
        self.assertNotEqual(male, female)
        self.assertIn("매장", male)
        self.assertIn("매장", female)

    def test_urgent_is_shorter_than_calm(self) -> None:
        calm = prompts.greeting_for(VoiceProfile(gender="male", tone="calm"), "매장")
        urgent = prompts.greeting_for(VoiceProfile(gender="male", tone="urgent"), "매장")
        self.assertLess(len(urgent), len(calm))

    def test_unknown_falls_back_to_neutral(self) -> None:
        text = prompts.greeting_for(VoiceProfile(), "매장")
        self.assertIn("무엇을 도와드릴까요", text)


class SystemPromptTests(unittest.TestCase):
    def test_prompt_contains_greeting_facts_and_rules(self) -> None:
        profile = VoiceProfile(gender="female", tone="calm")
        prompt = prompts.build_system_prompt(settings=settings(), profile=profile)
        greeting = prompts.greeting_for(profile, "일죽 미용실")
        self.assertIn(greeting, prompt)
        self.assertIn("10:00-20:00", prompt)
        self.assertIn("건물 뒤 3대", prompt)
        self.assertIn(prompts.HANDOFF_LINE, prompt)
        # 성별 판정을 손님에게 말하지 않도록 하는 금지 조항
        self.assertIn("손님에게 쓰지 않습니다", prompt)

    def test_prompt_differs_by_gender(self) -> None:
        male = prompts.build_system_prompt(
            settings=settings(), profile=VoiceProfile(gender="male", tone="calm")
        )
        female = prompts.build_system_prompt(
            settings=settings(), profile=VoiceProfile(gender="female", tone="calm")
        )
        self.assertNotEqual(male, female)

    def test_missing_store_info_is_not_invented(self) -> None:
        prompt = prompts.build_system_prompt(
            settings=settings(store_hours="", store_address=""),
            profile=VoiceProfile(gender="male", tone="calm"),
        )
        self.assertNotIn("10:00-20:00", prompt)
        self.assertNotIn("안성시 일죽면 중앙로", prompt)
        self.assertIn("지어내지 않습니다", prompt)


class WhisperTests(unittest.TestCase):
    def test_brief_example_wording(self) -> None:
        """과제에서 요구한 문구 형태: "남성 고객님(차분한 톤), 예약 문의로 연결합니다.\""""
        text = prompts.build_whisper(VoiceProfile(gender="male", tone="calm"), "booking")
        self.assertEqual(text, "남성 고객님(차분한 톤), 예약 문의로 연결합니다.")

    def test_josa_follows_final_consonant(self) -> None:
        self.assertTrue(prompts.build_whisper(VoiceProfile(gender="male"), "owner_request").endswith("으로 연결합니다."))
        self.assertTrue(prompts.build_whisper(VoiceProfile(gender="male"), "price").endswith("문의로 연결합니다."))

    def test_unknown_profile_whisper(self) -> None:
        text = prompts.build_whisper(VoiceProfile(), "location")
        self.assertIn("고객님", text)
        self.assertIn("위치·주차 문의", text)


if __name__ == "__main__":
    unittest.main()
