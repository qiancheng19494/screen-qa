"""One-machine-one-key licensing (pure stdlib: HMAC-SHA256 tickets).

Table: licenses / license_events inside sqa.db
Ticket: base64url(payload).hmac   payload = {k:key, m:machine, e:exp, i:issued}
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import string
import time

import store

SECRET = os.environ.get("SQA_LICENSE_SECRET", "")
SECRET_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "license.key")
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no I/O/0/1


def secret() -> bytes:
    global SECRET
    if SECRET:
        return SECRET.encode()
    if os.path.exists(SECRET_FILE):
        return open(SECRET_FILE, "rb").read().strip()
    key = secrets.token_hex(32)
    with open(SECRET_FILE, "w", encoding="utf-8") as f:
        f.write(key)
    try:
        os.chmod(SECRET_FILE, 0o600)
    except Exception:
        pass
    SECRET = key
    return key.encode()


def init() -> None:
    con = store.connect()
    try:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS licenses (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          key TEXT UNIQUE NOT NULL,
          machine TEXT DEFAULT '',
          machine_limit INTEGER DEFAULT 1,
          note TEXT DEFAULT '',
          status TEXT DEFAULT 'new',
          created_at REAL NOT NULL,
          activated_at REAL DEFAULT 0,
          expires_at REAL DEFAULT 0,
          last_seen REAL DEFAULT 0,
          seen_count INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS license_events (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          key TEXT NOT NULL,
          ts REAL NOT NULL,
          action TEXT NOT NULL,
          machine TEXT DEFAULT '',
          ip TEXT DEFAULT '',
          detail TEXT DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_lic_machine ON licenses(machine);
        """)
        con.commit()
    finally:
        con.close()


def new_key(days: int = 365, note: str = "", machine_limit: int = 1) -> str:
    con = store.connect()
    try:
        while True:
            raw = "".join(secrets.choice(ALPHABET) for _ in range(12))
            key = "SQA-" + "-".join(raw[i:i + 4] for i in range(0, 12, 4))
            if not con.execute("select 1 from licenses where key = ?", (key,)).fetchone():
                break
        now = time.time()
        con.execute(
            "insert into licenses(key, machine_limit, note, status, created_at, expires_at)"
            " values(?,?,?,?,?,?)", (key, machine_limit, note, "new", now, now + days * 86400))
        con.commit()
        return key
    finally:
        con.close()


def _event(con, key: str, action: str, machine: str, ip: str, detail: str = "") -> None:
    con.execute("insert into license_events(key, ts, action, machine, ip, detail) values(?,?,?,?,?,?)",
                (key, time.time(), action, machine, ip, detail))


def activate(key: str, machine: str, ip: str = "") -> dict:
    key = (key or "").strip().upper()
    machine = (machine or "").strip().upper()
    if not key or not machine:
        return {"ok": False, "error": "missing key or machine"}
    con = store.connect()
    try:
        row = con.execute("select * from licenses where key = ?", (key,)).fetchone()
        if not row:
            _event(con, key, "activate-fail", machine, ip, "unknown key")
            con.commit()
            return {"ok": False, "error": "unknown key"}
        now = time.time()
        if row["status"] == "revoked":
            _event(con, key, "activate-fail", machine, ip, "revoked")
            con.commit()
            return {"ok": False, "error": "revoked"}
        if float(row["expires_at"] or 0) and float(row["expires_at"]) < now:
            _event(con, key, "activate-fail", machine, ip, "expired")
            con.commit()
            return {"ok": False, "error": "expired"}
        bound = (row["machine"] or "").strip().upper()
        if bound and bound != machine:
            _event(con, key, "activate-fail", machine, ip, "bound to other machine")
            con.commit()
            return {"ok": False, "error": "this key is bound to another machine"}
        con.execute("update licenses set machine = ?, status = 'active', activated_at = ?, last_seen = ?,"
                    " seen_count = seen_count + 1 where id = ?",
                    (machine, float(row["activated_at"] or now), now, int(row["id"])))
        _event(con, key, "activate-ok" if not bound else "reactivate", machine, ip)
        con.commit()
        exp = float(row["expires_at"] or 0)
        return {"ok": True, "key": key, "machine": machine, "expires_at": exp,
                "days_left": max(0, int((exp - now) / 86400)) if exp else 0,
                "ticket": issue_ticket(key, machine, exp)}
    finally:
        con.close()


def check(key: str, machine: str, ip: str = "") -> dict:
    key = (key or "").strip().upper()
    machine = (machine or "").strip().upper()
    con = store.connect()
    try:
        row = con.execute("select * from licenses where key = ?", (key,)).fetchone()
        now = time.time()
        if not row:
            return {"ok": False, "error": "unknown key"}
        if row["status"] == "revoked":
            return {"ok": False, "error": "revoked"}
        if (row["machine"] or "").strip().upper() != machine:
            return {"ok": False, "error": "machine mismatch"}
        exp = float(row["expires_at"] or 0)
        if exp and exp < now:
            return {"ok": False, "error": "expired", "expires_at": exp}
        con.execute("update licenses set last_seen = ?, seen_count = seen_count + 1 where id = ?",
                    (now, int(row["id"])))
        _event(con, key, "check", machine, ip)
        con.commit()
        return {"ok": True, "key": key, "expires_at": exp,
                "days_left": max(0, int((exp - now) / 86400)) if exp else 0,
                "ticket": issue_ticket(key, machine, exp)}
    finally:
        con.close()


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_ticket(key: str, machine: str, expires_at: float) -> str:
    """RS256 ticket if the private key exists, else legacy HMAC."""
    kid = "hmac"
    try:
        import licsig
        if licsig.available():
            kid = licsig.active()
    except Exception:
        licsig = None
    payload = {"k": key, "m": machine, "e": float(expires_at or 0), "i": time.time()}
    if kid != "hmac":
        payload["kid"] = kid
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    try:
        if kid != "hmac":
            return body + "." + licsig.sign(body.encode(), kid)
    except Exception:
        pass
    sig = _b64(hmac.new(secret(), body.encode(), hashlib.sha256).digest())
    return body + "." + sig


