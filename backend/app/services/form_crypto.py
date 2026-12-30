"""Form-saathi PII encryption at rest (AES-256-GCM).

Jawab DB me plain kabhi nahi jate: sirf ``v1:<base64url(nonce+ct)>``
ciphertext aur alag masked roop store hota hai. Key sirf server .env
se aati hai (FORM_SAATHI_ENCRYPTION_KEY, base64/base64url me theek
32 byte). Key na ho to feature imaandaar 503 deta hai — koi ephemeral/
default key invent nahi hoti, warna restart ke baad data padha hi nahi
jayega aur "encrypted hai" ka daava jhootha padega.

AAD me owner + session + template bandha hai: ek user/session ka
ciphertext dusri row me copy ho jaye to decrypt fail hoga (tamper/
swap dono pakde jate hain). Plaintext sirf backend ke andar field
confirm merge ke samay banta hai; response/export/log me kabhi nahi.
"""

import base64
import binascii
import json
import os
import uuid
from typing import Any, Dict, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

_PREFIX = "v1:"
_NONCE_BYTES = 12
_KEY_BYTES = 32


class FormEncryptionUnavailable(Exception):
    """Key configure nahi hai — caller imaandaar 503 dega."""


class FormDecryptionError(Exception):
    """Ciphertext kharab/tamper hai — plain kabhi andaze se nahi."""


def parse_encryption_key(raw: str) -> bytes:
    """base64 ya base64url (padding ke saath/bina) -> theek 32 byte."""
    value = (raw or "").strip()
    if not value or len(value) > 200 or any(ch.isspace() for ch in value):
        raise ValueError("invalid encryption key")
    padded = value + "=" * (-len(value) % 4)
    try:
        decoded = base64.b64decode(padded, altchars=b"-_", validate=False)
    except (binascii.Error, ValueError):
        raise ValueError("invalid encryption key") from None
    # validate=False kuch galat akshar chupchaap chhod deta hai; roundtrip
    # se pakdo ki di gayi string asal me wahi 32 byte hai.
    canonical = base64.urlsafe_b64encode(decoded).decode("ascii").rstrip("=")
    if len(decoded) != _KEY_BYTES or canonical != value.rstrip("="):
        # Standard base64 (+/) bhi chalega: uska canonical roop milao.
        canonical_std = base64.b64encode(decoded).decode("ascii").rstrip("=")
        if len(decoded) != _KEY_BYTES or canonical_std != value.rstrip("="):
            raise ValueError("invalid encryption key")
    return decoded


def _key_bytes() -> bytes:
    from app.config import get_settings

    settings = get_settings()
    if not settings.form_saathi_encryption_configured:
        raise FormEncryptionUnavailable(
            "FORM_SAATHI_ENCRYPTION_KEY configure nahi hai"
        )
    return parse_encryption_key(
        settings.FORM_SAATHI_ENCRYPTION_KEY.get_secret_value()
    )


def encryption_configured() -> bool:
    from app.config import get_settings

    return get_settings().form_saathi_encryption_configured


def _aad(user_id: uuid.UUID, session_id: uuid.UUID, template_id: str) -> bytes:
    return f"form-saathi:v1:{user_id}:{session_id}:{template_id}".encode()


def encrypt_answers(
    answers: Dict[str, Any],
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    template_id: str,
) -> str:
    """Poora answers dict ek blob me encrypt karo (field-naam bhi chhupe)."""
    plaintext = json.dumps(
        answers, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    nonce = os.urandom(_NONCE_BYTES)
    ciphertext = AESGCM(_key_bytes()).encrypt(
        nonce, plaintext, _aad(user_id, session_id, template_id)
    )
    return _PREFIX + base64.urlsafe_b64encode(nonce + ciphertext).decode(
        "ascii"
    )


def decrypt_answers(
    blob: Optional[str],
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    template_id: str,
) -> Dict[str, Any]:
    if not blob:
        return {}
    if not blob.startswith(_PREFIX) or len(blob) > 200_000:
        raise FormDecryptionError("ciphertext roop galat hai")
    try:
        raw = base64.urlsafe_b64decode(blob[len(_PREFIX):].encode("ascii"))
    except (binascii.Error, ValueError, UnicodeEncodeError):
        raise FormDecryptionError("ciphertext roop galat hai") from None
    if len(raw) <= _NONCE_BYTES:
        raise FormDecryptionError("ciphertext bahut chhota hai")
    nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
    try:
        plaintext = AESGCM(_key_bytes()).decrypt(
            nonce, ciphertext, _aad(user_id, session_id, template_id)
        )
    except InvalidTag:
        raise FormDecryptionError(
            "ciphertext verify nahi hua (tamper ya galat key)"
        ) from None
    try:
        parsed = json.loads(plaintext.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise FormDecryptionError("plaintext JSON nahi hai") from None
    if not isinstance(parsed, dict):
        raise FormDecryptionError("plaintext dict nahi hai")
    return parsed
