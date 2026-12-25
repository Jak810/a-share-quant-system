import unittest
from urllib.error import HTTPError

from qiyun.ntfy_notifier import (
    NtfyDeliveryError, NtfyPushNotifier,
)


class FakeResponse:
    status = 200
    def getcode(self):
        return self.status
    def close(self):
        pass


class FakeOpener:
    def __init__(self, response=None, error=None):
        self.response = response or FakeResponse()
        self.error = error
        self.request = None
        self.timeout = None
    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        if self.error:
            raise self.error
        return self.response


class NtfyPushNotifierTests(unittest.TestCase):
    def test_sends_https_post_with_bearer_and_bounded_fields(self):
        opener = FakeOpener()
        notifier = NtfyPushNotifier(
            "private_topic", token="secret-token", opener=opener)
        receipt = notifier.send("PAPER日终摘要", title="启运", priority=4)
        self.assertEqual(receipt.status_code, 200)
        self.assertEqual(opener.request.full_url, "https://ntfy.sh/private_topic")
        self.assertEqual(opener.request.get_method(), "POST")
        self.assertEqual(opener.request.data, "PAPER日终摘要".encode())
        self.assertEqual(opener.request.get_header("Authorization"), "Bearer secret-token")
        self.assertEqual(opener.request.get_header("Priority"), "4")
        self.assertEqual(opener.timeout, 8.0)

    def test_environment_configuration(self):
        notifier = NtfyPushNotifier.from_env(environ={
            "QIYUN_NTFY_TOPIC": "paper_alerts",
            "QIYUN_NTFY_TOKEN": "env-secret",
            "QIYUN_NTFY_BASE_URL": "https://notify.example",
        }, opener=FakeOpener())
        self.assertEqual(notifier.topic, "paper_alerts")
        self.assertEqual(notifier.base_url, "https://notify.example")
        self.assertEqual(notifier._token, "env-secret")

    def test_rejects_non_https_or_credential_bearing_endpoint(self):
        for url in ("http://ntfy.sh", "https://user:pass@ntfy.sh",
                    "https://ntfy.sh?x=1", "https://ntfy.sh#fragment"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                NtfyPushNotifier("topic", base_url=url)

    def test_rejects_invalid_topic_token_timeout_and_payload(self):
        for topic in ("", "../topic", "a b", "x" * 65):
            with self.subTest(topic=topic), self.assertRaises(ValueError):
                NtfyPushNotifier(topic)
        with self.assertRaises(ValueError):
            NtfyPushNotifier("topic", token="bad\nheader")
        with self.assertRaises(ValueError):
            NtfyPushNotifier("topic", timeout=0)
        notifier = NtfyPushNotifier("topic", opener=FakeOpener())
        for kwargs in (
            {"message": ""}, {"message": "x" * 4097},
            {"message": "ok", "title": "bad\nheader"},
            {"message": "ok", "priority": True},
            {"message": "ok", "priority": 6},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                message = kwargs.pop("message")
                notifier.send(message, **kwargs)

    def test_does_not_follow_or_accept_redirect(self):
        opener = FakeOpener(error=HTTPError(
            "https://ntfy.sh/topic", 302, "redirect", {}, None))
        notifier = NtfyPushNotifier("topic", token="secret", opener=opener)
        with self.assertRaisesRegex(NtfyDeliveryError, "HTTP 302"):
            notifier.send("alert")
        self.assertNotIn("secret", str(opener.request.full_url))

    def test_rejects_non_success_response(self):
        response = FakeResponse()
        response.status = 503
        notifier = NtfyPushNotifier("topic", opener=FakeOpener(response=response))
        with self.assertRaisesRegex(NtfyDeliveryError, "503"):
            notifier.send("alert")


if __name__ == "__main__":
    unittest.main()
