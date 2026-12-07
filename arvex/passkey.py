"""WebAuthn passkeys for approving a Confirm-tier action from the phone with Face ID (#14).

Pure functions, no I/O. The phone registers one platform passkey (ES256 only, attestation "none", user
verification required); the PC keeps only its credential id, public key (DER SPKI, from Safari's
`response.getPublicKey()`) and sign count. An approval is an assertion over a challenge that the phone server
made for one confirm question and one phone.

Every check is required. Any failure raises `PasskeyError` with a short reason code, never the data, so the
caller can log the code alone. We check ES256 with `cryptography` (already installed for Web Push) rather
than adding the `webauthn` package: without attestation we need no CBOR beyond the fixed COSE key layout below.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

ES256 = -7  # COSE algorithm id: ECDSA with P-256 and SHA-256
MAX_FIELD = 2048  # characters of base64url per field: a real one is a few hundred
CHALLENGE_BYTES = 32
USER_HANDLE_BYTES = 16
TIMEOUT_MS = 60_000
FLAG_UP, FLAG_UV, FLAG_AT = 0x01, 0x04, 0x40  # user present, user verified (Face ID), credential data included
_HEADER = 37  # rpIdHash (32) + flags (1) + signCount (4)
_B64URL = re.compile(r"[A-Za-z0-9_-]*")
# The COSE key of an ES256 credential in CTAP2 canonical CBOR: {1: 2, 3: -7, -1: 1, -2: x, -3: y}
_COSE_HEAD = bytes.fromhex("a5010203262001215820")
_COSE_Y = bytes.fromhex("225820")


class PasskeyError(Exception):
    """A refused registration or approval. `reason` is a short code, safe to log."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Passkey:
    cred_id: bytes
    spki: bytes  # DER SubjectPublicKeyInfo of a P-256 key
    sign_count: int

    def to_json(self, user_handle: bytes) -> dict:
        return {"cred_id": b64url(self.cred_id), "spki": b64url(self.spki), "sign_count": self.sign_count,
                "user_handle": b64url(user_handle)}

    @classmethod
    def from_json(cls, data: object) -> Passkey | None:
        """The stored passkey, or None when the entry is missing or damaged (the phone then approves at the PC)."""
        if not isinstance(data, dict) or not isinstance(data.get("sign_count"), int):
            return None
        try:
            return cls(from_b64url(data.get("cred_id")), from_b64url(data.get("spki")), data["sign_count"])
        except PasskeyError:
            return None


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def from_b64url(text: object, limit: int = MAX_FIELD) -> bytes:
    if not isinstance(text, str) or not text or len(text) > limit or not _B64URL.fullmatch(text):
        raise PasskeyError("bad_field")
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except ValueError:
        raise PasskeyError("bad_field") from None


def creation_options(rp_id: str, user_handle: bytes, challenge: bytes) -> dict:
    """`publicKey` options for `navigator.credentials.create`, binary fields in base64url."""
    return {
        "challenge": b64url(challenge),
        "rp": {"id": rp_id, "name": "ARVEX"},
        "user": {"id": b64url(user_handle), "name": "ARVEX approvals", "displayName": "ARVEX approvals"},
        "pubKeyCredParams": [{"type": "public-key", "alg": ES256}],
        "authenticatorSelection": {"authenticatorAttachment": "platform", "residentKey": "preferred",
                                   "userVerification": "required"},
        "attestation": "none",
        "timeout": TIMEOUT_MS,
    }


def request_options(rp_id: str, challenge: bytes, cred_id: bytes) -> dict:
    """What a phone needs for `navigator.credentials.get`: the `webauthn` field of its `confirm` message."""
    return {"challenge": b64url(challenge), "rp_id": rp_id, "cred_id": b64url(cred_id)}


