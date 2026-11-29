import base64

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa
from pydantic import ValidationError

from kbot.config import Settings
from kbot.kalshi.auth import KeyFileError, Signer
from kbot.logging_setup import redact


def _settings(**kw):
    return Settings(_env_file=None, **kw)


def test_live_mode_rejected_before_stage7():
    with pytest.raises(ValidationError):
        _settings(mode="live")


def test_redacted_hides_key_ids_and_db_password():
    s = _settings(kalshi_prod_key_id="abcdef-123456", database_url="postgresql://u:secret@h:5432/db")
    r = s.redacted()
    assert r["kalshi_prod_key_id"] == "…3456"
    assert "secret" not in r["database_url"]


def test_key_for_missing_raises():
    with pytest.raises(ValueError):
        _settings().key_for("prod")


def _write_rsa(tmp_path):
    k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    p = tmp_path / "k.pem"
    p.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                  serialization.NoEncryption()))
    return k, p


def test_rsa_signature_verifies_and_strips_query(tmp_path):
    k, p = _write_rsa(tmp_path)
    s = Signer("kid", p, now_ms=lambda: 1700000000000)
    h = s.headers("get", "/trade-api/v2/markets?series_ticker=X")
    assert h["KALSHI-ACCESS-TIMESTAMP"] == "1700000000000"
    msg = b"1700000000000GET/trade-api/v2/markets"
    k.public_key().verify(base64.b64decode(h["KALSHI-ACCESS-SIGNATURE"]), msg,
                          padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32), hashes.SHA256())
    assert "kid" not in repr(s) or repr(s).endswith("…kid)")


def test_ed25519_signature_verifies(tmp_path):
    k = ed25519.Ed25519PrivateKey.generate()
    p = tmp_path / "e.pem"
    p.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    s = Signer("kid", p, now_ms=lambda: 1)
    h = s.headers("GET", "/trade-api/ws/v2")
    k.public_key().verify(base64.b64decode(h["KALSHI-ACCESS-SIGNATURE"]), b"1GET/trade-api/ws/v2")
    assert s.kind == "ed25519"


def test_rtf_key_rejected_without_echoing_content(tmp_path):
    p = tmp_path / "bad.pem"
    p.write_text("{\\rtf1\\ansi -----BEGIN RSA PRIVATE KEY----- SECRETSTUFF")
    with pytest.raises(KeyFileError) as e:
        Signer("kid", p)
    assert "SECRETSTUFF" not in str(e.value)


def test_garbage_key_rejected_without_echoing_content(tmp_path):
    p = tmp_path / "bad.pem"
    p.write_text("-----BEGIN RSA PRIVATE KEY-----\nSECRETSTUFF\n-----END RSA PRIVATE KEY-----\n")
    with pytest.raises(KeyFileError) as e:
        Signer("kid", p)
    assert "SECRETSTUFF" not in str(e.value) and e.value.__cause__ is None


def test_log_redaction():
    text = "x -----BEGIN RSA PRIVATE KEY-----\nAAA\n-----END RSA PRIVATE KEY----- y KALSHI-ACCESS-SIGNATURE: abc123=="
    out = redact(text)
    assert "AAA" not in out and "abc123" not in out
