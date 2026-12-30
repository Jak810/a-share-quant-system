"""Identity, key-management interface, access control and tamper-evident audit.

Production KMS/HSM and an external identity provider are not available. The
local directory is a research control plane, not a production IAM system.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json


KMS_STATUS = "blocked"
IDENTITY_STATUS = "local_research_directory"


@dataclass(frozen=True)
class Principal:
    principal_id: str
    roles: frozenset[str]
    active: bool = True


class IdentityDirectory:
    def __init__(self) -> None:
        self._people: dict[str, Principal] = {}

    def register(self, principal: Principal) -> None:
        if principal.principal_id in self._people:
            raise ValueError("身份已存在")
        if not principal.roles:
            raise ValueError("身份必须至少有一个角色")
        self._people[principal.principal_id] = principal

    def require(self, principal_id: str, role: str) -> Principal:
        person = self._people.get(principal_id)
        if person is None or not person.active or role not in person.roles:
            raise PermissionError("身份未授权")
        return person


class KeyManagementService:
    status = KMS_STATUS

    def sign(self, key_id: str, payload: bytes) -> bytes:
        raise PermissionError("KMS/HSM不可用，禁止伪造签名密钥")

    def unwrap(self, key_id: str, blob: bytes) -> bytes:
        raise PermissionError("KMS/HSM不可用，禁止导出密钥材料")


@dataclass(frozen=True)
class AuditRecord:
    index: int
    at: str
    actor: str
    action: str
    payload_sha256: str
    prev_hash: str
    record_hash: str


class HashChainAudit:
    def __init__(self) -> None:
        self._records: list[AuditRecord] = []

    def append(self, *, at: datetime, actor: str, action: str, payload: dict) -> AuditRecord:
        if at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("审计时间必须带时区")
        payload_sha = sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        prev = self._records[-1].record_hash if self._records else "0" * 64
        index = len(self._records)
        material = f"{index}|{at.isoformat()}|{actor}|{action}|{payload_sha}|{prev}"
        record_hash = sha256(material.encode()).hexdigest()
        record = AuditRecord(index, at.isoformat(), actor, action, payload_sha, prev, record_hash)
        self._records.append(record)
        return record

    def verify(self) -> bool:
        prev = "0" * 64
        for index, record in enumerate(self._records):
            material = f"{index}|{record.at}|{record.actor}|{record.action}|{record.payload_sha256}|{prev}"
            if record.index != index or record.prev_hash != prev:
                return False
            if sha256(material.encode()).hexdigest() != record.record_hash:
                return False
            prev = record.record_hash
        return True

    def records(self) -> tuple[AuditRecord, ...]:
        return tuple(self._records)


ROLE_PERMISSIONS = {
    "viewer": frozenset({"monitor", "reports", "positions", "orders", "alerts"}),
    "approver": frozenset({"monitor", "reports", "positions", "orders", "alerts", "approve"}),
    "operator": frozenset({"monitor", "reports", "schedule", "backup"}),
}


def authorize(directory: IdentityDirectory, principal_id: str, action: str) -> None:
    person = directory._people.get(principal_id)
    if person is None or not person.active:
        raise PermissionError("身份未授权")
    allowed = set()
    for role in person.roles:
        allowed |= ROLE_PERMISSIONS.get(role, frozenset())
    if action not in allowed:
        raise PermissionError("角色无权执行该操作")
    if action in {"enable_live", "send_real_order"}:
        raise PermissionError("访问控制禁止实盘操作")