def verify_registration(*, rp_id: str, origin: str, challenge: bytes, client_data: bytes, auth_data: bytes,
                        spki: bytes, cred_id: bytes, alg: int = ES256) -> Passkey:
    """The new passkey, if the phone's `create()` answer passes every check."""
    if alg != ES256:
        raise PasskeyError("algorithm")
    _check_client_data(client_data, "webauthn.create", challenge, origin)
    count = _check_header(auth_data, rp_id, need_credential=True)
    attested = auth_data[_HEADER:]
    if len(attested) < 18:  # aaguid (16) + credential id length (2)
        raise PasskeyError("auth_data")
    size = int.from_bytes(attested[16:18], "big")
    found = attested[18:18 + size]
    if not cred_id or size != len(found) or not hmac.compare_digest(found, cred_id):
        raise PasskeyError("credential_id")
    key = _public_key(spki)
    # The SPKI the page sent must be the key the authenticator put in its data.
    if not attested[18 + size:].startswith(_cose_key(key)):
        raise PasskeyError("public_key")
    return Passkey(cred_id, spki, count)


def verify_assertion(pk: Passkey, *, rp_id: str, origin: str, challenge: bytes, cred_id: bytes,
                     client_data: bytes, auth_data: bytes, signature: bytes) -> int:
    """The new sign count, if the phone's `get()` answer passes every check against the stored passkey."""
    if not hmac.compare_digest(cred_id, pk.cred_id):
        raise PasskeyError("credential_id")
    _check_client_data(client_data, "webauthn.get", challenge, origin)
    count = _check_header(auth_data, rp_id, need_credential=False)
    key = _public_key(pk.spki)
    try:
        key.verify(signature, auth_data + hashlib.sha256(client_data).digest(), ec.ECDSA(hashes.SHA256()))
    except (InvalidSignature, ValueError):
        raise PasskeyError("signature") from None
    # A count that doesn't go up means a cloned key, except iCloud passkeys, which always say 0.
    if (count or pk.sign_count) and count <= pk.sign_count:
        raise PasskeyError("sign_count")
    return count


def _check_client_data(raw: bytes, kind: str, challenge: bytes, origin: str) -> None:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise PasskeyError("client_data") from None
    if not isinstance(data, dict) or data.get("type") != kind:
        raise PasskeyError("type")
    got = data.get("challenge")
    if not isinstance(got, str) or not hmac.compare_digest(got.encode(), b64url(challenge).encode()):
        raise PasskeyError("challenge")
    if data.get("origin") != origin:
        raise PasskeyError("origin")
    if data.get("crossOrigin") is True:
        raise PasskeyError("cross_origin")


def _check_header(auth_data: bytes, rp_id: str, need_credential: bool) -> int:
    if len(auth_data) < _HEADER:
        raise PasskeyError("auth_data")
    if not hmac.compare_digest(auth_data[:32], hashlib.sha256(rp_id.encode()).digest()):
        raise PasskeyError("rp_id")
    flags = auth_data[32]
    if not flags & FLAG_UP:
        raise PasskeyError("no_user_presence")
    if not flags & FLAG_UV:
        raise PasskeyError("no_user_verification")
    if need_credential and not flags & FLAG_AT:
        raise PasskeyError("auth_data")
    return int.from_bytes(auth_data[33:_HEADER], "big")


def _public_key(spki: bytes) -> ec.EllipticCurvePublicKey:
    try:
        key = serialization.load_der_public_key(spki)
    except (ValueError, UnsupportedAlgorithm):
        raise PasskeyError("public_key") from None
    if not isinstance(key, ec.EllipticCurvePublicKey) or not isinstance(key.curve, ec.SECP256R1):
        raise PasskeyError("public_key")
    return key


def _cose_key(key: ec.EllipticCurvePublicKey) -> bytes:
    numbers = key.public_numbers()
    return _COSE_HEAD + numbers.x.to_bytes(32, "big") + _COSE_Y + numbers.y.to_bytes(32, "big")