def verify_ticket(ticket: str, machine: str) -> dict:
    try:
        body, sig = (ticket or "").split(".", 1)
        try:
            p = json.loads(_unb64(body))
        except Exception:
            p = {}
        signed_ok = False
        try:
            import licsig
            kid = (p.get("kid") or "").strip().lower() or None
            if licsig.available() and licsig.verify(body.encode(), sig, kid):
                signed_ok = True
        except Exception:
            signed_ok = False
        if not signed_ok:
            want = _b64(hmac.new(secret(), body.encode(), hashlib.sha256).digest())
            if not hmac.compare_digest(sig, want):
                return {"ok": False, "error": "bad signature"}
        if (p.get("m") or "").strip().upper() != (machine or "").strip().upper():
            return {"ok": False, "error": "machine mismatch"}
        exp = float(p.get("e") or 0)
        if exp and exp < time.time():
            return {"ok": False, "error": "expired"}
        return {"ok": True, "key": p.get("k"), "expires_at": exp}
    except Exception as exc:
        return {"ok": False, "error": "bad ticket: %s" % exc}


def list_licenses(limit: int = 200) -> list[dict]:
    con = store.connect()
    try:
        rows = con.execute("select * from licenses order by id desc limit ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def inspect(key: str, machine: str = "", ip: str = "") -> dict:
    """Read-only status for the web license center / admin console.

    Never returns a ticket, so it is safe to expose on a public page: a caller
    who already knows the key learns only expiry and whether *their* machine is
    the bound one.  The bound machine code is masked.
    """
    key = (key or "").strip().upper()
    machine = (machine or "").strip().upper()
    if not key:
        return {"ok": False, "error": "missing key"}
    con = store.connect()
    try:
        row = con.execute("select * from licenses where key = ?", (key,)).fetchone()
        now = time.time()
        if not row:
            return {"ok": False, "error": "unknown key"}
        exp = float(row["expires_at"] or 0)
        bound = (row["machine"] or "").strip().upper()
        if row["status"] == "revoked":
            state = "revoked"
        elif exp and exp < now:
            state = "expired"
        elif bound:
            state = "active"
        else:
            state = "new"
        return {
            "ok": True,
            "key": key,
            "status": state,
            "expires_at": exp,
            "days_left": max(0, int((exp - now) / 86400)) if exp else 0,
            "bound": bool(bound),
            "machine_match": bool(bound) and bound == machine,
            "machine_hint": (bound[:4] + "-****-" + bound[-4:]) if len(bound) >= 8 else "",
            "seen_count": int(row["seen_count"] or 0),
            "last_seen": float(row["last_seen"] or 0),
        }
    finally:
        con.close()


def events(key: str, limit: int = 30) -> list[dict]:
    """Activation / check / revoke audit trail for one key (newest first)."""
    key = (key or "").strip().upper()
    con = store.connect()
    try:
        rows = con.execute(
            "select ts, action, machine, ip, detail from license_events"
            " where key = ? order by id desc limit ?", (key, max(1, min(200, int(limit))))).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def revoke(key: str, ip: str = "") -> bool:
    key = (key or "").strip().upper()
    con = store.connect()
    try:
        cur = con.execute("update licenses set status = 'revoked' where key = ?", (key,))
        if cur.rowcount > 0:
            _event(con, key, "revoke", "", ip, "revoked by admin")
        con.commit()
        return cur.rowcount > 0
    finally:
        con.close()

def rebind(key: str, machine: str = "", ip: str = "") -> dict:
    """Move a key to another machine, or clear the binding when machine is empty.

    A pre-bound machine is marked active right away (the desktop client still
    has to activate once on that machine to fetch its ticket).
    """
    key = (key or "").strip().upper()
    con = store.connect()
    try:
        row = con.execute("select * from licenses where key = ?", (key,)).fetchone()
        if not row:
            return {"ok": False, "error": "unknown key"}
        m = (machine or "").strip().upper()
        con.execute("update licenses set machine = ?, activated_at = null, "
                    "status = ? where key = ?", (m, "active" if m else "new", key))
        con.execute("insert into license_events(key, ts, action, machine, ip, detail) "
                    "values (?, ?, 'rebind', ?, ?, ?)",
                    (key, time.time(), (machine or "").strip().upper(), ip, "rebind by admin"))
        con.commit()
        return {"ok": True, "key": key, "machine": (machine or "").strip().upper()}
    finally:
        con.close()


def extend(key: str, days: int = 30, ip: str = "") -> dict:
    """Push the expiry date forward by `days` (from now or current expiry)."""
    key = (key or "").strip().upper()
    con = store.connect()
    try:
        row = con.execute("select * from licenses where key = ?", (key,)).fetchone()
        if not row:
            return {"ok": False, "error": "unknown key"}
        base = float(row["expires_at"] or 0) or time.time()
        exp = max(base, time.time()) + max(1, int(days)) * 86400
        con.execute("update licenses set expires_at = ? where key = ?", (exp, key))
        con.execute("insert into license_events(key, ts, action, machine, ip, detail) "
                    "values (?, ?, 'extend', ?, ?, ?)",
                    (key, time.time(), row["machine"] or "", ip, "+%d days" % int(days)))
        con.commit()
        return {"ok": True, "key": key, "expires_at": exp,
                "days_left": int((exp - time.time()) // 86400)}
    finally:
        con.close()
