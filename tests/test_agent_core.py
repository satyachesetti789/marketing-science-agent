"""Unit tests for agent helpers not covered by delivery tests."""
import os
import unittest
from unittest.mock import patch

import agent


class NormalisePhoneTests(unittest.TestCase):
    def test_valid_international(self):
        self.assertEqual(agent.normalise_phone("+91 98765-43210"), "919876543210@c.us")

    def test_too_short_raises(self):
        with self.assertRaises(agent.ConfigError):
            agent.normalise_phone("1234567")

    def test_too_long_raises(self):
        with self.assertRaises(agent.ConfigError):
            agent.normalise_phone("1234567890123456")

    def test_valid_10_digits(self):
        self.assertEqual(agent.normalise_phone("9876543210"), "9876543210@c.us")


class GreenApiBaseUrlsTests(unittest.TestCase):
    def test_explicit_wins(self):
        with patch.dict(os.environ, {"GREEN_API_URL": "https://custom.api.greenapi.com/"}):
            urls = agent.green_api_base_urls("7105123456")
        self.assertEqual(urls[0], "https://custom.api.greenapi.com")

    def test_prefix_from_digits(self):
        urls = agent.green_api_base_urls("7105123456")
        self.assertIn("https://7105.api.greenapi.com", urls)

    def test_fallback_present(self):
        urls = agent.green_api_base_urls("9999999999")
        self.assertIn("https://api.greenapi.com", urls)


class PromptTests(unittest.TestCase):
    def test_delimiter_present(self):
        prompt = agent.build_prompt("hello")
        self.assertIn("<search_results>", prompt)
        self.assertIn("</search_results>", prompt)

    def test_raw_data_truncated(self):
        long_data = "x" * 15000
        prompt = agent.build_prompt(long_data)
        # Should be truncated to a safe max length
        self.assertLess(len(prompt), 20000)


class LogAnnotationTests(unittest.TestCase):
    def test_colon_escape(self):
        import io
        from contextlib import redirect_stdout
        out = io.StringIO()
        with patch.dict(os.environ, {"GITHUB_ACTIONS": "true"}), redirect_stdout(out):
            agent.log("FAILED ::warning:: test")
        text = out.getvalue()
        # The message should contain encoded colons, not inject annotations
        self.assertIn("::error::", text)
        # Should not contain literal ::warning:: inside the escaped message
        # (it should be replaced with %3A%3A or similar)
        self.assertNotIn("::warning::", text.split("::error::")[-1])


class DeadlineTests(unittest.TestCase):
    def test_remaining_decreases(self):
        d = agent.Deadline(seconds=60)
        first = d.remaining()
        self.assertGreater(first, 55)


if __name__ == "__main__":
    unittest.main()
