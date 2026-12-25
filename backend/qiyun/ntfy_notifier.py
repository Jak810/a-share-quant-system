"""Minimal HTTPS-only ntfy notifier for PAPER events.

Credentials are read from the runtime environment and are never persisted or logged.
This module sends notifications only; it has no broker or order-execution capability.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import os
import re
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


_TOPIC_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_MAX_MESSAGE_BYTES = 4096


class NtfyDeliveryError(RuntimeError):
    """A notification could not be delivered safely."""


@dataclass(frozen=True)
class NtfyReceipt:
    status_code: int


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class NtfyPushNotifier:
    """Send a bounded notification to an HTTPS ntfy topic."""

    def __init__(self, topic: str, *, token: str | None = None,
                 base_url: str = "https://ntfy.sh", timeout: float = 8.0,
                 opener=None):
        if not isinstance(topic, str) or not _TOPIC_RE.fullmatch(topic):
            raise ValueError("ntfy topic仅允许1-64位字母、数字、下划线或连字符")
        if token is not None and (
            not isinstance(token, str) or not token.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in token)
        ):
            raise ValueError("ntfy token格式无效")
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not math.isfinite(float(timeout)) or timeout <= 0 or timeout > 60):
            raise ValueError("ntfy超时必须在0到60秒之间")
        if not isinstance(base_url, str):
            raise ValueError("ntfy服务地址无效")
        parsed = urlsplit(base_url)
        if (parsed.scheme != "https" or not parsed.netloc or not parsed.hostname
                or any(char.isspace() for char in parsed.netloc)
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("ntfy服务地址必须为无凭据、无查询参数的HTTPS地址")
        self.topic = topic
        self._token = token.strip() if token else None
        self.base_url = base_url.rstrip("/")
        self.timeout = float(timeout)
        self._opener = opener or build_opener(_NoRedirect())

    @classmethod
    def from_env(cls, *, environ=None, opener=None):
        env = os.environ if environ is None else environ
        topic = env.get("QIYUN_NTFY_TOPIC", "")
        token = env.get("QIYUN_NTFY_TOKEN") or None
        base_url = env.get("QIYUN_NTFY_BASE_URL", "https://ntfy.sh")
        return cls(topic, token=token, base_url=base_url, opener=opener)

    def send(self, message: str, *, title: str = "启运 PAPER",
             priority: int = 3) -> NtfyReceipt:
        if not isinstance(message, str) or not message.strip():
            raise ValueError("通知内容不能为空")
        if len(message.encode("utf-8")) > _MAX_MESSAGE_BYTES:
            raise ValueError("通知内容超过4096字节")
        if (not isinstance(title, str) or not title.strip()
                or any(ord(char) < 32 or ord(char) == 127 for char in title)
                or len(title.encode("utf-8")) > 128):
            raise ValueError("通知标题无效")
        if isinstance(priority, bool) or not isinstance(priority, int) or not 1 <= priority <= 5:
            raise ValueError("ntfy优先级必须为1到5的整数")

        url = f"{self.base_url}/{quote(self.topic, safe='')}"
        headers = {
            "Content-Type": "text/plain; charset=utf-8",
            "Title": title,
            "Priority": str(priority),
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        request = Request(url, data=message.encode("utf-8"), headers=headers, method="POST")
        try:
            response = self._opener.open(request, timeout=self.timeout)
            try:
                status = int(getattr(response, "status", response.getcode()))
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
        except HTTPError as exc:
            # In particular, do not follow redirects that could leak credentials.
            raise NtfyDeliveryError(f"ntfy服务拒绝请求，HTTP {exc.code}") from None
        except (URLError, TimeoutError, OSError) as exc:
            raise NtfyDeliveryError(
                f"ntfy网络请求失败：{type(exc).__name__}"
            ) from None
        if not 200 <= status < 300:
            raise NtfyDeliveryError(f"ntfy服务返回非成功状态：HTTP {status}")
        return NtfyReceipt(status)
