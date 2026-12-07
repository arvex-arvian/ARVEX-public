"""Face ID passkey checks (#14), against a software ES256 authenticator: no phone needed."""

import hashlib
import json
import os

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from arvex.passkey import (
    ES256,
    FLAG_AT,
    FLAG_UP,
    FLAG_UV,
    MAX_FIELD,
    Passkey,
    PasskeyError,
    b64url,
    creation_options,
    from_b64url,
    verify_assertion,
    verify_registration,
)

RP_ID = "pc.tail1234.ts.net"
ORIGIN = f"https://{RP_ID}"


class FakeAuthenticator:
    """A platform authenticator in software: one P-256 key, a counter, and knobs to break each check."""

    def __init__(self, counter=0, step=0):
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.cred_id = os.urandom(16)
        self.counter, self.step = counter, step  # step 0: an iCloud passkey that always says 0

    def spki(self):
        return self.key.public_key().public_bytes(serialization.Encoding.DER,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo)

    def cose(self):
        n = self.key.public_key().public_numbers()
        return (bytes.fromhex("a5010203262001215820") + n.x.to_bytes(32, "big") + bytes.fromhex("225820")
                + n.y.to_bytes(32, "big"))

    @staticmethod
    def client_data(kind, challenge, origin=ORIGIN, **extra):
        return json.dumps({"type": kind, "challenge": b64url(challenge), "origin": origin, **extra}).encode()

    def auth_data(self, flags, rp_id=RP_ID, extra=b""):
        return hashlib.sha256(rp_id.encode()).digest() + bytes([flags]) + self.counter.to_bytes(4, "big") + extra

    def create(self, challenge, *, flags=FLAG_UP | FLAG_UV | FLAG_AT, rp_id=RP_ID, origin=ORIGIN,
               kind="webauthn.create", cose=None, cred_id=None, alg=ES256):
        attested = bytes(16) + len(self.cred_id).to_bytes(2, "big") + self.cred_id + (cose or self.cose())
        return {"cred_id": b64url(cred_id or self.cred_id),
                "client_data": b64url(self.client_data(kind, challenge, origin)),
                "auth_data": b64url(self.auth_data(flags, rp_id, attested)), "spki": b64url(self.spki()), "alg": alg}

    def get(self, challenge, *, flags=FLAG_UP | FLAG_UV, rp_id=RP_ID, origin=ORIGIN, kind="webauthn.get",
            signer=None, cross_origin=False):
        self.counter += self.step
        extra = {"crossOrigin": True} if cross_origin else {}
        client = self.client_data(kind, challenge, origin, **extra)
        auth = self.auth_data(flags, rp_id)
        signature = (signer or self.key).sign(auth + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return {"cred_id": b64url(self.cred_id), "client_data": b64url(client), "auth_data": b64url(auth),
                "signature": b64url(signature)}


def register(auth, challenge, answer):
    return verify_registration(rp_id=RP_ID, origin=ORIGIN, challenge=challenge, alg=answer["alg"],
                               client_data=from_b64url(answer["client_data"]),
                               auth_data=from_b64url(answer["auth_data"]),
                               spki=from_b64url(answer["spki"]), cred_id=from_b64url(answer["cred_id"]))


def check(pk, challenge, answer):
    return verify_assertion(pk, rp_id=RP_ID, origin=ORIGIN, challenge=challenge,
                            cred_id=from_b64url(answer["cred_id"]), client_data=from_b64url(answer["client_data"]),
                            auth_data=from_b64url(answer["auth_data"]), signature=from_b64url(answer["signature"]))


def registered(auth):
    challenge = os.urandom(32)
    return register(auth, challenge, auth.create(challenge))


def test_options_ask_for_es256_a_platform_key_and_face_id():
    options = creation_options(RP_ID, b"\x01" * 16, b"\x02" * 32)
    assert options["rp"]["id"] == RP_ID and options["pubKeyCredParams"] == [{"type": "public-key", "alg": -7}]
    assert options["authenticatorSelection"]["userVerification"] == "required"
    assert options["authenticatorSelection"]["authenticatorAttachment"] == "platform"
    assert options["attestation"] == "none" and from_b64url(options["challenge"]) == b"\x02" * 32


def test_a_good_registration_keeps_the_id_key_and_count():
    auth = FakeAuthenticator(counter=3)
    pk = registered(auth)
    assert pk == Passkey(auth.cred_id, auth.spki(), 3)
    assert Passkey.from_json(pk.to_json(b"h")) == pk
    assert set(pk.to_json(b"h")) == {"cred_id", "spki", "sign_count", "user_handle"}


@pytest.mark.parametrize(("knobs", "reason"), [
    ({"kind": "webauthn.get"}, "type"),
    ({"origin": "https://evil.ts.net"}, "origin"),
    ({"rp_id": "evil.ts.net"}, "rp_id"),
    ({"flags": FLAG_UP | FLAG_AT}, "no_user_verification"),
    ({"flags": FLAG_UV | FLAG_AT}, "no_user_presence"),
    ({"flags": FLAG_UP | FLAG_UV}, "auth_data"),
    ({"alg": -257}, "algorithm"),
    ({"cred_id": b"another id"}, "credential_id"),
    ({"cose": FakeAuthenticator().cose()}, "public_key"),  # the SPKI sent isn't the key in the authenticator data
])
def test_a_bad_registration_is_refused(knobs, reason):
    auth, challenge = FakeAuthenticator(), os.urandom(32)
    with pytest.raises(PasskeyError) as caught:
        register(auth, challenge, auth.create(challenge, **knobs))
    assert caught.value.reason == reason


def test_a_registration_for_another_challenge_is_refused():
    auth = FakeAuthenticator()
    with pytest.raises(PasskeyError, match="challenge"):
        register(auth, os.urandom(32), auth.create(os.urandom(32)))


def test_a_good_assertion_passes_and_returns_the_new_count():
    auth = FakeAuthenticator(counter=1, step=1)
    pk = registered(auth)
    challenge = os.urandom(32)
    assert check(pk, challenge, auth.get(challenge)) == 2


def test_an_icloud_passkey_that_always_says_zero_still_passes():
    auth = FakeAuthenticator()
    pk = registered(auth)
    for _ in range(2):
        challenge = os.urandom(32)
        assert check(pk, challenge, auth.get(challenge)) == 0


@pytest.mark.parametrize(("knobs", "reason"), [
    ({"kind": "webauthn.create"}, "type"),
    ({"origin": "https://evil.ts.net"}, "origin"),
    ({"origin": "http://pc.tail1234.ts.net"}, "origin"),
    ({"rp_id": "evil.ts.net"}, "rp_id"),
    ({"flags": FLAG_UP}, "no_user_verification"),
    ({"flags": FLAG_UV}, "no_user_presence"),
    ({"signer": ec.generate_private_key(ec.SECP256R1())}, "signature"),
    ({"cross_origin": True}, "cross_origin"),
])
def test_a_bad_assertion_is_refused(knobs, reason):
    auth = FakeAuthenticator()
    pk = registered(auth)
    challenge = os.urandom(32)
    with pytest.raises(PasskeyError) as caught:
        check(pk, challenge, auth.get(challenge, **knobs))
    assert caught.value.reason == reason


def test_an_assertion_over_another_challenge_is_refused():
    auth = FakeAuthenticator()
    pk = registered(auth)
    with pytest.raises(PasskeyError, match="challenge"):
        check(pk, os.urandom(32), auth.get(os.urandom(32)))


def test_a_tampered_authenticator_data_breaks_the_signature():
    auth = FakeAuthenticator()
    pk = registered(auth)
    challenge = os.urandom(32)
    answer = auth.get(challenge)
    raw = bytearray(from_b64url(answer["auth_data"]))
    raw[-1] ^= 1  # bump the counter byte after signing
    with pytest.raises(PasskeyError, match="signature"):
        check(pk, challenge, {**answer, "auth_data": b64url(bytes(raw))})


def test_a_replayed_assertion_with_a_counter_that_did_not_go_up_is_refused():
    auth = FakeAuthenticator(counter=5, step=1)
    pk = registered(auth)
    challenge = os.urandom(32)
    answer = auth.get(challenge)
    count = check(pk, challenge, answer)
    with pytest.raises(PasskeyError, match="sign_count"):
        check(Passkey(pk.cred_id, pk.spki, count), challenge, answer)


def test_another_credential_is_refused():
    auth = FakeAuthenticator()
    pk = registered(auth)
    challenge = os.urandom(32)
    with pytest.raises(PasskeyError, match="credential_id"):
        check(pk, challenge, {**auth.get(challenge), "cred_id": b64url(b"someone else")})


@pytest.mark.parametrize("text", [None, 5, "", "has spaces", "a+b/c", "A" * (MAX_FIELD + 1)])
def test_fields_must_be_short_base64url(text):
    with pytest.raises(PasskeyError, match="bad_field"):
        from_b64url(text)


def test_a_damaged_stored_passkey_reads_as_none():
    assert Passkey.from_json({"cred_id": "!!", "spki": "AA", "sign_count": 0}) is None
    assert Passkey.from_json({"cred_id": "AA", "spki": "AA"}) is None
    assert Passkey.from_json("nope") is None


def test_an_error_carries_the_reason_only():
    auth = FakeAuthenticator()
    pk = registered(auth)
    challenge = os.urandom(32)
    answer = auth.get(challenge, signer=ec.generate_private_key(ec.SECP256R1()))
    with pytest.raises(PasskeyError) as caught:
        check(pk, challenge, answer)
    assert str(caught.value) == "signature" and answer["signature"] not in repr(caught.value)
