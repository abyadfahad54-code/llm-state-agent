"""Explicitly opt-in smoke test for a configured Gemini account."""

import os
import unittest


@unittest.skipUnless(os.getenv("LIVE_GEMINI_TEST") == "1", "live Gemini test is opt-in")
class LiveGeminiSmokeTest(unittest.TestCase):
    def test_generate_content(self):
        from dotenv import load_dotenv
        from google import genai

        load_dotenv()
        api_key = os.getenv("GEMINI_API_KEY")
        self.assertTrue(api_key, "GEMINI_API_KEY must be set for an opt-in live test")
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite", contents="Return only: ok"
        )
        self.assertEqual(response.text.strip().lower(), "ok")


if __name__ == "__main__":
    unittest.main()
