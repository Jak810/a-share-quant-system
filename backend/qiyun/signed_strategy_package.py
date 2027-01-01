"""Signed strategy packages for the China node.

The China node keeps the last approved package while disconnected. Invalid
packages are rejected: bad signature, unknown key, tampering, replay, rollback.
A valid package never grants live_permission.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import hmac
import json


@dataclass(frozen=True)
class StrategyPackage:
    package_id: str
    version: int
    key_id: str
    payload: dict
    signature: str
    live_permission: bool = False

    def canonical(self) -> bytes:
        body = {
            "package_id": self.package_id,
            "version": self.version,
            "key_id": self.key_id,
            "payload": self.payload,
            "live_permission": False,
        }
        return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def sign_package(package: StrategyPackage, secret: bytes) -> str:
    return hmac.new(secret, package.canonical(), sha256).hexdigest()


class ChinaNodePackageStore:
    def __init__(self, trusted_keys: dict[str, bytes]):
        if not trusted_keys:
            raise ValueError("必须配置受信任的策略包密钥")
        self.trusted_keys = dict(trusted_keys)
        self.approved: StrategyPackage | None = None
        self.seen_ids: set[str] = set()

    def accept(self, package: StrategyPackage) -> StrategyPackage:
        if package.live_permission:
            raise PermissionError("策略包不得授予实盘权限")
        secret = self.trusted_keys.get(package.key_id)
        if secret is None:
            raise PermissionError("未知策略包密钥")
        expected = sign_package(package, secret)
        if not hmac.compare_digest(expected, package.signature):
            raise PermissionError("策略包签名无效或内容被篡改")
        if package.package_id in self.seen_ids:
            raise PermissionError("策略包重放被拒绝")
        if self.approved is not None and package.version <= self.approved.version:
            raise PermissionError("策略包回滚被拒绝")
        self.seen_ids.add(package.package_id)
        self.approved = package
        return package

    def active_while_disconnected(self) -> StrategyPackage:
        if self.approved is None:
            raise PermissionError("没有已批准的策略包，断线时不得使用未验证策略")
        return self.approved
