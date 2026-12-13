"""설정 로딩/검증 테스트 (.env 없이 환경변수만으로)."""

from __future__ import annotations

import os
import pathlib
import sys
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import ConfigError, describe, load_settings, normalize_phone  # noqa: E402

BASE_ENV = {
    "CLAWOPS_API_KEY": "dummy-test-api-key",
    "CLAWOPS_ACCOUNT_ID": "ACxxxxxxxxxxxxxxxx",
    "AGENT_PHONE_NUMBER": "070-5237-0744",
    "OPENAI_API_KEY": "dummy-openai-key",
    "STORE_NAME": "테스트 매장",
    "STORE_HOURS": "10:00-20:00",
    "OWNER_PHONE_DEFAULT": "010-1111-2222",
    "OWNER_PHONE_MALE_SUPPORT": "010-3333-4444",
    "OWNER_PHONE_FEMALE_SUPPORT": "010-5555-6666",
}


class ConfigTests(unittest.TestCase):
    def test_loads_and_normalizes(self) -> None:
        with patch.dict(os.environ, BASE_ENV, clear=True):
            s = load_settings(require_keys=True)
        self.assertEqual(s.account_id, "ACxxxxxxxxxxxxxxxx")
        self.assertEqual(s.from_number, "07052370744")
        self.assertEqual(s.owner_phone_male_support, "01033334444")
        self.assertEqual(s.store_name, "테스트 매장")
        self.assertEqual(s.voice_for("male"), s.voice_male)
        self.assertEqual(s.voice_for("unknown"), s.voice_default)

    def test_gender_routing_falls_back_to_default(self) -> None:
        env = dict(BASE_ENV)
        env.pop("OWNER_PHONE_MALE_SUPPORT")
        with patch.dict(os.environ, env, clear=True):
            s = load_settings(require_keys=True)
        self.assertEqual(s.transfer_number_for("male"), "01011112222")
        self.assertEqual(s.transfer_number_for("female"), "01055556666")

    def test_missing_key_is_reported(self) -> None:
        env = dict(BASE_ENV)
        env.pop("CLAWOPS_API_KEY")
        env.pop("OPENAI_API_KEY")
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ConfigError) as ctx:
                load_settings(require_keys=True)
        message = str(ctx.exception)
        self.assertIn("CLAWOPS_API_KEY", message)
        self.assertIn("OPENAI_API_KEY", message)

    def test_require_keys_false_does_not_raise(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            s = load_settings(require_keys=False)
        self.assertEqual(s.from_number, "")
        self.assertEqual(s.male_max_hz, 165.0)

    def test_invalid_transfer_after(self) -> None:
        env = dict(BASE_ENV, TRANSFER_AFTER="maybe")
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ConfigError):
                load_settings(require_keys=True)

    def test_band_order_is_validated(self) -> None:
        env = dict(BASE_ENV, MALE_MAX_HZ="200", FEMALE_MIN_HZ="180")
        with patch.dict(os.environ, env, clear=True):
            with self.assertRaises(ConfigError):
                load_settings(require_keys=True)

    def test_describe_masks_secrets(self) -> None:
        with patch.dict(os.environ, BASE_ENV, clear=True):
            s = load_settings(require_keys=True)
        text = describe(s)
        self.assertNotIn("dummy-test-api-key", text)
        self.assertNotIn("dummy-openai-key", text)
        self.assertIn("07052370744", text)

    def test_normalize_phone(self) -> None:
        self.assertEqual(normalize_phone("010-1234-5678"), "01012345678")
        self.assertEqual(normalize_phone("+82 10 1234 5678"), "+821012345678")
        self.assertIsNone(normalize_phone("   "))
        self.assertIsNone(normalize_phone(None))


if __name__ == "__main__":
    unittest.main()
