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

    def test_unknown_falls_back_to_natural_pickup(self) -> None:
        """모르면 기계적 안내문이 아니라 사람이 받는 호흡으로 시작한다."""
        text = prompts.greeting_for(VoiceProfile(), "매장")
        self.assertTrue(text.startswith("여보세요?"), text)
        self.assertIn("네~", text)
        self.assertNotIn("무엇을 도와드릴까요", text)

    def test_greeting_never_says_ai(self) -> None:
        for gender in ("male", "female", "unknown"):
            for tone in ("calm", "urgent", "unknown"):
                text = prompts.greeting_for(VoiceProfile(gender=gender, tone=tone), "마이썬스파")
                for banned in ("AI", "인공지능", "봇", "비서입니다"):
                    self.assertNotIn(banned, text, f"{gender}/{tone}: {text}")

    def test_three_styles_exist(self) -> None:
        """A 밝은 직원 / B 반문 / C 전문 비서 세 어투가 모두 준비돼 있다."""
        self.assertEqual(set(prompts.GREETING_STYLES), {"A", "B", "C"})
        self.assertIn("말씀하세요~", prompts.GREETING_STYLES["A"])
        self.assertIn("어디세요?", prompts.GREETING_STYLES["B"])
        self.assertIn("비서실", prompts.GREETING_STYLES["C"])
        used = set(prompts.GREETING_STYLE_FOR.values())
        # 매핑에 쓰인 어투 키는 모두 실제 문구가 있어야 한다(짧은 인사 포함).
        self.assertTrue(used <= (set(prompts.GREETING_STYLES) | {"short"}))
        self.assertIn("A", used)
        self.assertIn("B", used)

    def test_josa_follows_final_consonant(self) -> None:
        female_calm = VoiceProfile(gender="female", tone="calm")  # A 어투
        self.assertIn("마이썬스파예요", prompts.greeting_for(female_calm, "마이썬스파"))
        self.assertIn("미용실이에요", prompts.greeting_for(female_calm, "일죽 미용실"))

    def test_closing_line_uses_store_name(self) -> None:
        line = prompts.closing_line("마이썬스파")
        self.assertEqual(line, "마이썬스파 AI 비서가 바로 전달해 드릴게요. 감사합니다~")
        self.assertTrue(line.endswith("감사합니다~"))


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

    def test_prompt_pins_closing_disclosure_to_the_end(self) -> None:
        prompt = prompts.build_system_prompt(
            settings=settings(), profile=VoiceProfile(gender="male", tone="calm")
        )
        closing = prompts.closing_line("일죽 미용실")
        self.assertIn(closing, prompt)
        self.assertIn("맨 끝에서만", prompt)
        # 첫마디 뒤 첫 고지가 아니라, 통화 마무리 절에 있어야 한다.
        self.assertLess(prompt.index("[첫마디]"), prompt.index(closing))
        self.assertLess(prompt.index("[마지막 인사"), prompt.index(closing))
        # 고지를 위해 통화를 붙잡지 않는다는 지침
        self.assertIn("붙잡지 않고", prompt)

    def test_prompt_contains_three_tones_and_fillers(self) -> None:
        prompt = prompts.build_system_prompt(
            settings=settings(), profile=VoiceProfile(gender="female", tone="calm")
        )
        self.assertIn("A 밝은 매장 직원", prompt)
        self.assertIn("B 자연스러운 반문", prompt)
        self.assertIn("C 전문 비서", prompt)
        self.assertIn("잠시만요", prompt)

    def test_prompt_differs_by_gender(self) -> None:
        male = prompts.build_system_prompt(
            settings=settings(), profile=VoiceProfile(gender="male", tone="calm")
        )
        female = prompts.build_system_prompt(
            settings=settings(), profile=VoiceProfile(gender="female", tone="calm")
        )
        self.assertNotEqual(male, female)

    def test_prompt_caps_reply_length(self) -> None:
        """손님이 긴 말을 듣지 않는다 → 답은 한 문장, 길어도 두 문장으로 지침 맨 앞에서 묶는다."""
        prompt = prompts.build_system_prompt(
            settings=settings(), profile=VoiceProfile(gender="female", tone="calm")
        )
        self.assertIn("[답변 길이", prompt)
        self.assertIn("두 문장을 넘기지 않습니다", prompt)
        self.assertIn("세 문장 이상", prompt)
        self.assertIn("3초", prompt)
        # 길이 규칙은 첫마디·말투 규칙보다 먼저 나와야 모델이 우선 적용한다.
        self.assertLess(prompt.index("[답변 길이"), prompt.index("[첫마디]"))
        self.assertLess(prompt.index("[답변 길이"), prompt.index("[말투]"))

    def test_short_answer_examples_stay_short(self) -> None:
        self.assertTrue(prompts.SHORT_ANSWER_EXAMPLES)
        for ask, answer in prompts.SHORT_ANSWER_EXAMPLES:
            sentences = [s for s in answer.replace("?", ".").replace("!", ".").split(".") if s.strip()]
            self.assertLessEqual(len(sentences), 2, f"{ask} → {answer}")
            self.assertLessEqual(len(answer), 45, f"{ask} → {answer}")

    def test_short_answer_examples_reach_the_prompt(self) -> None:
        prompt = prompts.build_system_prompt(
            settings=settings(), profile=VoiceProfile(gender="male", tone="calm")
        )
        for ask, answer in prompts.SHORT_ANSWER_EXAMPLES:
            self.assertIn(ask, prompt)
            self.assertIn(answer, prompt)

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
