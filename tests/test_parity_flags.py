import unittest

from app.live_session.parity_flags import ParityFlags


class FlagsTests(unittest.TestCase):
    def test_no_implicit_enablement(self):
        self.assertEqual(ParityFlags.read({}), ParityFlags())
        self.assertEqual(ParityFlags.read({"SKYDIVE_ENGINE": "typo", "SKYDIVE_LIVE_CAPTURE": "1",
                                          "SKYDIVE_OVERLAY": "true", "SKYDIVE_VOICE": ""}), ParityFlags())

    def test_exact_opt_in_independent(self):
        value = ParityFlags.read({"SKYDIVE_ENGINE": "dry_run", "SKYDIVE_OVERLAY": "on"})
        self.assertEqual(value, ParityFlags(engine="dry_run", overlay=True))

    def test_control_flags_are_default_off_and_independent(self):
        for flag, field in (("SKYDIVE_INPUT", "input"),
                            ("SKYDIVE_TAKEOVER", "takeover"),
                            ("SKYDIVE_USAGE_METER", "usage_meter")):
            with self.subTest(flag=flag):
                self.assertEqual(ParityFlags.read({flag: "off"}), ParityFlags())
                self.assertEqual(ParityFlags.read({flag: "on"}), ParityFlags(**{field: True}))
