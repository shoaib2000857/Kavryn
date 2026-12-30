"""Signed receipts.

A signature shows that a receipt was not altered by anyone without the key. The
key belongs to the user who ran the action, so it does not prove that user, or a
process running as them, was honest.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from kavryn.trust import config_home, write_private

SCHEMA = "kavryn.receipt/v2"
_CONTEXT = b"kavryn.receipt/v2\n"
_KEY_FILE = "signing-key"


@dataclass(frozen=True)
class Verification:
    valid: bool
    reason: str
    key_id: str = ""
    own_key: bool = False
    content: dict[str, Any] | None = None


def load_key(*, create: bool = False) -> Ed25519PrivateKey | None:
    path = config_home() / _KEY_FILE
    try:
        return Ed25519PrivateKey.from_private_bytes(path.read_bytes())
    except (OSError, ValueError):
        if not create or path.exists():
            return None
    key = Ed25519PrivateKey.generate()
    try:
        write_private(path, key.private_bytes_raw())
    except OSError:
        return None
    return key


def key_id(public: bytes) -> str:
    return hashlib.sha256(public).hexdigest()[:16]


def seal(content: dict[str, Any], key: Ed25519PrivateKey | None) -> dict[str, Any]:
    """Wrap ``content`` as an exact string, so verifiers never re-serialise it."""
    payload = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    envelope: dict[str, Any] = {"schema": SCHEMA, "payload": payload}
    if key is not None:
        envelope["public_key"] = _encode(key.public_key().public_bytes_raw())
        envelope["signature"] = _encode(key.sign(_CONTEXT + payload.encode()))
    return envelope


def verify(envelope: object, *, expected_key: str | None = None) -> Verification:
    if not isinstance(envelope, dict) or envelope.get("schema") != SCHEMA:
        return Verification(False, "this is not a Kavryn v2 receipt")
    payload = envelope.get("payload")
    if not isinstance(payload, str):
        return Verification(False, "the receipt has no content")
    if "signature" not in envelope:
        return Verification(False, "the receipt is not signed")
    try:
        public = base64.b64decode(envelope["public_key"], validate=True)
        signature = base64.b64decode(envelope["signature"], validate=True)
        Ed25519PublicKey.from_public_bytes(public).verify(signature, _CONTEXT + payload.encode())
        content = json.loads(payload)
    except InvalidSignature:
        return Verification(False, "the receipt was changed after it was signed")
    except (KeyError, TypeError, ValueError, binascii.Error):
        return Verification(False, "the receipt's signature is malformed")
    signer = key_id(public)
    own = load_key()
    is_own = own is not None and own.public_key().public_bytes_raw() == public
    if expected_key is not None and signer != expected_key:
        return Verification(False, f"signed by a different key ({signer})", signer, is_own)
    return Verification(True, "signature is valid", signer, is_own, content)


def _encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode()
