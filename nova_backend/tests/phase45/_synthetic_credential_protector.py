from __future__ import annotations

import hmac
from hashlib import sha256


class SyntheticCredentialProtector:
    """Test double with distinct identities. Windows tests use native DPAPI."""

    protection_name = "synthetic-test"

    def __init__(self, identity: bytes = b"synthetic-owner"):
        self.identity = identity

    def protect(self, plaintext: bytes) -> bytes:
        checksum = hmac.digest(self.identity, plaintext, sha256)
        return checksum + plaintext[::-1]

    def unprotect(self, ciphertext: bytes) -> bytes:
        plaintext = ciphertext[32:][::-1]
        if not hmac.compare_digest(ciphertext, self.protect(plaintext)):
            raise ValueError("synthetic identity or integrity did not match")
        return plaintext
