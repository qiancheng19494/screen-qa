"""Offline verifier for license tickets (RS256 / PKCS#1 v1.5, SHA-256).

Only public numbers live here; the private key stays in server/license_priv.json.
"""
from __future__ import annotations

import hashlib
import json
import time

PUB_N = 20906770521309391057518390182845450952531470707550495215168822851241887040276445893921693355343931912449958971171318868939640503264975800911742321796054499996452444159095634676354631405625170312136716309068971129379062825100376911314974841847084875533974909198711862957496090379831285180926870659358485686996778801177167930380047660330106912914748591293245978083857393996114129223579821730811544066455913976434894378723397044697378163865350047753662072045126792686158520650889484004810671788623001442553499810750708557844977002331410180031931658015909160816929729819806451651991856736120739976229796949609158628496177
PUB_E = 65537
DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _em(message: bytes, k: int) -> bytes:
    t = DIGEST_INFO + hashlib.sha256(message).digest()
    return b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t


def verify_ticket(ticket: str, machine: str) -> dict:
    try:
        body, sig_hex = (ticket or "").split(".", 1)
        k = (PUB_N.bit_length() + 7) // 8
        got = pow(int(sig_hex, 16), PUB_E, PUB_N).to_bytes(k, "big")
        if got != _em(body.encode(), k):
            return {"ok": False, "error": "bad signature"}
        payload = json.loads(_b64d(body))
        if (payload.get("m") or "").strip().upper() != (machine or "").strip().upper():
            return {"ok": False, "error": "machine mismatch"}
        exp = float(payload.get("e") or 0)
        if exp and exp < time.time():
            return {"ok": False, "error": "expired"}
        return {"ok": True, "key": payload.get("k"), "expires_at": exp}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": "bad ticket: %s" % exc}


def _b64d(text: str) -> bytes:
    import base64
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)
