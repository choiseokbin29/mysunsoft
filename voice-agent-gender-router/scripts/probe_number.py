#!/usr/bin/env python3
"""계정의 070 번호와 착신 라우팅을 **읽기만** 해서 보여준다.

    python scripts/probe_number.py

- 전화를 받는 주체(routingType)가 무엇인지, 지금 매니지드 에이전트가 물려 있는지 확인한다.
- 이 스크립트는 아무것도 바꾸지 않는다(조회 API 만 호출).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from koreaaitel import KAT  # noqa: E402

from config import ConfigError, load_settings  # noqa: E402


def main() -> int:
    try:
        settings = load_settings(require_keys=True)
    except ConfigError as exc:
        print(f"[설정 오류] {exc}", file=sys.stderr)
        return 2

    client = KAT(
        api_key=settings.api_key,
        account_id=settings.account_id,
        base_url=settings.base_url,
    )
    try:
        numbers = client.numbers.list()
    except Exception as exc:  # 네트워크·인증 오류를 그대로 보여준다
        print(f"[조회 실패] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    if not numbers:
        print("이 계정에 발급된 번호가 없습니다.")
        return 0

    print(f"계정 {settings.account_id} 의 번호 {len(numbers)}개\n")
    for item in numbers:
        mark = " ← 이 서버가 받을 번호" if item.number == settings.from_number else ""
        print(f"• {item.number}{mark}")
        print(f"    routingType : {item.routing_type}")
        if item.agent_id:
            print(f"    agentId     : {item.agent_id}  (매니지드 에이전트가 착신)")
        if item.webhook_url:
            print(f"    webhookUrl  : {item.webhook_url}")
        if item.stream_url:
            print(f"    streamUrl   : {item.stream_url}")
        if item.forward_to:
            print(f"    forwardTo   : {item.forward_to}")
        print(f"    statusCallback: {item.status_callback or '(없음)'}")

    target = next((n for n in numbers if n.number == settings.from_number), None)
    print()
    if target is None:
        print(
            f"⚠️  AGENT_PHONE_NUMBER({settings.from_number}) 가 이 계정 번호 목록에 없습니다.\n"
            "    번호를 다시 확인하세요."
        )
        return 0

    if target.agent_id:
        print(
            "ℹ️  이 번호에는 매니지드(대시보드) 에이전트가 연결돼 있습니다.\n"
            "    이 프로젝트(SDK 자체 호스팅)가 받게 하려면 그 연결을 정리해야 할 수 있습니다.\n"
            "    SDK 문서(https://koreaaitel.com/docs/sdk/python/agent/quickstart)는 `KATAgent(from_=번호)`\n"
            "    + `serve()` 만으로 그 번호의 수신 통화를 처리한다고 안내합니다.\n"
            "    두 방식이 같은 번호에 겹치면 어느 쪽이 받는지는 문서에 명시돼 있지 않으므로,\n"
            "    실제 전환 전에 짧게 시험 발신해 확인하고, 필요하면 대시보드에서 매니지드 에이전트\n"
            "    연결을 해제하거나 고객센터(1866-3039)에 문의하세요."
        )
    else:
        print("✅ 매니지드 에이전트 연결은 없습니다. `python server.py` 를 켜면 이 번호로 수신합니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
