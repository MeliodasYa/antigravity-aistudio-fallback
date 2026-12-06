"""Windows DPAPI wrapper via ctypes (CurrentUser scope, zero external dependencies)."""

from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes

CRYPTPROTECT_UI_FORBIDDEN = 0x01
_DEFAULT_ENTROPY = b"AntigravityAIStudioFallback-DPAPI-v1"


class DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


_crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_crypt32.CryptProtectData.argtypes = [
    ctypes.POINTER(DATA_BLOB),
    wintypes.LPCWSTR,
    ctypes.POINTER(DATA_BLOB),
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(DATA_BLOB),
]
_crypt32.CryptProtectData.restype = wintypes.BOOL

_crypt32.CryptUnprotectData.argtypes = [
    ctypes.POINTER(DATA_BLOB),
    ctypes.POINTER(wintypes.LPWSTR),
    ctypes.POINTER(DATA_BLOB),
    ctypes.c_void_p,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.POINTER(DATA_BLOB),
]
_crypt32.CryptUnprotectData.restype = wintypes.BOOL

_kernel32.LocalFree.argtypes = [ctypes.c_void_p]
_kernel32.LocalFree.restype = ctypes.c_void_p


def _bytes_to_blob(data: bytes) -> tuple[DATA_BLOB, ctypes.Array[ctypes.c_char]]:
    buf = ctypes.create_string_buffer(data, len(data))
    blob = DATA_BLOB(cbData=len(data), pbData=ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def encrypt_bytes(plaintext: bytes, entropy: bytes = _DEFAULT_ENTROPY) -> bytes:
    """Encrypt bytes using Windows DPAPI (CurrentUser scope)."""
    in_blob, _in_buf = _bytes_to_blob(plaintext)
    ent_blob, _ent_buf = _bytes_to_blob(entropy)
    out_blob = DATA_BLOB()
    ok = _crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "AntigravityAIStudioFallback",
        ctypes.byref(ent_blob),
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def decrypt_bytes(ciphertext: bytes, entropy: bytes = _DEFAULT_ENTROPY) -> bytes:
    """Decrypt bytes using Windows DPAPI (CurrentUser scope)."""
    in_blob, _in_buf = _bytes_to_blob(ciphertext)
    ent_blob, _ent_buf = _bytes_to_blob(entropy)
    out_blob = DATA_BLOB()
    ok = _crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            _kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def encrypt_str(plaintext: str) -> str:
    """Encrypt a UTF-8 string and return a base64-encoded DPAPI blob."""
    if plaintext == "":
        return ""
    raw = encrypt_bytes(plaintext.encode("utf-8"))
    return base64.b64encode(raw).decode("ascii")


def decrypt_str(b64_blob: str) -> str:
    """Decrypt a base64-encoded DPAPI blob back into a UTF-8 string."""
    if not b64_blob:
        return ""
    raw = base64.b64decode(b64_blob.encode("ascii"))
    return decrypt_bytes(raw).decode("utf-8")


def mask_api_key(key: str) -> str:
    """Return a masked summary of an API key (e.g., AIza...7xQ9)."""
    cleaned = (key or "").strip()
    if not cleaned:
        return ""
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    return f"{cleaned[:4]}...{cleaned[-4:]}"
