"""μ-law 변환 단위 테스트 (표준 G.711 값 + 왕복 왜곡)."""

from __future__ import annotations

import math
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from ulaw import (  # noqa: E402
    pcm16_to_float,
    pcm16_to_ulaw,
    tone_ulaw,
    ulaw_to_pcm16,
    ulaw_to_pcm16_array,
)


class ULawTests(unittest.TestCase):
    def test_reference_values(self) -> None:
        """G.711 표준표의 기준값 (0x00=-32124, 0x80=+32124, 0xFF/0x7F=0)."""
        self.assertEqual(ulaw_to_pcm16(bytes([0x00])), (-32124).to_bytes(2, "little", signed=True))
        self.assertEqual(ulaw_to_pcm16(bytes([0x80])), (32124).to_bytes(2, "little", signed=True))
        self.assertEqual(ulaw_to_pcm16(bytes([0xFF])), (0).to_bytes(2, "little", signed=True))
        self.assertEqual(ulaw_to_pcm16(bytes([0x7F])), (0).to_bytes(2, "little", signed=True))

    def test_zero_encodes_to_ff(self) -> None:
        self.assertEqual(pcm16_to_ulaw((0).to_bytes(2, "little", signed=True)), b"\xff")

    def test_sign_and_symmetry(self) -> None:
        """양수/음수는 부호 비트만 달라야 한다(오디오 잡음의 원인이 되는 비대칭 방지)."""
        for value in (100, 500, 3000, 12000, 30000):
            pos = pcm16_to_ulaw(value.to_bytes(2, "little", signed=True))[0]
            neg = pcm16_to_ulaw((-value).to_bytes(2, "little", signed=True))[0]
            decoded_pos = int(ulaw_to_pcm16_array(bytes([pos]))[0])
            decoded_neg = int(ulaw_to_pcm16_array(bytes([neg]))[0])
            self.assertGreater(decoded_pos, 0)
            self.assertLess(decoded_neg, 0)
            self.assertLess(abs(abs(decoded_pos) - abs(decoded_neg)), 64)

    def test_sine_roundtrip_distortion_is_small(self) -> None:
        """440Hz 사인파를 μ-law 로 왕복시켜도 파형이 크게 망가지지 않는다."""
        sr = 8000
        t = np.arange(sr // 2) / sr
        original = (0.4 * np.sin(2 * math.pi * 440 * t)).astype(np.float32)
        pcm = (original * 32767).astype("<i2").tobytes()

        decoded = pcm16_to_float(ulaw_to_pcm16(pcm16_to_ulaw(pcm)))
        self.assertEqual(decoded.shape, original.shape)

        # μ-law 는 8bit 압신이므로 완전 무손실은 아니다. SNR 로 확인한다(> 25dB).
        noise = decoded - original
        snr_db = 10 * math.log10(float(np.mean(original**2)) / max(float(np.mean(noise**2)), 1e-12))
        self.assertGreater(snr_db, 25.0, f"SNR={snr_db:.1f}dB")

    def test_tone_ulaw_length_and_level(self) -> None:
        data = tone_ulaw(220.0, 200, sample_rate=8000)
        self.assertEqual(len(data), 1600)  # 200ms @ 8kHz = 1 byte/sample
        samples = ulaw_to_pcm16_array(data)
        self.assertLess(int(np.max(np.abs(samples.astype(np.int32)))), 4000)  # 0.08 볼륨
        self.assertGreater(int(np.max(np.abs(samples.astype(np.int32)))), 100)


if __name__ == "__main__":
    unittest.main()
