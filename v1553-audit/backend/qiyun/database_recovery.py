"""SQLite integrity, online backup and conservative restore helpers.

This module is for the single-host paper/reference database. It does not provide
HA, replication, point-in-time recovery, encryption-at-rest, or distributed locks.
"""
from __future__ import annotations

import hashlib
import hmac
import math
import os
from numbers import Real
from pathlib import Path
import sqlite3
import tempfile
from contextlib import closing
from typing import Any


class DatabaseRecoveryError(RuntimeError):
    """Raised when a database cannot be safely checked, backed up or restored."""


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _publish_temp(temp: Path, destination: Path, *, overwrite: bool) -> None:
    """Atomically publish a same-directory temp file, refusing no-clobber races."""
    if overwrite:
        os.replace(temp, destination)
        return
    try:
        # A same-filesystem hard link is an atomic create-if-absent operation.
        # Unlike exists()+replace(), it cannot overwrite a file created in a race.
        os.link(temp, destination)
    except FileExistsError:
        raise DatabaseRecoveryError("发布目标已存在；拒绝覆盖既有文件") from None
    except OSError as exc:
        raise DatabaseRecoveryError(f"无法安全地无覆盖发布文件:{exc}") from exc
    temp.unlink()


def _fsync_directory(path: Path) -> None:
    """Persist the published directory entry where the platform supports it."""
    directory_flag = getattr(os, "O_DIRECTORY", None)
    if directory_flag is None:
        return
    descriptor = os.open(path, os.O_RDONLY | directory_flag)
    try:
        # Do not silently report a durable backup if the filesystem reports an
        # actual fsync error after the atomic publish.
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _connect(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        # Path.as_uri() percent-encodes URI-significant characters such as
        # '#', '?' and '%'. Without this, a legitimate filename can be
        # truncated or interpreted as URI query parameters.
        uri = f"{path.resolve().as_uri()}?mode=ro"
        return sqlite3.connect(uri, uri=True, timeout=10)
    return sqlite3.connect(str(path), timeout=10)


def check_database(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Run SQLite integrity and foreign-key checks; never repairs silently."""
    db_path = Path(path)
    if not db_path.is_file():
        raise DatabaseRecoveryError("数据库文件不存在")
    try:
        with closing(_connect(db_path, readonly=True)) as db:
            integrity = tuple(row[0] for row in db.execute("PRAGMA integrity_check"))
            foreign_key_errors = tuple(tuple(row) for row in db.execute("PRAGMA foreign_key_check"))
            journal_mode = db.execute("PRAGMA journal_mode").fetchone()[0]
            page_count = db.execute("PRAGMA page_count").fetchone()[0]
            freelist_count = db.execute("PRAGMA freelist_count").fetchone()[0]
    except sqlite3.DatabaseError as exc:
        raise DatabaseRecoveryError(f"数据库无法读取或校验失败:{exc}") from exc
    ok = integrity == ("ok",) and not foreign_key_errors
    return {
        "ok": ok,
        "integrity": integrity,
        "foreign_key_errors": foreign_key_errors,
        "journal_mode": journal_mode,
        "page_count": page_count,
        "freelist_count": freelist_count,
    }


def backup_database(
    source: str | os.PathLike[str], destination: str | os.PathLike[str], *, pages: int = 256, sleep: float = 0.05
) -> dict[str, Any]:
    """Create a consistent SQLite online backup and publish it atomically.

    The destination must not already exist. A temporary file is created beside
    it, validated, fsynced, then atomically renamed into place.
    """
    src, dst = Path(source), Path(destination)
    if not src.is_file():
        raise DatabaseRecoveryError("源数据库不存在")
    if src.resolve() == dst.resolve():
        raise DatabaseRecoveryError("备份目标不能与源数据库相同")
    # Validate scalar parameters before touching the destination path. This
    # keeps malformed arguments from causing unrelated filesystem errors.
    if isinstance(pages, bool) or not isinstance(pages, int) or pages <= 0:
        raise ValueError("pages必须为正整数")
    if isinstance(sleep, bool) or not isinstance(sleep, Real):
        raise ValueError("sleep必须为有限非负数")
    try:
        sleep_value = float(sleep)
    except (OverflowError, TypeError, ValueError):
        raise ValueError("sleep必须为有限非负数") from None
    if not math.isfinite(sleep_value) or sleep_value < 0:
        raise ValueError("sleep必须为有限非负数")
    if dst.exists():
        raise DatabaseRecoveryError("备份目标已存在；拒绝覆盖既有备份")
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".tmp", dir=dst.parent)
    os.close(fd)
    temp = Path(temp_name)
    try:
        with closing(_connect(src)) as source_db, closing(sqlite3.connect(str(temp), timeout=10)) as target_db:
            source_db.backup(target_db, pages=pages, sleep=sleep_value)
            target_db.execute("PRAGMA synchronous=FULL")
            target_db.commit()
        report = check_database(temp)
        if not report["ok"]:
            raise DatabaseRecoveryError("备份文件完整性或外键检查失败")
        with temp.open("rb") as handle:
            os.fsync(handle.fileno())
        _publish_temp(temp, dst, overwrite=False)
        _fsync_directory(dst.parent)
        return {"destination": str(dst), "size_bytes": dst.stat().st_size,
                "sha256": _sha256_file(dst), "check": check_database(dst)}
    except (sqlite3.DatabaseError, OSError) as exc:
        raise DatabaseRecoveryError(f"备份失败:{exc}") from exc
    finally:
        if temp.exists():
            temp.unlink()


def restore_database(
    backup: str | os.PathLike[str], destination: str | os.PathLike[str], *,
    overwrite: bool = False, expected_sha256: str | None = None,
) -> dict[str, Any]:
    """Restore a validated backup to a database path using atomic publication.

    By default an existing destination is never replaced. `overwrite=True` is
    an explicit offline-restore operation: callers must stop every process that
    can access the destination before invoking it. SQLite cannot prove that no
    external process still has the target open.
    """
    src, dst = Path(backup), Path(destination)
    if not src.is_file():
        raise DatabaseRecoveryError("备份文件不存在")
    if expected_sha256 is not None:
        if (not isinstance(expected_sha256, str) or len(expected_sha256) != 64
                or any(char not in "0123456789abcdef" for char in expected_sha256)):
            raise ValueError("expected_sha256必须为64位小写SHA-256十六进制摘要")
        actual_sha256 = _sha256_file(src)
        if not hmac.compare_digest(actual_sha256, expected_sha256):
            raise DatabaseRecoveryError("备份SHA-256与预期摘要不匹配")
    source_check = check_database(src)
    if not source_check["ok"]:
        raise DatabaseRecoveryError("备份文件未通过完整性/外键检查")
    if src.resolve() == dst.resolve():
        raise DatabaseRecoveryError("恢复源和目标不能相同")
    if dst.exists() and not overwrite:
        raise DatabaseRecoveryError("恢复目标已存在；需明确离线覆盖授权")
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{dst.name}.", suffix=".restore", dir=dst.parent)
    os.close(fd)
    temp = Path(temp_name)
    try:
        with closing(_connect(src, readonly=True)) as source_db, closing(sqlite3.connect(str(temp), timeout=10)) as target_db:
            source_db.backup(target_db)
            target_db.execute("PRAGMA synchronous=FULL")
            target_db.commit()
        restored_check = check_database(temp)
        if not restored_check["ok"]:
            raise DatabaseRecoveryError("恢复副本未通过完整性/外键检查")
        with temp.open("rb") as handle:
            os.fsync(handle.fileno())
        _publish_temp(temp, dst, overwrite=overwrite)
        _fsync_directory(dst.parent)
        return {"destination": str(dst), "size_bytes": dst.stat().st_size,
                "sha256": _sha256_file(dst), "check": check_database(dst)}
    except (sqlite3.DatabaseError, OSError) as exc:
        raise DatabaseRecoveryError(f"恢复失败:{exc}") from exc
    finally:
        if temp.exists():
            temp.unlink()
