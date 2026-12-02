"""Current-user Windows protection for locally stored credentials."""
from __future__ import annotations

import os
from typing import Protocol


class CredentialProtectionError(RuntimeError):
    """Windows could not protect or recover the supplied bytes."""


class SecretProtector(Protocol):
    protection_name: str

    def protect(self, plaintext: bytes) -> bytes: ...

    def unprotect(self, ciphertext: bytes) -> bytes: ...


class WindowsDpapiProtector:
    """Protect secrets for the current Windows user with native DPAPI."""

    protection_name = "windows_dpapi_current_user"
    _DESCRIPTION = "Nova provider credentials"
    _error_type = CredentialProtectionError
    _subject = "provider credentials"
    _unsupported_message = "Secure provider credential storage requires Windows DPAPI on this build."
    _UI_FORBIDDEN = 0x01

    def _require_windows(self) -> None:
        if os.name != "nt":
            raise self._error_type(self._unsupported_message)

    def protect(self, plaintext: bytes) -> bytes:
        self._require_windows()
        return self._crypt(plaintext, decrypt=False)

    def unprotect(self, ciphertext: bytes) -> bytes:
        self._require_windows()
        return self._crypt(ciphertext, decrypt=True)

    def _crypt(self, value: bytes, *, decrypt: bool) -> bytes:
        import ctypes
        from ctypes import wintypes

        class DataBlob(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
            ]

        buffer = ctypes.create_string_buffer(value, len(value))
        input_blob = DataBlob(
            len(value),
            ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)),
        )
        output_blob = DataBlob()
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32

        if decrypt:
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(input_blob),
                None,
                None,
                None,
                None,
                self._UI_FORBIDDEN,
                ctypes.byref(output_blob),
            )
        else:
            ok = crypt32.CryptProtectData(
                ctypes.byref(input_blob),
                ctypes.c_wchar_p(self._DESCRIPTION),
                None,
                None,
                None,
                self._UI_FORBIDDEN,
                ctypes.byref(output_blob),
            )
        if not ok:
            raise self._error_type(f"Windows could not protect {self._subject}.")
        try:
            return ctypes.string_at(output_blob.pbData, output_blob.cbData)
        finally:
            kernel32.LocalFree(output_blob.pbData)
