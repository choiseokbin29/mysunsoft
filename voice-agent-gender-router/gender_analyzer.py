"""첫 발화 기반 성별·목소리 톤 판별기.

한국AI통신 Voice Agent SDK 는 수신 오디오를 **G.711 μ-law 8kHz 20ms 프레임**으로
`Session.feed_audio(audio, timestamp)` 에 넘긴다. 전화 한 통의 첫 0.5~2초만 모아도
기본주파수(F0)를 안정적으로 추정할 수 있어서, 첫 마디에서 성별·톤을 판정한다.

판정 방식
---------
1. 32ms 프레임(hop 16ms)으로 잘라 DC 제거 + Hann 창.
2. 프레임 RMS 로 무음/유성을 나누고, 유성 프레임은 **정규화 자기상관(autocorrelation)**
   으로 F0 를 구한다. (60~400Hz 탐색, 옥타브 오류 억제를 위해 가장 짧은 강한 주기를 우선)
3. 유성 프레임 F0 의 중앙값으로 성별을 가른다.
   - 남성: 85~165Hz / 여성: 175~280Hz (165~175Hz 는 중첩 구간이라 `unknown`)
4. 톤(차분/다급)은 음성 구간의 에너지 변화(음절 기점 빈도), 음량 다이내믹,
   피치 흔들림으로 추정한다.

한계
----
- 목소리만으로 성별을 가르는 일은 본질적으로 확률적이다. 중성 톤·잡음·작은 소리에서
  오차가 날 수 있으므로 결과에는 항상 `confidence` 와 `reason` 을 함께 남기고,
  애매하면 `unknown`(중립 멘트) 로 떨어지게 했다.
- 톤 분류는 **휴리스틱**이다(정답 라벨이 있는 음성 데이터로 학습한 모델이 아니다).
  현장 녹음을 모아 `AnalyzerConfig` 의 임계값을 조정하는 것을 전제로 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

from ulaw import ulaw_to_pcm16_array

Gender = Literal["male", "female", "unknown"]
Tone = Literal["calm", "urgent", "unknown"]

GENDER_LABELS = {"male": "남성", "female": "여성", "unknown": "성별 미상"}
TONE_LABELS = {"calm": "차분한 톤", "urgent": "다급한 톤", "unknown": "톤 미상"}


@dataclass(frozen=True)
class AnalyzerConfig:
    """판정 임계값. 현장 녹음으로 조정할 수 있게 전부 밖으로 꺼냈다."""

    frame_ms: float = 32.0
    hop_ms: float = 16.0
    f0_min_hz: float = 60.0
    f0_max_hz: float = 400.0
    # 성별 경계: male ≤ 165Hz, female ≥ 175Hz, 그 사이는 중첩 구간(unknown)
    male_max_hz: float = 165.0
    female_min_hz: float = 175.0
    # 판정에 필요한 최소 유성 구간
    gender_min_voiced_ms: float = 250.0
    tone_min_voiced_ms: float = 400.0
    # 유성 판정
    min_rms: float = 0.008          # 전체 스케일 대비 절대 하한 (-42dBFS 근처)
    relative_rms: float = 0.20      # 이 버퍼 최대 RMS 대비 비율
    voicing_threshold: float = 0.32  # 정규화 자기상관 피크 최소값
    # 톤 판정
    urgent_onset_rate: float = 3.2   # 초당 음절 기점 수
    urgent_dynamic: float = 2.6      # p90/p50 음량비
    urgent_pitch_jitter: float = 0.22  # F0 표준편차/중앙값
    # 옥타브 오류 억제
    octave_tolerance: float = 0.85
    # 한 번에 분석하는 최대 길이(메모리·지연 상한)
    max_analyze_ms: float = 4000.0


@dataclass(frozen=True)
class VoiceProfile:
    """판정 결과 한 건."""

    gender: Gender = "unknown"
    tone: Tone = "unknown"
    f0_hz: float | None = None
    f0_stdev_hz: float | None = None
    voiced_ms: float = 0.0
    analyzed_ms: float = 0.0
    voiced_frames: int = 0
    confidence: float = 0.0
    decided: bool = False
    reason: str = ""

    @property
    def gender_label(self) -> str:
        return GENDER_LABELS[self.gender]

    @property
    def tone_label(self) -> str:
        return TONE_LABELS[self.tone]

    @property
    def customer_label(self) -> str:
        """예: "남성 고객님(차분한 톤)" — whisper·로그에 그대로 쓴다."""
        if self.gender == "unknown" and self.tone == "unknown":
            return "고객님"
        return f"{self.gender_label} 고객님({self.tone_label})"

    def to_dict(self) -> dict[str, object]:
        return {
            "gender": self.gender,
            "tone": self.tone,
            "f0_hz": None if self.f0_hz is None else round(self.f0_hz, 1),
            "f0_stdev_hz": None if self.f0_stdev_hz is None else round(self.f0_stdev_hz, 1),
            "voiced_ms": round(self.voiced_ms, 1),
            "analyzed_ms": round(self.analyzed_ms, 1),
            "confidence": round(self.confidence, 2),
            "decided": self.decided,
            "reason": self.reason,
        }


class GenderToneAnalyzer:
    """PCM16 / μ-law 버퍼를 받아 VoiceProfile 을 돌려주는 분석기."""

    def __init__(self, config: AnalyzerConfig | None = None) -> None:
        self.config = config or AnalyzerConfig()

    # ── 공개 API ────────────────────────────────────────────────
    def analyze_ulaw(self, ulaw: bytes, sample_rate: int = 8000) -> VoiceProfile:
        """전화에서 오는 μ-law 바이트를 그대로 넣는다."""
        pcm = ulaw_to_pcm16_array(ulaw).astype(np.float32) / 32768.0
        return self.analyze(pcm, sample_rate=sample_rate)

    def analyze(self, samples: np.ndarray, sample_rate: int = 8000) -> VoiceProfile:
        """[-1, 1] float 파형을 분석한다. sample_rate 는 8000/16000 모두 지원."""
        cfg = self.config
        if sample_rate <= 0:
            raise ValueError("sample_rate must be positive")
        x = np.asarray(samples, dtype=np.float32).reshape(-1)
        if x.size == 0:
            return VoiceProfile(reason="오디오 없음")

        max_len = int(sample_rate * cfg.max_analyze_ms / 1000)
        analyzed_ms = 1000.0 * x.size / sample_rate
        if x.size > max_len:
            x = x[:max_len]
            analyzed_ms = cfg.max_analyze_ms

        frame = max(64, int(sample_rate * cfg.frame_ms / 1000))
        hop = max(32, int(sample_rate * cfg.hop_ms / 1000))
        if x.size < frame:
            return VoiceProfile(analyzed_ms=analyzed_ms, reason="버퍼가 프레임보다 짧음")

        frames = self._frames(x, frame, hop)
        frame_rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
        peak_rms = float(np.max(frame_rms))
        gate = max(cfg.min_rms, peak_rms * cfg.relative_rms)

        f0_values: list[float] = []
        for idx, fr in enumerate(frames):
            if frame_rms[idx] < gate:
                continue
            f0 = self._frame_f0(fr, sample_rate)
            if f0 is None:
                continue
            f0_values.append(f0)

        voiced_frames = len(f0_values)
        voiced_ms = voiced_frames * hop * 1000.0 / sample_rate

        if voiced_frames == 0:
            return VoiceProfile(
                analyzed_ms=analyzed_ms, reason="유성 구간 없음(무음 또는 잡음)"
            )

        f0_arr = self._drop_octave_outliers(np.array(f0_values, dtype=np.float64))
        if f0_arr.size == 0:
            return VoiceProfile(
                analyzed_ms=analyzed_ms, voiced_ms=voiced_ms, reason="피치 추정 실패"
            )
        f0_median = float(np.median(f0_arr))
        f0_stdev = float(np.std(f0_arr))

        gender, decided, reason, confidence_part = self._classify_gender(
            f0_median, voiced_ms
        )
        tone = self._classify_tone(
            frame_rms, gate, f0_median, f0_stdev, hop, sample_rate, voiced_ms, analyzed_ms
        )

        amount = min(1.0, voiced_ms / 600.0)
        confidence = round(amount * confidence_part, 3)
        if not decided:
            tone = "unknown" if voiced_ms < cfg.tone_min_voiced_ms else tone

        return VoiceProfile(
            gender=gender,
            tone=tone,
            f0_hz=f0_median,
            f0_stdev_hz=f0_stdev,
            voiced_ms=voiced_ms,
            analyzed_ms=analyzed_ms,
            voiced_frames=voiced_frames,
            confidence=confidence,
            decided=decided,
            reason=reason,
        )

    # ── 내부 ────────────────────────────────────────────────────
    @staticmethod
    def _frames(x: np.ndarray, frame: int, hop: int) -> np.ndarray:
        n = 1 + (x.size - frame) // hop
        idx = np.arange(frame)[None, :] + hop * np.arange(n)[:, None]
        return x[idx]

    def _frame_f0(self, frame: np.ndarray, sample_rate: int) -> float | None:
        """한 프레임의 F0 (Hz). 유성이 아니면 None."""
        cfg = self.config
        fr = frame.astype(np.float64)
        fr = fr - np.mean(fr)
        energy = float(np.dot(fr, fr))
        if energy <= 1e-9:
            return None

        n = fr.size
        win = np.hanning(n + 2)[1:-1]
        fr = fr * win

        fft_size = 1 << int(np.ceil(np.log2(2 * n)))
        spec = np.fft.rfft(fr, fft_size)
        ac = np.fft.irfft(spec * np.conj(spec), fft_size)[:n]
        if ac[0] <= 0:
            return None
        ac = ac / ac[0]

        min_lag = max(2, int(sample_rate / cfg.f0_max_hz))
        max_lag = min(n - 2, int(sample_rate / cfg.f0_min_hz))
        if max_lag <= min_lag:
            return None
        segment = ac[min_lag : max_lag + 1]
        if segment.size == 0:
            return None
        best_rel = int(np.argmax(segment))
        best_value = float(segment[best_rel])
        if best_value < cfg.voicing_threshold:
            return None

        # 옥타브 오류(2×주기 선택) 억제: 최대값의 85% 이상인 첫 국소 피크를 쓴다.
        chosen = best_rel
        for i in range(1, segment.size - 1):
            if segment[i] >= cfg.octave_tolerance * best_value:
                if segment[i] >= segment[i - 1] and segment[i] >= segment[i + 1]:
                    chosen = i
                    break

        lag = float(min_lag + chosen)
        # 포물선 보간으로 서브샘플 정밀도
        if 0 < chosen < segment.size - 1:
            y0, y1, y2 = segment[chosen - 1], segment[chosen], segment[chosen + 1]
            denom = y0 - 2 * y1 + y2
            if abs(denom) > 1e-9:
                lag += float(0.5 * (y0 - y2) / denom)
        if lag <= 0:
            return None
        f0 = sample_rate / lag
        if not (cfg.f0_min_hz * 0.8 <= f0 <= cfg.f0_max_hz * 1.2):
            return None
        return float(f0)

    def _drop_octave_outliers(self, f0: np.ndarray) -> np.ndarray:
        """중앙값에서 크게 벗어난 프레임(옥타브 점프)을 반복적으로 걷어낸다."""
        arr = f0
        for _ in range(3):
            if arr.size < 5:
                break
            med = float(np.median(arr))
            keep = (arr >= med * 0.72) & (arr <= med * 1.40)
            if keep.all():
                break
            arr = arr[keep]
        return arr

    def _classify_gender(
        self, f0_median: float, voiced_ms: float
    ) -> tuple[Gender, bool, str, float]:
        cfg = self.config
        if voiced_ms < cfg.gender_min_voiced_ms:
            return (
                "unknown",
                False,
                f"유성 구간 부족({voiced_ms:.0f}ms < {cfg.gender_min_voiced_ms:.0f}ms)",
                0.0,
            )
        if f0_median <= cfg.male_max_hz:
            distance = cfg.male_max_hz - f0_median
            return (
                "male",
                True,
                f"F0 {f0_median:.0f}Hz ≤ {cfg.male_max_hz:.0f}Hz",
                min(1.0, 0.55 + distance / 80.0),
            )
        if f0_median >= cfg.female_min_hz:
            distance = f0_median - cfg.female_min_hz
            return (
                "female",
                True,
                f"F0 {f0_median:.0f}Hz ≥ {cfg.female_min_hz:.0f}Hz",
                min(1.0, 0.55 + distance / 80.0),
            )
        return (
            "unknown",
            True,
            f"F0 {f0_median:.0f}Hz 가 중첩 구간"
            f"({cfg.male_max_hz:.0f}~{cfg.female_min_hz:.0f}Hz)",
            0.35,
        )

    def _classify_tone(
        self,
        frame_rms: np.ndarray,
        gate: float,
        f0_median: float,
        f0_stdev: float,
        hop: int,
        sample_rate: int,
        voiced_ms: float,
        analyzed_ms: float,
    ) -> Tone:
        """에너지 엔벨로프로 '차분/다급' 을 추정한다.

        - 음절 기점(무음→유성 교차) 빈도: 끊어 말하는 빠른 말투일수록 높다.
        - 음량 다이내믹(p90/p50): 크게 작게 흔들리면 다급한 편이다.
        - 피치 흔들림(F0 표준편차/중앙값): 목소리가 떨리면 다급한 편이다.
        """
        cfg = self.config
        if voiced_ms < cfg.tone_min_voiced_ms or frame_rms.size < 8:
            return "unknown"

        env = np.asarray(frame_rms, dtype=np.float64)
        voiced = env[env >= gate]
        if voiced.size < 4:
            return "unknown"

        seconds = max(analyzed_ms / 1000.0, 1e-6)
        above = env >= gate
        onsets = int(np.sum(above[1:] & ~above[:-1]))
        onset_rate = onsets / seconds

        p50 = float(np.percentile(voiced, 50)) or 1e-9
        dynamic = float(np.percentile(voiced, 90)) / p50
        jitter = f0_stdev / f0_median if f0_median > 0 else 0.0

        if (
            onset_rate >= cfg.urgent_onset_rate
            or dynamic >= cfg.urgent_dynamic
            or jitter >= cfg.urgent_pitch_jitter
        ):
            return "urgent"
        return "calm"
