"""Request signing (VERIFIED_FACTS 5.1–5.2).

message = timestamp_ms + METHOD + path (from /trade-api/..., query string stripped)
RSA: RSA-PSS, SHA-256, MGF1(SHA-256), salt = digest length. Ed25519: sign the message bytes.
The private key object is held in memory only; it is never logged or serialized.
"""
from __future__ import annotations

import base64
import time
from collections.abc import Callable
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa


class KeyFileError(ValueError):
    pass


class Signer:
    def __init__(self, key_id: str, key_path: Path, now_ms: Callable[[], int] | None = None):
        if not key_id:
            raise KeyFileError("empty key id")
        data = Path(key_path).expanduser().read_bytes()
        if data.lstrip().startswith(b"{\\rtf"):
            raise KeyFileError(f"{key_path} is an RTF file, not a plain-text PEM key")
        try:
            key = serialization.load_pem_private_key(data, password=None)
        except (ValueError, TypeError):
            # Do not chain: the original exception could echo file content.
            raise KeyFileError(f"{key_path} is not a readable unencrypted PEM private key") from None
        if isinstance(key, rsa.RSAPrivateKey):
            self.kind = "rsa"
        elif isinstance(key, ed25519.Ed25519PrivateKey):
            self.kind = "ed25519"
        else:
            raise KeyFileError("unsupported key type (need RSA or Ed25519)")
        self._key = key
        self.key_id = key_id
        self._now_ms = now_ms or (lambda: int(time.time() * 1000))

    def __repr__(self) -> str:  # never expose key material
        return f"Signer(kind={self.kind}, key_id=…{self.key_id[-4:]})"

    def sign(self, message: bytes) -> bytes:
        if self.kind == "rsa":
            return self._key.sign(  # type: ignore[union-attr]
                message,
                padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=padding.PSS.DIGEST_LENGTH),
                hashes.SHA256(),
            )
        return self._key.sign(message)  # type: ignore[call-arg]

    def headers(self, method: str, path: str) -> dict[str, str]:
        ts = str(self._now_ms())
        msg = (ts + method.upper() + path.split("?", 1)[0]).encode()
        return {
            "KALSHI-ACCESS-KEY": self.key_id,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(self.sign(msg)).decode(),
            "KALSHI-ACCESS-TIMESTAMP": ts,
        }
