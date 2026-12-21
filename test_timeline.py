"""Offline timeline checks. No account file, credentials, AI or email needed."""
import json
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import requests

with patch.dict(sys.modules, {"dotenv": MagicMock(), "openai": MagicMock()}):
    import econ_news_bot as bot


def response(status, data=None):
    result = requests.Response()
    result.status_code = status
    result._content = json.dumps(data or {}).encode()
    return result


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"TWITTERAPI_KEY": "old"}, clear=True))
        self.enterContext(patch.object(bot, "TWITTERAPI_BASE_URL", "https://api.twitterapi.io"))
        self.enterContext(patch.object(bot, "load_accounts", return_value=["one", "two"]))
        self.enterContext(patch.object(bot.time, "sleep"))
        self.get = self.enterContext(patch.object(bot.requests, "get"))

    def test_shutdown_stops_before_second_account(self):
        os.environ["BLIPBIRD_API_KEY"] = "unused"
        self.get.return_value = response(410, {"code": "service_discontinued"})
        with patch.object(bot, "send_email") as mail, patch.object(bot, "select_with_ai") as ai:
            with self.assertRaisesRegex(RuntimeError, "410"):
                bot.main()
            ai.assert_not_called()
            mail.assert_not_called()
        self.get.assert_called_once()
        self.assertEqual(self.get.call_args.kwargs["headers"]["X-API-Key"], "old")

    def test_shutdown_after_rate_limit(self):
        self.get.side_effect = [response(429), response(410), response(410)]
        with self.assertRaisesRegex(RuntimeError, "410"):
            bot.fetch_all_tweets()
        self.assertEqual(self.get.call_count, 2)

    def test_missing_new_key_never_sends_old_key(self):
        bot.TWITTERAPI_BASE_URL = "https://api.blipbird.com"
        with self.assertRaisesRegex(RuntimeError, "BLIPBIRD_API_KEY"):
            bot.fetch_all_tweets()
        self.get.assert_not_called()

    def test_one_page_per_account_and_separate_key(self):
        bot.TWITTERAPI_BASE_URL = "https://api.blipbird.com/"
        os.environ["BLIPBIRD_API_KEY"] = "new"
        tweet = {"id": "1", "text": "Insufficient supply", "createdAt": "2099-12-21T00:00:00Z"}
        self.get.side_effect = [response(200, {"data": {"tweets": [tweet]},
                                               "has_next_page": True, "next_cursor": "next"}),
                                response(200, {"data": {"tweets": []}})]
        self.assertEqual([t.id for t in bot.fetch_all_tweets()], ["1"])
        self.assertEqual(self.get.call_count, 2)
        for call, name in zip(self.get.call_args_list, ["one", "two"]):
            self.assertEqual(call.args[0], "https://api.blipbird.com/twitter/user/last_tweets")
            self.assertEqual(call.kwargs["headers"]["X-API-Key"], "new")
            self.assertEqual(call.kwargs["params"], {"userName": name})
            self.assertFalse(call.kwargs["allow_redirects"])

    def test_custom_source_keeps_its_key_and_normal_empty_results(self):
        bot.TWITTERAPI_BASE_URL = "https://source.example"
        os.environ["BLIPBIRD_API_KEY"] = "unused"
        self.get.return_value = response(200, {"tweets": []})
        self.assertEqual(bot.fetch_all_tweets(), [])
        self.assertEqual(self.get.call_args.kwargs["headers"]["X-API-Key"], "old")

    def test_redirect_does_not_forward_key(self):
        self.get.return_value = response(302)
        with self.assertRaisesRegex(RuntimeError, "redirect"):
            bot.fetch_all_tweets()
        self.assertFalse(self.get.call_args.kwargs["allow_redirects"])
