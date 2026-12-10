"""Offline verifier for license tickets (RS256 / PKCS#1 v1.5, SHA-256).

Only public numbers live here; the private key stays in server/license_priv.json.
"""
from __future__ import annotations

import hashlib
import json
import time

PUB_KEYS = [
    {"id": "old", "n": 20427024475805347526728815962544223556158163190261975473439896355658228645092122150247782292209517643600651679397939464324849554143927866381314109330550632505768400517266598239265284409458358173295623796001614847491745227086222927089500200544474354718128629693197875037141052505245614406715242547802300478443544221918028611700056109912304205549067935543406054466121153842265137021880130106171803530134485606700626987904133267181807288565167442395958139931634785343108498732548649885106098158783121531490409084812803550495189522002003416073334258426452869768900409391101843209651160271770851833532086021635606797959353, "e": 65537},
    {"id": "new", "n": 20906770521309391057518390182845450952531470707550495215168822851241887040276445893921693355343931912449958971171318868939640503264975800911742321796054499996452444159095634676354631405625170312136716309068971129379062825100376911314974841847084875533974909198711862957496090379831285180926870659358485686996778801177167930380047660330106912914748591293245978083857393996114129223579821730811544066455913976434894378723397044697378163865350047753662072045126792686158520650889484004810671788623001442553499810750708557844977002331410180031931658015909160816929729819806451651991856736120739976229796949609158628496177, "e": 65537},
]
PUB_N = PUB_KEYS[1]["n"]
PUB_E = 65537
DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _em(message: bytes, k: int) -> bytes:
    t = DIGEST_INFO + hashlib.sha256(message).digest()
    return b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t


def _check(body: str, sig_hex: str, n: int, e: int) -> bytes:
    k = (n.bit_length() + 7) // 8
    got = pow(int(sig_hex, 16), e, n).to_bytes(k, "big")
    want = DIGEST_INFO + hashlib.sha256(body.encode()).digest()
    return got, b"\x00\x01" + b"\xff" * (k - len(want) - 3) + b"\x00" + want


def verify_ticket(ticket: str, machine: str) -> dict:
    try:
        body, sig_hex = (ticket or "").split(".", 1)
    except ValueError:
        return {"ok": False, "error": "bad ticket"}
    try:
        payload = json.loads(_b64d(body))
    except Exception:
        payload = {}
    kid = (payload.get("kid") or "").strip().lower()
    order = sorted(PUB_KEYS, key=lambda k: 0 if (kid and k["id"] == kid) else 1)
    last_err = "bad signature"
    for key in order:
        try:
            got, want = _check(body, sig_hex, key["n"], key["e"])
        except Exception as exc:  # noqa: BLE001
            last_err = "bad ticket: %s" % exc
            continue
        if got == want:
            if (payload.get("m") or "").strip().upper() != (machine or "").strip().upper():
                return {"ok": False, "error": "machine mismatch"}
            exp = float(payload.get("e") or 0)
            if exp and exp < time.time():
                return {"ok": False, "error": "expired"}
            return {"ok": True, "key": payload.get("k"), "expires_at": exp, "kid": key["id"]}
    return {"ok": False, "error": last_err}


def _b64d(text: str) -> bytes:
    import base64
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)
