"""Encrypted credential storage using Windows DPAPI with an isolated test store."""

import ctypes
import json
import os
import re
import sys
import threading
import uuid
from ctypes import wintypes
from pathlib import Path
from typing import Protocol

from app.core.exceptions import DomainValidationError
from app.utils.path_utils import ensure_directory

_CREDENTIAL_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}$")


def validate_credential_key(key: str) -> str:
    """Validate credential identifier format."""
    stripped = key.strip()
    if not _CREDENTIAL_KEY_PATTERN.match(stripped):
        raise DomainValidationError(
            "Credential key must be 1-120 characters of letters, digits, '.', '_', or '-'.",
            details={"key": key},
        )
    return stripped


class CredentialStore(Protocol):
    """Abstract storage backend for encrypted credentials."""

    def load_all(self) -> dict[str, str]: ...

    def save_all(self, data: dict[str, str]) -> None: ...


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_byte)),
    ]


def _dpapi_protect(plaintext: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI is only available on Windows hosts.")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buffer = (ctypes.c_byte * len(plaintext)).from_buffer_copy(plaintext)
    in_blob = _DataBlob(len(plaintext), in_buffer)
    out_blob = _DataBlob()

    if not crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "PersonalAutomationBotVault",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows DPAPI CryptProtectData failed.")

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(ciphertext: bytes) -> bytes:
    if sys.platform != "win32":
        raise RuntimeError("Windows DPAPI is only available on Windows hosts.")

    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buffer = (ctypes.c_byte * len(ciphertext)).from_buffer_copy(ciphertext)
    in_blob = _DataBlob(len(ciphertext), in_buffer)
    out_blob = _DataBlob()

    if not crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    ):
        raise OSError("Windows DPAPI CryptUnprotectData failed.")

    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class WindowsDPAPICredentialStore:
    """Persist credentials encrypted under the current Windows user account."""

    def __init__(self, vault_path: Path) -> None:
        self._vault_path = vault_path

    def load_all(self) -> dict[str, str]:
        if not self._vault_path.is_file():
            return {}
        encrypted = self._vault_path.read_bytes()
        if not encrypted:
            return {}
        decrypted = _dpapi_unprotect(encrypted)
        parsed = json.loads(decrypted.decode("utf-8"))
        return {str(k): str(v) for k, v in parsed.items()}

    def save_all(self, data: dict[str, str]) -> None:
        ensure_directory(self._vault_path.parent)
        raw = json.dumps(data, sort_keys=True).encode("utf-8")
        encrypted = _dpapi_protect(raw)
        tmp_path = self._vault_path.with_name(
            f".{self._vault_path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
        )
        try:
            tmp_path.write_bytes(encrypted)
            os.replace(tmp_path, self._vault_path)
        finally:
            tmp_path.unlink(missing_ok=True)


class InMemoryCredentialStore:
    """Isolated non-persistent credential store for unit and API tests."""

    def __init__(self) -> None:
        self._store: dict[str, str] = {}

    def load_all(self) -> dict[str, str]:
        return dict(self._store)

    def save_all(self, data: dict[str, str]) -> None:
        self._store = dict(data)


class CredentialManager:
    """Manage credentials safely without logging or exposing raw secret strings."""

    def __init__(self, store: CredentialStore) -> None:
        self._store = store
        self._lock = threading.RLock()

    def set_secret(self, key: str, value: str) -> str:
        normalized_key = validate_credential_key(key)
        if not value or not value.strip():
            raise DomainValidationError("Credential value cannot be empty.")
        with self._lock:
            secrets_map = self._store.load_all()
            secrets_map[normalized_key] = value
            self._store.save_all(secrets_map)
        return normalized_key

    def get_secret(self, key: str) -> str | None:
        normalized_key = validate_credential_key(key)
        with self._lock:
            secrets_map = self._store.load_all()
            return secrets_map.get(normalized_key)

    def delete_secret(self, key: str) -> bool:
        normalized_key = validate_credential_key(key)
        with self._lock:
            secrets_map = self._store.load_all()
            if normalized_key not in secrets_map:
                return False
            del secrets_map[normalized_key]
            self._store.save_all(secrets_map)
            return True

    def list_masked(self) -> list[dict[str, str]]:
        """Return stored key names with fixed masked indicators (never plaintext)."""
        with self._lock:
            secrets_map = self._store.load_all()
        return [
            {"key": key, "masked_preview": "••••••••"}
            for key in sorted(secrets_map.keys())
        ]
