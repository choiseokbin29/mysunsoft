"""담당자 연결(호 전환) 판단과 실행.

전환은 **AI 가 스스로 번호를 고르지 않는다.** 모델이 임의 번호로 걸지 않도록 SDK 내장
`transfer_call` 도구는 끄고(`server.py`), 이 모듈이 전사(transcript)를 보고 판단해서
`call.transfer(...)` 를 호출한다. 이렇게 해야
- 성별에 따라 다른 담당자 번호로 라우팅하고,
- whisper 에 "남성 고객님(차분한 톤), 예약 문의로 연결합니다" 같은 브리핑을 싣고,
- 한 통화에서 두 번 전환하지 않는다
는 규칙을 코드로 보장할 수 있다.

전환 시점
---------
Warm transfer 는 담당자가 받은 뒤 whisper 를 들으므로, 손님에게 "잠시만 기다려 주세요" 를
먼저 들려주고 넘기는 편이 자연스럽다. 그래서 손님이 담당자를 요청하면
1) 시스템 지침에 따라 AI 가 안내 문장(`prompts.HANDOFF_LINE`)을 말하고,
2) 그 문장이 전사에 잡히면 전환을 건다(최대 `ack_wait_s` 까지 기다린 뒤 그냥 건다).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Any

from gender_analyzer import VoiceProfile
from gender_session import METADATA_KEY
from prompts import REASON_LABELS, build_whisper

log = logging.getLogger("gender_router.escalation")

# 담당자 호출 표현: 지칭 + 요청 동사가 함께 있어야 인정한다("사장님이 뭐라고 하셨어요?" 같은
# 일반 대화를 전환으로 오인하지 않기 위해서)
OWNER_WORDS = ("사장", "대표", "원장", "실장", "점장", "직원", "매니저", "담당자")
REQUEST_WORDS = ("바꿔", "바꾸", "연결", "통화", "받아", "불러", "있으", "계세", "직접")
DIRECT_PHRASES = ("사람이랑", "사람 바꿔", "사람과", "사람 연결")

INTENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "complaint": ("환불", "불만", "항의", "짜증", "화나", "실망", "이상해", "이상한", "말이 안", "그게 아니"),
    "price": ("가격", "얼마", "금액", "비용", "할인", "가격표", "요금"),
    "booking": ("예약", "몇 시", "자리", "방", "코스", "가능", "잡아", "예약하"),
    "location": ("위치", "주소", "어디", "주차", "찾아", "오시는", "지하철", "버스"),
}

FRUSTRATION_WORDS = (
    "안 되", "안 돼", "안됩", "안된", "못해", "못 하", "그게 아니", "계속", "몇 번",
    "답답", "화가", "짜증", "실망", "불만", "항의", "이상해", "이상한", "모르잖", "말이 안",
)

# AI 가 확답을 못 준 턴을 표시하는 표현(“확인해서 안내드리겠습니다” 등)
UNCERTAIN_WORDS = ("확인해서", "확인 후", "어렵", "모르", "불가", "없습니다", "힘들")

# AI 가 담당자 연결을 알리는 문장에 반드시 들어가는 표지
ACK_MARKERS = ("연결", "기다려")

STATE_KEY = "escalation"


@dataclass
class TransferPolicy:
    """전환 규칙. `.env` 값에서 만들어지지만 테스트에서는 직접 만든다."""

    number_default: str | None = None
    number_male: str | None = None
    number_female: str | None = None
    mode: str = "warm"
    after_transfer: str = "terminate"
    hold_media: str = "ringback"
    timeout_s: int = 25
    failure_message: str | None = None
    ack_wait_s: float = 4.0
    max_unresolved: int = 3

    def number_for(self, gender: str) -> str | None:
        if gender == "male":
            return self.number_male or self.number_default
        if gender == "female":
            return self.number_female or self.number_default
        return self.number_default

    @classmethod
    def from_settings(cls, settings: Any) -> "TransferPolicy":
        return cls(
            number_default=settings.owner_phone_default,
            number_male=settings.owner_phone_male_support,
            number_female=settings.owner_phone_female_support,
            mode="warm",
            after_transfer=settings.transfer_after,
            hold_media=settings.transfer_hold_media,
            timeout_s=settings.transfer_timeout_s,
            failure_message=settings.transfer_failure_message,
            ack_wait_s=settings.escalate_ack_wait_s,
            max_unresolved=settings.escalate_max_turns,
        )


@dataclass
class CallEscalationState:
    turns: int = 0
    unresolved: int = 0
    reason: str = "other"
    last_intent: str | None = None
    pending: bool = False
    transferred: bool = False
    ack_seen: bool = False
    last_assistant_uncertain: bool = False
    transfer_result: dict[str, Any] | None = None
    transfer_task: asyncio.Task[Any] | None = field(default=None, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "turns": self.turns,
            "unresolved": self.unresolved,
            "reason": self.reason,
            "lastIntent": self.last_intent,
            "transferred": self.transferred,
            "ackSeen": self.ack_seen,
            "transferResult": self.transfer_result,
        }


class EscalationManager:
    def __init__(self, policy: TransferPolicy) -> None:
        self.policy = policy
        self._states: dict[str, CallEscalationState] = {}

    # ── 공개 API ────────────────────────────────────────────────
    def state(self, call: Any) -> CallEscalationState:
        key = getattr(call, "call_id", "") or str(id(call))
        st = self._states.get(key)
        if st is None:
            st = CallEscalationState()
            self._states[key] = st
        return st

    def forget(self, call: Any) -> None:
        key = getattr(call, "call_id", "") or str(id(call))
        st = self._states.pop(key, None)
        if st and st.transfer_task and not st.transfer_task.done():
            st.transfer_task.cancel()

    async def handle_transcript(self, call: Any, role: str, text: str) -> None:
        """`@agent.on("transcript")` 에 그대로 연결한다."""
        if not text:
            return
        st = self.state(call)
        stripped = text.strip()

        if role != "user":
            # AI 가 담당자 연결을 알리는 문장을 말했으면 그때 넘긴다.
            if st.pending and any(marker in stripped for marker in ACK_MARKERS):
                st.ack_seen = True
                await self._fire(call, st)
                return
            # "확인해서 안내드리겠습니다" 처럼 확답을 못 준 턴을 기억해 둔다.
            st.last_assistant_uncertain = any(
                word in stripped for word in UNCERTAIN_WORDS
            )
            return

        previous_intent = st.last_intent
        st.turns += 1
        intent = self._detect_intent(stripped)
        if intent:
            st.last_intent = intent
            st.reason = intent
        if REASON_LABELS.get(st.reason) is None:
            st.reason = "other"

        explicit = self._is_owner_request(stripped)
        if explicit:
            st.reason = "owner_request"

        frustrated = any(word in stripped for word in FRUSTRATION_WORDS)
        # 같은 용건을 다시 꺼냈는데 직전 AI 답변이 확답이 아니었다 = 해결되지 않은 턴
        reask_unresolved = (
            intent is not None
            and intent == previous_intent
            and st.last_assistant_uncertain
        )
        st.last_assistant_uncertain = False
        if frustrated or reask_unresolved:
            st.unresolved += 1

        if explicit:
            log.info("[%s] 담당자 연결 요청 감지 — %r", getattr(call, "call_id", "?"), stripped[:60])
            await self.begin_handoff(call, "owner_request")
            return

        if st.unresolved >= self.policy.max_unresolved:
            reason = "complaint" if st.reason == "complaint" else "unknown_repeated"
            log.info(
                "[%s] 해결되지 않은 발화 %d회 누적 — 담당자 연결(%s)",
                getattr(call, "call_id", "?"),
                st.unresolved,
                reason,
            )
            await self.begin_handoff(call, reason)

    async def begin_handoff(self, call: Any, reason_key: str) -> None:
        st = self.state(call)
        if st.transferred or st.pending:
            return
        st.pending = True
        st.reason = reason_key
        st.transfer_task = asyncio.ensure_future(self._fire_after_ack(call, st))

    async def transfer_now(self, call: Any, reason_key: str = "owner_request") -> None:
        """전환을 바로 건다(테스트·수동 호출용)."""
        st = self.state(call)
        st.reason = reason_key
        await self._fire(call, st)

    # ── 내부 ────────────────────────────────────────────────────
    @staticmethod
    def _is_owner_request(text: str) -> bool:
        if any(phrase in text for phrase in DIRECT_PHRASES):
            return True
        has_owner = any(word in text for word in OWNER_WORDS)
        has_request = any(word in text for word in REQUEST_WORDS)
        return has_owner and has_request

    @staticmethod
    def _detect_intent(text: str) -> str | None:
        for intent, keywords in INTENT_KEYWORDS.items():
            if any(word in text for word in keywords):
                return intent
        return None

    async def _fire_after_ack(self, call: Any, st: CallEscalationState) -> None:
        try:
            await asyncio.sleep(self.policy.ack_wait_s)
        except asyncio.CancelledError:
            raise
        if st.transferred:
            return
        log.info("[%s] 연결 안내 문장을 못 들어 %s초 뒤 바로 전환", getattr(call, "call_id", "?"), self.policy.ack_wait_s)
        await self._fire(call, st)

    async def _fire(self, call: Any, st: CallEscalationState) -> None:
        if st.transferred:
            return
        st.pending = False
        st.transferred = True
        # 자기 자신(ack 대기 태스크)을 취소하면 이어지는 await 에서 CancelledError 가 떠
        # 전환이 취소된다. 현재 태스크는 건드리지 않는다.
        current = asyncio.current_task()
        if (
            st.transfer_task is not None
            and st.transfer_task is not current
            and not st.transfer_task.done()
        ):
            st.transfer_task.cancel()

        profile = self._profile_of(call)
        target = self.policy.number_for(profile.gender)
        whisper = build_whisper(profile, st.reason)

        metadata = getattr(call, "metadata", None)
        if isinstance(metadata, dict):
            metadata[STATE_KEY] = st.to_dict()

        if not target:
            log.error(
                "[%s] 전환 대상 번호가 없습니다 — OWNER_PHONE_DEFAULT(또는 성별별 번호)를 .env 에 넣으세요. "
                "AI 가 안내만 하고 통화가 이어집니다.",
                getattr(call, "call_id", "?"),
            )
            st.transferred = False
            return

        log.info(
            "[%s] warm transfer → %s / whisper=%r",
            getattr(call, "call_id", "?"),
            target,
            whisper,
        )
        try:
            result = await call.transfer(
                target,
                mode=self.policy.mode,
                after_transfer=self.policy.after_transfer,
                hold_media=self.policy.hold_media,
                whisper=whisper,
                timeout=self.policy.timeout_s,
                failure_message=self.policy.failure_message,
            )
        except Exception:
            log.exception("[%s] 호 전환 실패", getattr(call, "call_id", "?"))
            st.transferred = False
            st.transfer_result = {"status": "exception"}
            return

        st.transfer_result = result if isinstance(result, dict) else {"status": str(result)}
        if isinstance(metadata, dict):
            metadata[STATE_KEY] = st.to_dict()
        log.info("[%s] 호 전환 접수 — %s", getattr(call, "call_id", "?"), st.transfer_result)

    @staticmethod
    def _profile_of(call: Any) -> VoiceProfile:
        metadata = getattr(call, "metadata", None)
        if isinstance(metadata, dict):
            profile = metadata.get(METADATA_KEY)
            if isinstance(profile, VoiceProfile):
                return profile
            if isinstance(profile, dict):
                return VoiceProfile(
                    gender=profile.get("gender", "unknown"),  # type: ignore[arg-type]
                    tone=profile.get("tone", "unknown"),  # type: ignore[arg-type]
                    f0_hz=profile.get("f0_hz"),
                    confidence=float(profile.get("confidence") or 0.0),
                    decided=bool(profile.get("decided")),
                    reason=str(profile.get("reason") or ""),
                )
        return VoiceProfile(reason="판별 결과 없음")
