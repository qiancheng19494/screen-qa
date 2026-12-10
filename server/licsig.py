"""RSA PKCS#1 v1.5 (SHA-256) ticket signing -- pure stdlib.

Private key lives in server/license_priv.json (gitignored). Public numbers are
embedded in the desktop client (screen-qa/licensing.py).
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIV_PATHS = {
    "old": HERE / "license_priv.json",
    "new": HERE / "new-license_priv.json",
}
DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _key(name: str = None):
    name = name or active()
    path = PRIV_PATHS.get(name)
    if not path or not path.exists():
        raise FileNotFoundError("license key missing: %s" % name)
    data = json.loads(path.read_text(encoding="utf-8"))
    return int(data["n"]), int(data["e"]), int(data["d"])


def available(name: str = None) -> bool:
    if name:
        return PRIV_PATHS.get(name, Path("/nonexistent")).exists()
    return any(p.exists() for p in PRIV_PATHS.values())


def kids():
    return [n for n, p in PRIV_PATHS.items() if p.exists()]


def active() -> str:
    """SQA_LICENSE_KEY=old|new；默认 old（切换前线上仍签旧票）。"""
    want = (os.environ.get("SQA_LICENSE_KEY") or "old").strip().lower()
    if want in PRIV_PATHS and PRIV_PATHS[want].exists():
        return want
    for n in ("old", "new"):
        if PRIV_PATHS[n].exists():
            return n
    return "old"


def _em(message: bytes, k: int) -> bytes:
    t = DIGEST_INFO + hashlib.sha256(message).digest()
    if k < len(t) + 11:
        raise ValueError("modulus too short")
    return b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t


def sign(message: bytes, kid: str = None) -> str:
    n, e, d = _key(kid)
    k = (n.bit_length() + 7) // 8
    sig = pow(int.from_bytes(_em(message, k), "big"), d, n)
    return sig.to_bytes(k, "big").hex()


def verify(message: bytes, sig_hex: str, kid: str = None) -> bool:
    names = [kid] if kid in PRIV_PATHS else kids()
    try:
        sig = int(sig_hex, 16)
    except ValueError:
        return False
    for name in names:
        if not PRIV_PATHS[name].exists():
            continue
        n, e, _ = _key(name)
        k = (n.bit_length() + 7) // 8
        try:
            got = pow(sig, e, n).to_bytes(k, "big")
        except Exception:  # noqa: BLE001
            continue
        if got == _em(message, k):
            return True
    return False
