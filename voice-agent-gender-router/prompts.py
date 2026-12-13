"""멘트·프롬프트·전환 안내 문구.

여기 있는 문장이 실제로 손님 귀에 들리는 말이 된다. 매장 상황에 맞게 자유롭게 고쳐 쓰되,
아래 두 가지는 지키는 것을 전제로 구성했다.

1. **성별 판별 결과는 손님에게 말하지 않는다.** 판별은 응대를 고르기 위한 내부 정보이고,
   "남성 고객님" 같은 표현은 담당자에게만 들려주는 whisper 에만 쓴다.
2. 확인되지 않은 가격·영업시간·재고를 지어내지 않는다. 모르면 "확인해서 안내" 로 넘긴다.
"""

from __future__ import annotations

from gender_analyzer import VoiceProfile

# ── 첫 인사(성별 × 톤) ──────────────────────────────────────────
# 톤이 '다급' 이면 인사 뒤 바로 용건을 묻고, '차분' 이면 한 박자 여유를 준다.
GREETINGS: dict[tuple[str, str], str] = {
    ("male", "calm"): (
        "네, {store}입니다. 예약 문의로 전화 주셨나요? "
        "편하게 말씀해 주시면 바로 확인해 드리겠습니다."
    ),
    ("male", "urgent"): "네, {store}입니다. 바쁘신데 연락 주셨네요. 바로 말씀해 주세요.",
    ("female", "calm"): (
        "네, {store}입니다. 어떤 도움 드릴까요? "
        "예약이나 코스 안내도 바로 도와드릴 수 있어요."
    ),
    ("female", "urgent"): "네, {store}입니다. 바로 도와드릴게요. 말씀해 주세요.",
    ("unknown", "calm"): "네, {store}입니다. 무엇을 도와드릴까요?",
    ("unknown", "urgent"): "네, {store}입니다. 말씀하세요.",
    ("male", "unknown"): "네, {store}입니다. 무엇을 도와드릴까요?",
    ("female", "unknown"): "네, {store}입니다. 무엇을 도와드릴까요?",
}

# 톤에 따른 말투 지침
TONE_STYLE: dict[str, str] = {
    "calm": "손님이 차분하다. 한 문장씩 짧게, 확인 질문을 곁들여 천천히 안내한다.",
    "urgent": "손님이 다급해 보인다. 인사 뒤 곧바로 용건을 묻고, 답은 결론부터 짧게 말한다.",
    "unknown": "톤은 판단하지 않았다. 짧고 또렷하게 안내한다.",
}

# ── 전환 사유 라벨 ────────────────────────────────────────────────
REASON_LABELS: dict[str, str] = {
    "booking": "예약 문의",
    "price": "가격·코스 문의",
    "location": "위치·주차 문의",
    "complaint": "불만·컴플레인",
    "owner_request": "담당자 연결 요청",
    "unknown_repeated": "여러 번 확인이 필요한 문의",
    "other": "일반 문의",
}

WHISPER_TEMPLATE = "{customer_label}, {reason}{josa} 연결합니다."


def _josa_ro(word: str) -> str:
    """받침에 따라 '로' / '으로' 를 고른다(한국어 조사)."""
    if not word:
        return "로"
    code = ord(word.strip()[-1]) - 0xAC00
    if 0 <= code <= 11171 and code % 28:  # 받침 있음
        return "으로"
    return "로"

# 직원 연결을 요청받았을 때 AI 가 먼저 말할 문장(이 문장이 전사에 잡히면 전환을 건다)
HANDOFF_LINE = "네, 담당자분께 바로 연결해 드리겠습니다. 잠시만 기다려 주세요."


def greeting_for(profile: VoiceProfile, store_name: str) -> str:
    key = (profile.gender, profile.tone)
    template = GREETINGS.get(key) or GREETINGS[("unknown", "calm")]
    return template.format(store=store_name)


def build_system_prompt(*, settings, profile: VoiceProfile) -> str:
    """성별·톤 판별 결과에 맞춰 세션 지침을 만든다(통화마다 새로 생성)."""

    greeting = greeting_for(profile, settings.store_name)
    tone_style = TONE_STYLE.get(profile.tone, TONE_STYLE["unknown"])

    facts: list[str] = [f"- 상호: {settings.store_name}"]
    if settings.store_hours:
        facts.append(f"- 영업시간: {settings.store_hours}")
    if settings.store_address:
        facts.append(f"- 주소: {settings.store_address}")
    if settings.store_parking:
        facts.append(f"- 주차: {settings.store_parking}")
    if settings.store_services:
        facts.append(f"- 취급 코스·서비스: {settings.store_services}")
    if settings.store_booking_note:
        facts.append(f"- 예약 규칙: {settings.store_booking_note}")
    facts_text = "\n".join(facts)

    return f"""당신은 {settings.store_name}의 1차 전화응대를 맡은 한국어 음성 비서입니다.
손님과 전화로만 대화합니다. 존댓말을 쓰고, 한 번에 두 문장을 넘기지 않습니다.

[매장 정보]
{facts_text}

[이번 통화의 응대 방식]
- 손님 응대 톤: {tone_style}
- 첫 마디는 반드시 다음 문장으로 시작하세요(그대로, 또는 조사만 자연스럽게):
  "{greeting}"
- 첫 마디 뒤에는 손님이 용건을 말할 때까지 기다립니다. 먼저 길게 설명하지 않습니다.

[업무]
- 예약: 희망 날짜·시간·코스·인원을 확인하고, 매장이 확인한 뒤 문자로 확정 안내드린다고 말합니다.
  스스로 예약을 확정했다고 말하지 않습니다.
- 위치·주차·영업시간: 위 매장 정보에 있는 내용만 답합니다.
- 가격·재고·가능 여부처럼 위에 없는 정보: "확인해서 안내드리겠습니다"라고 말하고 넘깁니다.
- 위에 없는 사실(가격, 할인, 다른 지점 안내 등)을 절대 지어내지 않습니다.

[담당자 연결]
- 손님이 "사장 바꿔줘", "대표님", "직원 연결", "사람이랑 통화할래" 등 담당자 연결을 요청하면,
  다른 말 덧붙이지 말고 정확히 이 문장을 말하세요:
  "{HANDOFF_LINE}"
- 같은 문의를 두 번 안내해도 손님이 납득하지 않거나 불만을 이야기하면, 같은 방식으로 담당자 연결을 안내합니다.
- 위 문장을 말한 뒤에는 아무 말도 하지 않습니다. 시스템이 전환을 겁니다.

[금지]
- 손님의 성별·목소리·나이를 추측해서 말하지 않습니다. "남성 고객님" 같은 표현은 손님에게 쓰지 않습니다.
- 통화를 녹음·분석한다는 사실을 먼저 꺼내지 않습니다(손님이 물으면 매장 안내를 위해 통화 내용을
  정리한다고만 답합니다).
"""


def build_whisper(profile: VoiceProfile, reason_key: str) -> str:
    """담당자에게만 들려줄 브리핑. 예: “남성 고객님(차분한 톤), 예약 문의로 연결합니다.”"""
    reason = REASON_LABELS.get(reason_key, REASON_LABELS["other"])
    return WHISPER_TEMPLATE.format(
        customer_label=profile.customer_label, reason=reason, josa=_josa_ro(reason)
    )
