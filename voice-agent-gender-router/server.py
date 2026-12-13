#!/usr/bin/env python3
"""매장 1차 전화응대 서버 (한국AI통신 Voice Agent SDK).

    전화 수신
      → 첫 마디("여보세요")를 듣고 성별·톤 판별          (gender_session.py / gender_analyzer.py)
      → 판별 결과에 맞는 인사·지침·AI 음성으로 응대       (prompts.py)
      → 담당자 요청 / 해결 안 되는 문의 → warm transfer   (escalation.py)
        · 담당자 귀에만 whisper: "남성 고객님(차분한 톤), 예약 문의로 연결합니다"
        · 성별별 담당자 번호가 설정돼 있으면 그 번호로

실행:
    python server.py            # 수신 대기 (Ctrl+C 로 종료)
    python server.py --check    # .env 설정만 검사하고 종료 (연결하지 않음)
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from typing import Any

from koreaaitel.agent import BuiltinTool, KATAgent
from koreaaitel.agent.pipeline import OpenAIRealtime

import prompts
from config import ConfigError, Settings, describe, load_settings
from escalation import EscalationManager, TransferPolicy
from gender_analyzer import AnalyzerConfig, GenderToneAnalyzer, VoiceProfile
from gender_session import GenderAwareSession

log = logging.getLogger("gender_router")


def _setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s | %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )
    # SDK 내부 로그는 조금 시끄러우니 한 단계 낮춘다.
    logging.getLogger("koreaaitel.agent").setLevel(
        max(logging.DEBUG, getattr(logging, level, logging.INFO))
    )


def make_session_factory(settings: Settings) -> Any:
    """통화마다 새 `GenderAwareSession` 을 만드는 팩토리를 돌려준다.

    `session=` 대신 `session_factory=` 를 쓰는 이유: SDK 는 `session=` 객체를 모든 통화가
    공유하므로 동시 통화 1건까지만 안전하다. 매장 전화는 동시에 올 수 있다(Trial 2회선).
    """
    analyzer = GenderToneAnalyzer(
        AnalyzerConfig(
            male_max_hz=settings.male_max_hz,
            female_min_hz=settings.female_min_hz,
            gender_min_voiced_ms=float(settings.analyze_min_voiced_ms),
        )
    )

    def inner_factory(profile: VoiceProfile) -> OpenAIRealtime:
        """판별이 끝난 뒤에야 실제 음성 세션을 만든다(지침·음성을 성별·톤으로 고정)."""
        return OpenAIRealtime(
            api_key=settings.openai_api_key or None,
            system_prompt=prompts.build_system_prompt(settings=settings, profile=profile),
            voice=settings.voice_for(profile.gender),
            model=settings.openai_model,
            language="ko",
            greeting=True,
            transcription_prompt=settings.transcription_prompt,
        )

    async def on_profile(call: Any, profile: VoiceProfile) -> None:
        log.info(
            "[%s] %s → 멘트 '%s…'",
            getattr(call, "call_id", "?"),
            profile.customer_label,
            prompts.greeting_for(profile, settings.store_name)[:24],
        )

    def factory() -> GenderAwareSession:
        return GenderAwareSession(
            inner_factory=inner_factory,
            analyzer=analyzer,
            max_wait_ms=settings.analyze_max_wait_ms,
            tone_patience_ms=settings.analyze_tone_patience_ms,
            pickup_tone=settings.pickup_tone,
            pickup_tone_delay_ms=settings.pickup_tone_delay_ms,
            on_profile=on_profile,
        )

    return factory


def build_agent(settings: Settings) -> tuple[KATAgent, EscalationManager]:
    """설정으로 SDK 에이전트를 조립한다 (네트워크 연결은 `serve()` 가 한다)."""
    escalation = EscalationManager(TransferPolicy.from_settings(settings))

    agent = KATAgent(
        api_key=settings.api_key,
        account_id=settings.account_id,
        base_url=settings.base_url,
        from_=settings.from_number,
        session_factory=make_session_factory(settings),
        # 모델이 임의 번호로 전환하지 못하게 내장 transfer_call 은 넣지 않는다.
        # 전환은 escalation.py 가 성별·사유를 보고 건다.
        builtin_tools=[BuiltinTool.HANG_UP, BuiltinTool.COLLECT_DTMF, BuiltinTool.SEND_DTMF],
        # 첫 발화를 기다렸다가 세션을 만들므로 SDK prewarm 은 쓰지 않는다.
        prewarm_enabled=False,
        recording=settings.recording,
        recording_path=settings.recording_dir,
        rx_gain=1.0,
        tx_gain=1.0,
    )

    @agent.on("call_start")
    async def on_call_start(call: Any) -> None:
        suffix = getattr(call, "forwarded_from", None)
        log.info(
            "[%s] 통화 시작 — %s → %s%s",
            call.call_id,
            getattr(call, "from_number", "?"),
            getattr(call, "to_number", "?"),
            f" (착신전환 원번호 {suffix})" if suffix else "",
        )

    @agent.on("call_end")
    async def on_call_end(call: Any) -> None:
        state = escalation.state(call)
        log.info(
            "[%s] 통화 종료 — %.1f초, %s, 턴 %d, 전환 %s %s",
            call.call_id,
            getattr(call, "duration", 0.0) or 0.0,
            call.ended_status or call.status,
            state.turns,
            "완료" if state.transferred else "없음",
            state.transfer_result or "",
        )
        escalation.forget(call)

    @agent.on("call_failed")
    async def on_call_failed(call: Any, reason: str) -> None:
        log.warning("[%s] 통화 연결 실패 — %s", getattr(call, "call_id", "?"), reason)
        escalation.forget(call)

    @agent.on("transcript")
    async def on_transcript(call: Any, role: str, text: str) -> None:
        log.info("[%s] %s: %s", getattr(call, "call_id", "?"), role, text)
        try:
            await escalation.handle_transcript(call, role, text)
        except Exception:
            log.exception("전환 판단 처리 실패(통화는 계속)")

    @agent.on("dtmf")
    async def on_dtmf(call: Any, digit: str) -> None:
        log.info("[%s] DTMF %s", getattr(call, "call_id", "?"), digit)

    return agent, escalation


def _warn_config(settings: Settings) -> list[str]:
    warnings: list[str] = []
    if not settings.owner_phone_default and not (
        settings.owner_phone_male_support or settings.owner_phone_female_support
    ):
        warnings.append(
            "담당자 번호가 하나도 없습니다 → '사장 바꿔줘' 요청이 와도 전환하지 못합니다. "
            "OWNER_PHONE_DEFAULT 를 .env 에 넣으세요."
        )
    if not settings.store_hours and not settings.store_address:
        warnings.append("STORE_HOURS / STORE_ADDRESS 가 비어 있습니다 → AI 가 영업시간·위치를 안내할 수 없습니다.")
    return warnings


async def _serve(settings: Settings) -> None:
    agent, _ = build_agent(settings)
    log.info("수신 대기 — 번호 %s (Ctrl+C 로 종료)", settings.from_number)
    await agent.serve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="한국AI통신 Voice Agent — 성별·톤 판별 매장 응대 서버")
    parser.add_argument("--check", action="store_true", help="설정만 검사하고 종료")
    parser.add_argument("--env-file", default=None, help="사용할 .env 경로 (기본: 프로젝트 폴더의 .env)")
    args = parser.parse_args(argv)

    try:
        settings = load_settings(args.env_file, require_keys=True)
    except ConfigError as exc:
        print(f"[설정 오류] {exc}", file=sys.stderr)
        return 2

    _setup_logging(settings.log_level)
    print(describe(settings))
    for warning in _warn_config(settings):
        print(f"⚠️  {warning}")

    if args.check:
        print("✅ 설정 형식 검사 통과 (실제 연결은 하지 않았습니다)")
        return 0

    try:
        asyncio.run(_serve(settings))
    except KeyboardInterrupt:
        log.info("종료합니다")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
