"""성별·톤 판별기 단위 테스트.

합성 사인파(120Hz 남성음 / 220Hz 여성음)를 **실제 전화 포맷인 μ-law 8kHz** 로 만들어
분석기에 그대로 넣는다. 즉 "전화에서 오는 바이트 → 판정" 경로 전체를 검증한다.
"""

from __future__ import annotations

import math
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from gender_analyzer import AnalyzerConfig, VoiceProfile, GenderToneAnalyzer  # noqa: E402
from ulaw import tone_ulaw  # noqa: E402


def sine(freq_hz: float, duration_ms: int, sr: int = 8000, volume: float = 0.3) -> np.ndarray:
    t = np.arange(int(sr * duration_ms / 1000)) / sr
    return (volume * np.sin(2 * math.pi * freq_hz * t)).astype(np.float32)


def harmonic_voice(f0: float, duration_ms: int, sr: int = 8000) -> np.ndarray:
    """배음이 강한 '말소리 비슷한' 파형(옥타브 오류 시험용)."""
    t = np.arange(int(sr * duration_ms / 1000)) / sr
    wave = (
        0.20 * np.sin(2 * math.pi * f0 * t)
        + 0.30 * np.sin(2 * math.pi * 2 * f0 * t)
        + 0.10 * np.sin(2 * math.pi * 3 * f0 * t)
    )
    return wave.astype(np.float32)


def syllabic_bursts(f0: float, sr: int = 8000, bursts: int = 5, on_ms: int = 90, off_ms: int = 45) -> np.ndarray:
    """음절처럼 끊어지는 파형(톤 '다급' 판정용)."""
    parts = []
    for _ in range(bursts):
        parts.append(sine(f0, on_ms, sr, volume=0.3))
        parts.append(np.zeros(int(sr * off_ms / 1000), dtype=np.float32))
    return np.concatenate(parts)


class GenderDetectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.analyzer = GenderToneAnalyzer(AnalyzerConfig())

    def test_male_120hz_pcm16(self) -> None:
        profile = self.analyzer.analyze(sine(120, 700), sample_rate=8000)
        self.assertTrue(profile.decided, profile.reason)
        self.assertEqual(profile.gender, "male")
        self.assertAlmostEqual(profile.f0_hz or 0, 120.0, delta=6.0)
        self.assertIn("남성", profile.customer_label)

    def test_female_220hz_pcm16(self) -> None:
        profile = self.analyzer.analyze(sine(220, 700), sample_rate=8000)
        self.assertTrue(profile.decided, profile.reason)
        self.assertEqual(profile.gender, "female")
        self.assertAlmostEqual(profile.f0_hz or 0, 220.0, delta=8.0)

    def test_male_120hz_ulaw_8k(self) -> None:
        """실제 전화 경로: 120Hz 톤 → μ-law → 분석."""
        profile = self.analyzer.analyze_ulaw(tone_ulaw(120.0, 700), sample_rate=8000)
        self.assertTrue(profile.decided, profile.reason)
        self.assertEqual(profile.gender, "male")
        self.assertAlmostEqual(profile.f0_hz or 0, 120.0, delta=8.0)

    def test_female_220hz_ulaw_8k(self) -> None:
        profile = self.analyzer.analyze_ulaw(tone_ulaw(220.0, 700), sample_rate=8000)
        self.assertTrue(profile.decided, profile.reason)
        self.assertEqual(profile.gender, "female")

    def test_male_ulaw_16k(self) -> None:
        """16kHz 로 올려 받는 경로도 같은 시간 창에서 동작해야 한다."""
        analyzer = self.analyzer
        pcm = sine(115, 700, sr=16000)
        profile = analyzer.analyze(pcm, sample_rate=16000)
        self.assertTrue(profile.decided, profile.reason)
        self.assertEqual(profile.gender, "male")
        self.assertAlmostEqual(profile.f0_hz or 0, 115.0, delta=8.0)

    def test_low_male_and_high_female(self) -> None:
        self.assertEqual(self.analyzer.analyze(sine(90, 700)).gender, "male")
        self.assertEqual(self.analyzer.analyze(sine(280, 700)).gender, "female")

    def test_octave_error_is_suppressed(self) -> None:
        """2배음이 더 강해도 기본주파수(220Hz)를 고른다."""
        profile = self.analyzer.analyze(harmonic_voice(220.0, 800), sample_rate=8000)
        self.assertTrue(profile.decided)
        self.assertAlmostEqual(profile.f0_hz or 0, 220.0, delta=22.0)
        self.assertEqual(profile.gender, "female")

    def test_silence_is_unknown(self) -> None:
        profile = self.analyzer.analyze(np.zeros(8000, dtype=np.float32))
        self.assertFalse(profile.decided)
        self.assertEqual(profile.gender, "unknown")
        self.assertIn("유성", profile.reason)

    def test_white_noise_is_not_decided(self) -> None:
        rng = np.random.default_rng(1234)
        noise = (rng.standard_normal(8000) * 0.05).astype(np.float32)
        profile = self.analyzer.analyze(noise)
        self.assertFalse(profile.decided, f"잡음이 판정됨: {profile.to_dict()}")
        self.assertEqual(profile.gender, "unknown")

    def test_too_short_utterance_is_undecided(self) -> None:
        profile = self.analyzer.analyze(sine(120, 120))
        self.assertFalse(profile.decided)
        self.assertEqual(profile.gender, "unknown")
        self.assertIn("부족", profile.reason)

    def test_ambiguous_pitch_between_bands(self) -> None:
        """165~175Hz 중첩 구간은 성별을 단정하지 않는다(중립 멘트로 떨어짐)."""
        profile = self.analyzer.analyze(sine(170, 700))
        self.assertTrue(profile.decided)
        self.assertEqual(profile.gender, "unknown")
        self.assertIn("중첩", profile.reason)


class ToneTests(unittest.TestCase):
    def setUp(self) -> None:
        self.analyzer = GenderToneAnalyzer(AnalyzerConfig())

    def test_steady_voice_is_calm(self) -> None:
        profile = self.analyzer.analyze(sine(130, 900, volume=0.25))
        self.assertEqual(profile.tone, "calm")
        self.assertEqual(profile.customer_label, "남성 고객님(차분한 톤)")

    def test_bursty_voice_is_urgent(self) -> None:
        profile = self.analyzer.analyze(syllabic_bursts(200))
        self.assertEqual(profile.tone, "urgent", profile.to_dict())

    def test_tone_unknown_for_short_sound(self) -> None:
        profile = self.analyzer.analyze(sine(150, 300))
        self.assertEqual(profile.tone, "unknown")


class ProfileFormattingTests(unittest.TestCase):
    def test_labels(self) -> None:
        self.assertEqual(
            VoiceProfile(gender="male", tone="calm").customer_label, "남성 고객님(차분한 톤)"
        )
        self.assertEqual(
            VoiceProfile(gender="female", tone="urgent").customer_label, "여성 고객님(다급한 톤)"
        )
        self.assertEqual(VoiceProfile().customer_label, "고객님")

    def test_to_dict_is_json_safe(self) -> None:
        import json

        payload = VoiceProfile(gender="male", tone="calm", f0_hz=128.4).to_dict()
        json.dumps(payload)  # 예외가 나면 실패
        self.assertEqual(payload["gender"], "male")
        self.assertEqual(payload["f0_hz"], 128.4)


if __name__ == "__main__":
    unittest.main()
