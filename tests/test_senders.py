"""Тесты на отправку в Telegram: успех должен подтверждаться ответом API."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analytics import senders  # noqa: E402


class FakeResponse:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload

    @property
    def text(self):
        return str(self._payload)


class TestSendOneChunk(unittest.TestCase):
    def test_ok_true_is_success(self):
        resp = FakeResponse(200, {"ok": True, "result": {"message_id": 42, "chat": {"type": "channel"}}})
        with mock.patch.object(senders.requests, "post", return_value=resp) as post:
            self.assertTrue(senders._send_one_chunk("-100123", "hello", "TOKEN"))
        self.assertEqual(post.call_count, 1)

    def test_http_200_without_ok_is_failure(self):
        # Раньше код в main.py считал успехом любой HTTP 200 — это и скрывало проблему.
        resp = FakeResponse(200, {"ok": False, "description": "chat not found"})
        with mock.patch.object(senders.requests, "post", return_value=resp):
            self.assertFalse(senders._send_one_chunk("-100123", "hello", "TOKEN"))

    def test_http_400_is_failure(self):
        resp = FakeResponse(400, {"ok": False, "description": "bad request"})
        with mock.patch.object(senders.requests, "post", return_value=resp):
            self.assertFalse(senders._send_one_chunk("-100123", "hello", "TOKEN"))

    def test_empty_chunk_is_not_sent(self):
        with mock.patch.object(senders.requests, "post") as post:
            self.assertFalse(senders._send_one_chunk("-100123", "   ", "TOKEN"))
        post.assert_not_called()


class TestSendHtml(unittest.TestCase):
    def test_splits_long_html(self):
        html = "\n".join("line %05d" % i for i in range(6000))
        self.assertGreater(len(html), senders.CHUNK_LIMIT)
        ok = {"value": True}

        def fake_post(url, json=None, timeout=None):
            return FakeResponse(200, {"ok": True, "result": {"message_id": 1, "chat": {"type": "channel"}}})

        with mock.patch.object(senders.requests, "post", side_effect=fake_post) as post:
            self.assertTrue(senders.send_html(html, "TOKEN", "-100123"))
        self.assertGreater(post.call_count, 1)
        self.assertTrue(ok["value"])

    def test_partial_failure_reports_false(self):
        html = "\n".join("line %05d" % i for i in range(6000))

        def fake_post(url, json=None, timeout=None):
            return FakeResponse(400, {"ok": False, "description": "bad"})

        with mock.patch.object(senders.requests, "post", side_effect=fake_post):
            self.assertFalse(senders.send_html(html, "TOKEN", "-100123"))

    def test_empty_html_not_sent(self):
        with mock.patch.object(senders.requests, "post") as post:
            self.assertFalse(senders.send_html("   ", "TOKEN", "-100123"))
        post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
