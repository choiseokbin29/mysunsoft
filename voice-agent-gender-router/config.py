"""환경설정 로딩·검증.

`.env`(또는 실제 환경변수)에서 읽는다. 값이 없으면 **추측해서 채우지 않고** 무엇이
빠졌는지 한국어로 알려준다. 비밀값(API 키)은 코드·리포지토리에 넣지 않는다.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

try:  # .env 는 선택 사항 (없으면 실제 환경변수만 사용)
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv 미설치 환경
    def load_dotenv(*_args: object, **_kwargs: object) -> bool:  # type: ignore[misc]
        return False


_TRUE = {"1", "true", "yes", "y", "on", "켜기"}

DEFAULT_TRANSFER_FAILURE_MESSAGE = (
    "죄송합니다. 지금 담당자 연결이 어렵습니다. 잠시 후 다시 전화 주시면 바로 도와드리겠습니다."
)
DEFAULT_TRANSCRIPTION_PROMPT = "예약, 코스, 빈 방, 사장님, 직원 연결, 재방문"


def _env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _env_any(*names: str, default: str | None = None) -> str | None:
    for name in names:
        value = _env(name)
        if value:
            return value
    return default


def _env_bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    return raw.lower() in _TRUE


def _env_int(name: str, default: int) -> int:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return int(float(raw))
    except ValueError as exc:
        raise ConfigError(f"{name} 는 숫자여야 합니다 (받은 값: {raw!r})") from exc


def _env_float(name: str, default: float) -> float:
    raw = _env(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 는 숫자여야 합니다 (받은 값: {raw!r})") from exc


def normalize_phone(raw: str | None) -> str | None:
    """'010-1234-5678' → '01012345678'. 전환 대상 번호 형식을 맞춘다."""
    if not raw:
        return None
    plus = raw.strip().startswith("+")
    digits = re.sub(r"[^0-9]", "", raw)
    if not digits:
        return None
    return ("+" + digits) if plus else digits


class ConfigError(RuntimeError):
    """설정 누락·형식 오류."""


@dataclass(frozen=True)
class Settings:
    # ── 한국AI통신 (Voice Agent SDK) ─────────────────────────────
    api_key: str
    account_id: str
    from_number: str
    base_url: str | None = None

    # ── 음성 모델 (SDK 가 직접 호출) ────────────────────────────
    openai_api_key: str = ""
    openai_model: str = "gpt-realtime-2"
    voice_male: str = "ash"
    voice_female: str = "coral"
    voice_default: str = "marin"
    transcription_prompt: str = DEFAULT_TRANSCRIPTION_PROMPT

    # ── 매장 안내 ──────────────────────────────────────────────
    store_name: str = "우리 매장"
    store_hours: str = ""
    store_address: str = ""
    store_parking: str = ""
    store_services: str = ""
    store_booking_note: str = ""

    # ── 호 전환 ────────────────────────────────────────────────
    owner_phone_default: str | None = None
    owner_phone_male_support: str | None = None
    owner_phone_female_support: str | None = None
    transfer_after: str = "terminate"
    transfer_hold_media: str = "ringback"
    transfer_timeout_s: int = 25
    transfer_failure_message: str = DEFAULT_TRANSFER_FAILURE_MESSAGE

    # ── 첫 발화 분석 ───────────────────────────────────────────
    analyze_max_wait_ms: int = 1800
    analyze_tone_patience_ms: int = 900
    analyze_min_voiced_ms: int = 250
    male_max_hz: float = 165.0
    female_min_hz: float = 175.0
    pickup_tone: bool = True
    pickup_tone_delay_ms: int = 200

    # ── 전환 판단 ──────────────────────────────────────────────
    escalate_max_turns: int = 3
    escalate_ack_wait_s: float = 4.0

    # ── 기타 ───────────────────────────────────────────────────
    recording: bool = False
    recording_dir: str = "./recordings"
    log_level: str = "INFO"
    extras: dict[str, str] = field(default_factory=dict)

    # ── 파생 값 ────────────────────────────────────────────────
    def voice_for(self, gender: str) -> str:
        if gender == "male":
            return self.voice_male
        if gender == "female":
            return self.voice_female
        return self.voice_default

    def transfer_number_for(self, gender: str) -> str | None:
        """성별에 따라 담당자 번호를 고른다. 비어 있으면 기본 번호로 내려간다."""
        by_gender = {
            "male": self.owner_phone_male_support,
            "female": self.owner_phone_female_support,
        }.get(gender)
        return by_gender or self.owner_phone_default

    def masked(self, value: str | None) -> str:
        if not value:
            return "(없음)"
        if len(value) <= 6:
            return value[:2] + "***"
        return value[:5] + "…" + value[-2:]


def load_settings(env_file: str | Path | None = None, *, require_keys: bool = True) -> Settings:
    """`.env` 를 읽어 Settings 를 만든다.

    require_keys=False 는 `--check` 나 단위 테스트처럼 실제 연결 없이 형식만 볼 때 쓴다.
    """
    if env_file:
        load_dotenv(str(env_file), override=False)
    else:
        # 프로젝트 폴더의 .env (없으면 조용히 넘어간다)
        candidate = Path(__file__).resolve().parent / ".env"
        if candidate.exists():
            load_dotenv(str(candidate), override=False)
        else:
            load_dotenv(override=False)

    # SDK 는 CLAWOPS_* 를 읽지만, 우리 쪽 이름 우선순위를 명확히 한다.
    api_key = _env_any("KAT_API_KEY", "CLAWOPS_API_KEY")
    account_id = _env_any("KAT_ACCOUNT_ID", "CLAWOPS_ACCOUNT_ID")
    from_number = _env_any("AGENT_PHONE_NUMBER", "FROM_NUMBER")
    base_url = _env("KAT_BASE_URL", "https://api.koreaaitel.com")

    missing: list[str] = []
    if not api_key:
        missing.append("CLAWOPS_API_KEY (또는 KAT_API_KEY)")
    if not account_id:
        missing.append("CLAWOPS_ACCOUNT_ID (또는 KAT_ACCOUNT_ID)")
    if not from_number:
        missing.append("AGENT_PHONE_NUMBER (예: 07052370744)")
    openai_api_key = _env("OPENAI_API_KEY", "")
    if not openai_api_key:
        # SDK 세션(OpenAIRealtime)이 직접 OpenAI 를 호출하므로 필요하다.
        missing.append("OPENAI_API_KEY")
    if missing and require_keys:
        raise ConfigError(
            "다음 설정이 비어 있습니다: " + ", ".join(missing) + "\n"
            "→ 프로젝트 폴더의 .env.example 을 복사해 .env 로 만들고 값을 채우세요."
        )

    transfer_after = (_env("TRANSFER_AFTER", "terminate") or "terminate").lower()
    if transfer_after not in {"terminate", "return"}:
        raise ConfigError("TRANSFER_AFTER 는 terminate 또는 return 이어야 합니다")
    hold_media = (_env("TRANSFER_HOLD_MEDIA", "ringback") or "ringback").lower()
    if hold_media not in {"ringback", "default"}:
        raise ConfigError("TRANSFER_HOLD_MEDIA 는 ringback 또는 default 여야 합니다")

    settings = Settings(
        api_key=api_key or "",
        account_id=account_id or "",
        from_number=normalize_phone(from_number) or "",
        base_url=base_url,
        openai_api_key=openai_api_key,
        openai_model=_env("OPENAI_REALTIME_MODEL", "gpt-realtime-2") or "gpt-realtime-2",
        voice_male=_env("VOICE_MALE", "ash") or "ash",
        voice_female=_env("VOICE_FEMALE", "coral") or "coral",
        voice_default=_env("VOICE_DEFAULT", "marin") or "marin",
        transcription_prompt=_env("TRANSCRIPTION_PROMPT", DEFAULT_TRANSCRIPTION_PROMPT)
        or DEFAULT_TRANSCRIPTION_PROMPT,
        store_name=_env("STORE_NAME", "우리 매장") or "우리 매장",
        store_hours=_env("STORE_HOURS", "") or "",
        store_address=_env("STORE_ADDRESS", "") or "",
        store_parking=_env("STORE_PARKING", "") or "",
        store_services=_env("STORE_SERVICES", "") or "",
        store_booking_note=_env("STORE_BOOKING_NOTE", "") or "",
        owner_phone_default=normalize_phone(_env("OWNER_PHONE_DEFAULT")),
        owner_phone_male_support=normalize_phone(_env("OWNER_PHONE_MALE_SUPPORT")),
        owner_phone_female_support=normalize_phone(_env("OWNER_PHONE_FEMALE_SUPPORT")),
        transfer_after=transfer_after,
        transfer_hold_media=hold_media,
        transfer_timeout_s=_env_int("TRANSFER_TIMEOUT_S", 25),
        transfer_failure_message=_env("TRANSFER_FAILURE_MESSAGE", "")
        or DEFAULT_TRANSFER_FAILURE_MESSAGE,
        analyze_max_wait_ms=_env_int("ANALYZE_MAX_WAIT_MS", 1800),
        analyze_tone_patience_ms=_env_int("ANALYZE_TONE_PATIENCE_MS", 900),
        analyze_min_voiced_ms=_env_int("ANALYZE_MIN_VOICED_MS", 250),
        male_max_hz=_env_float("MALE_MAX_HZ", 165.0),
        female_min_hz=_env_float("FEMALE_MIN_HZ", 175.0),
        pickup_tone=_env_bool("PICKUP_TONE", True),
        pickup_tone_delay_ms=_env_int("PICKUP_TONE_DELAY_MS", 200),
        escalate_max_turns=_env_int("ESCALATE_MAX_TURNS", 3),
        escalate_ack_wait_s=_env_float("ESCALATE_ACK_WAIT_S", 4.0),
        recording=_env_bool("RECORDING", False),
        recording_dir=_env("RECORDING_DIR", "./recordings") or "./recordings",
        log_level=(_env("LOG_LEVEL", "INFO") or "INFO").upper(),
    )
    if settings.female_min_hz <= settings.male_max_hz:
        raise ConfigError("FEMALE_MIN_HZ 는 MALE_MAX_HZ 보다 커야 합니다")
    if settings.analyze_max_wait_ms < 400:
        raise ConfigError("ANALYZE_MAX_WAIT_MS 는 400 이상이어야 합니다")
    return settings


def describe(settings: Settings) -> str:
    """`python server.py --check` 출력용 요약 (비밀값은 가린다)."""
    lines = [
        "── 한국AI통신 ─────────────────────────────",
        f"  Account ID     : {settings.account_id or '(없음)'}",
        f"  API Key        : {settings.masked(settings.api_key)}",
        f"  수신 번호(070) : {settings.from_number or '(없음)'}",
        f"  Base URL       : {settings.base_url}",
        "── 음성 모델 ──────────────────────────────",
        f"  OpenAI Key     : {settings.masked(settings.openai_api_key)}",
        f"  모델           : {settings.openai_model}",
        f"  음성(남/여/기본): {settings.voice_male} / {settings.voice_female} / {settings.voice_default}",
        "── 매장 ───────────────────────────────────",
        f"  상호           : {settings.store_name}",
        f"  영업시간       : {settings.store_hours or '(미입력)'}",
        f"  주소           : {settings.store_address or '(미입력)'}",
        "── 호 전환 ────────────────────────────────",
        f"  기본 담당자    : {settings.owner_phone_default or '(없음)'}",
        f"  남성 고객 담당 : {settings.owner_phone_male_support or '(기본으로 대체)'}",
        f"  여성 고객 담당 : {settings.owner_phone_female_support or '(기본으로 대체)'}",
        f"  방식/후처리    : warm / {settings.transfer_after}",
        "── 첫 발화 분석 ───────────────────────────",
        f"  최대 대기      : {settings.analyze_max_wait_ms}ms",
        f"  톤 대기 상한   : {settings.analyze_tone_patience_ms}ms",
        f"  최소 유성 구간 : {settings.analyze_min_voiced_ms}ms",
        f"  성별 경계      : 남 ≤{settings.male_max_hz:.0f}Hz / 여 ≥{settings.female_min_hz:.0f}Hz",
        f"  연결음         : {'켜짐' if settings.pickup_tone else '꺼짐'}",
        "───────────────────────────────────────────",
    ]
    return "\n".join(lines)
