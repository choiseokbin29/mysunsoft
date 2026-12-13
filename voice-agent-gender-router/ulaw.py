"""G.711 μ-law 변환 유틸리티.

한국AI통신 Voice Agent SDK 의 미디어 스트림은 **G.711 μ-law, 8kHz, mono** 를 쓴다.
(`koreaaitel.agent` 문서: "오디오 포맷은 G.711 μ-law, 8kHz, mono입니다",
`call.send_audio()` 도 μ-law 바이트를 받는다 — PCM16 을 넣으면 예외 없이 잡음이 된다.)

이 모듈은 외부 의존성 없이 표준 G.711 알고리즘으로 인코딩/디코딩한다.
서버 전체가 이 파일 하나를 통해 μ-law ↔ PCM16 을 오가므로, 분석기 단위 테스트에서
"실제 전화에서 오는 바이트 그대로" 를 재현할 수 있다.
"""

from __future__ import annotations

import struct

import numpy as np

BIAS = 0x84
CLIP = 32635

# 표준 G.711 μ-law → 선형 PCM16 디코드 테이블 (Sun/CCITT 정의)
_DECODE_TABLE: list[int] = []


def _build_decode_table() -> list[int]:
    table: list[int] = []
    for i in range(256):
        u = ~i & 0xFF
        t = ((u & 0x0F) << 3) + BIAS
        t <<= (u & 0x70) >> 4
        table.append(BIAS - t if (u & 0x80) else t - BIAS)
    return table


_DECODE_TABLE = _build_decode_table()
_DECODE_ARRAY = np.array(_DECODE_TABLE, dtype=np.int16)


def ulaw_to_pcm16(ulaw: bytes) -> bytes:
    """μ-law 바이트 → PCM16 signed 16-bit little-endian 바이트."""
    if not ulaw:
        return b""
    samples = _DECODE_ARRAY[np.frombuffer(ulaw, dtype=np.uint8)]
    return samples.astype("<i2").tobytes()


def ulaw_to_pcm16_array(ulaw: bytes) -> np.ndarray:
    """μ-law 바이트 → numpy int16 배열 (분석용)."""
    if not ulaw:
        return np.zeros(0, dtype=np.int16)
    return _DECODE_ARRAY[np.frombuffer(ulaw, dtype=np.uint8)].astype(np.int16)


def pcm16_to_ulaw(pcm: bytes) -> bytes:
    """PCM16 signed 16-bit little-endian 바이트 → μ-law 바이트."""
    if not pcm:
        return b""
    samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2")
    out = np.empty(len(samples), dtype=np.uint8)
    for idx, raw in enumerate(samples):
        out[idx] = _encode_sample(int(raw))
    return out.tobytes()


def _encode_sample(sample: int) -> int:
    """선형 PCM16 샘플 하나를 μ-law 바이트로 (표준 G.711)."""
    sign = 0x80 if sample < 0 else 0x00
    if sample < 0:
        sample = -sample
    if sample > CLIP:
        sample = CLIP
    sample += BIAS
    exponent = 7
    mask = 0x4000
    while exponent > 0 and (sample & mask) == 0:
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


def pcm16_to_float(pcm: bytes) -> np.ndarray:
    """PCM16 LE 바이트 → [-1.0, 1.0] float32 배열."""
    if not pcm:
        return np.zeros(0, dtype=np.float32)
    samples = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2")
    return samples.astype(np.float32) / 32768.0


def float_to_pcm16(signal: np.ndarray) -> bytes:
    """[-1.0, 1.0] float 배열 → PCM16 LE 바이트 (클리핑 포함)."""
    clipped = np.clip(signal, -1.0, 1.0)
    return (clipped * 32767.0).astype("<i2").tobytes()


def silence_ulaw(duration_ms: int, sample_rate: int = 8000) -> bytes:
    """무음 μ-law (0xFF = 0). 테스트·대기용."""
    return b"\xff" * (sample_rate * duration_ms // 1000)


def tone_ulaw(
    freq_hz: float,
    duration_ms: int,
    *,
    sample_rate: int = 8000,
    volume: float = 0.08,
    fade_ms: int = 20,
) -> bytes:
    """단일 사인파를 μ-law 로 만든다.

    - 테스트에서 "120Hz 남성음 / 220Hz 여성음" 을 전화 오디오와 같은 포맷으로 만들 때
    - 대기 중 짧은 '연결음' 을 만들 때
    """
    n = int(sample_rate * duration_ms / 1000)
    t = np.arange(n, dtype=np.float32) / sample_rate
    wave = np.sin(2.0 * np.pi * freq_hz * t).astype(np.float32) * volume
    fade = max(1, int(sample_rate * fade_ms / 1000))
    if n > 2 * fade:
        envelope = np.ones(n, dtype=np.float32)
        envelope[:fade] = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        envelope[-fade:] = np.linspace(1.0, 0.0, fade, dtype=np.float32)
        wave *= envelope
    pcm = struct.pack(f"<{n}h", *[int(v * 32767) for v in np.clip(wave, -1.0, 1.0)])
    return pcm16_to_ulaw(pcm)
