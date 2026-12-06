"""Unit tests for the one-machine-one-key licensing layer.

Run from server/:  python3 -m unittest -v test_licensing

The tests use a throwaway SQLite file and an explicit HMAC secret so they
never touch sqa.db, license.key or any live data.
"""
from __future__ import annotations

import os
import pathlib
import re
import sys
import tempfile
import time
import unittest

_TMP = tempfile.TemporaryDirectory(prefix="sqa-test-")
os.environ["SQA_DB"] = os.path.join(_TMP.name, "test.db")
os.environ["SQA_LICENSE_SECRET"] = "unit-test-secret"

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import licensing  # noqa: E402  (import after env is set)
import store  # noqa: E402

KEY_RE = re.compile(r"^SQA(?:-[A-Z0-9]{4}){3}$")
MACHINE_RE = re.compile(r"^[A-Z0-9]{4}(?:-[A-Z0-9]{4}){3}$")


class LicensingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        licensing.init()
        # licensing.init() only creates license tables; the store schema is
        # independent, so make sure the DB file is writable.
        assert store.DB_PATH.parent.exists()

    def _new(self, days=30, note="unit"):
        key = licensing.new_key(days=days, note=note)
        self.assertRegex(key, KEY_RE)
        return key

    def test_key_and_machine_formats(self):
        key = self._new()
        self.assertTrue(KEY_RE.fullmatch(key))
        self.assertEqual(len(key), 18)
        self.assertRegex("ABCD-EFGH-JKLM-NPQR", MACHINE_RE)
        self.assertEqual(len("ABCD-EFGH-JKLM-NPQR"), 19)
        # alphabet excludes ambiguous characters
        self.assertNotRegex(key.replace("SQA-", "").replace("-", ""), r"[IO01]")

    def test_activate_then_check(self):
        key = self._new(days=30)
        m1 = "ABCD-EFGH-JKLM-NPQR"

        r = licensing.inspect(key)
        self.assertEqual(r["status"], "new")
        self.assertFalse(r["bound"])

        r = licensing.activate(key, m1, ip="1.2.3.4")
        self.assertTrue(r["ok"])
        self.assertEqual(r["machine"], m1)
        self.assertGreater(r["expires_at"], time.time() + 29 * 86400)
        self.assertIn(".", r["ticket"])

        r = licensing.inspect(key, m1)
        self.assertEqual(r["status"], "active")
        self.assertTrue(r["machine_match"])
        self.assertIn("****", r["machine_hint"])

        r = licensing.check(key, m1, ip="1.2.3.4")
        self.assertTrue(r["ok"])
        self.assertIn(".", r["ticket"])

        # another machine can neither activate nor check
        self.assertEqual(licensing.check(key, "ZZZZ-ZZZZ-ZZZZ-ZZZZ")["error"], "machine mismatch")
        self.assertEqual(licensing.activate(key, "ZZZZ-ZZZZ-ZZZZ-ZZZZ")["error"],
                         "this key is bound to another machine")

        actions = [e["action"] for e in licensing.events(key)]
        self.assertIn("activate-ok", actions)
        self.assertIn("check", actions)
        self.assertIn("activate-fail", actions)

    def test_rebind_then_activate_other_machine(self):
        key = self._new()
        m1, m2 = "ABCD-EFGH-JKLM-NPQR", "ZZZZ-YYYY-XXXX-WWWW"
        licensing.activate(key, m1)

        r = licensing.rebind(key, m2, ip="1.2.3.4")
        self.assertTrue(r["ok"])
        self.assertEqual(r["machine"], m2)

        # A pre-bound machine is active immediately; the client still activates
        # once on that machine to fetch a fresh ticket.
        r = licensing.inspect(key, m2)
        self.assertEqual(r["status"], "active")
        self.assertTrue(r["machine_match"])
        self.assertEqual(licensing.inspect(key, m1)["machine_match"], False)

        r = licensing.activate(key, m2)
        self.assertTrue(r["ok"])
        self.assertEqual(licensing.check(key, m1)["error"], "machine mismatch")

    def test_rebind_clears_binding(self):
        key = self._new()
        licensing.activate(key, "ABCD-EFGH-JKLM-NPQR")
        r = licensing.rebind(key, "")
        self.assertTrue(r["ok"])
        r = licensing.inspect(key)
        self.assertEqual(r["status"], "new")
        row = [l for l in licensing.list_licenses() if l["key"] == key][0]
        self.assertEqual(row["status"], "new")
        self.assertFalse(r["bound"])

    def test_extend_pushes_expiry(self):
        key = self._new(days=10)
        before = licensing.inspect(key)["expires_at"]
        r = licensing.extend(key, 7, ip="1.2.3.4")
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["expires_at"], before + 7 * 86400, delta=5)
        self.assertEqual([e["action"] for e in licensing.events(key)][0], "extend")

    def test_revoke(self):
        key = self._new()
        m1 = "ABCD-EFGH-JKLM-NPQR"
        licensing.activate(key, m1)
        self.assertTrue(licensing.revoke(key, ip="1.2.3.4"))

        self.assertEqual(licensing.activate(key, m1)["error"], "revoked")
        self.assertEqual(licensing.check(key, m1)["error"], "revoked")
        self.assertEqual(licensing.inspect(key)["status"], "revoked")
        row = [l for l in licensing.list_licenses() if l["key"] == key][0]
        self.assertEqual(row["status"], "revoked")
        self.assertIn("revoke", [e["action"] for e in licensing.events(key)])

    def test_expired(self):
        key = self._new()
        m1 = "ABCD-EFGH-JKLM-NPQR"
        licensing.activate(key, m1)
        con = store.connect()
        try:
            con.execute("update licenses set expires_at = ? where key = ?", (time.time() - 60, key))
            con.commit()
        finally:
            con.close()
        self.assertEqual(licensing.activate(key, m1)["error"], "expired")
        self.assertEqual(licensing.check(key, m1)["error"], "expired")
        self.assertEqual(licensing.inspect(key)["status"], "expired")

    def test_unknown_or_missing(self):
        self.assertEqual(licensing.activate("", "ABCD-EFGH-JKLM-NPQR")["error"],
                         "missing key or machine")
        self.assertEqual(licensing.activate("SQA-AAAA-BBBB-CCCC", "ABCD-EFGH-JKLM-NPQR")["error"],
                         "unknown key")
        self.assertEqual(licensing.check("SQA-AAAA-BBBB-CCCC", "ABCD-EFGH-JKLM-NPQR")["error"],
                         "unknown key")
        self.assertFalse(licensing.revoke("SQA-AAAA-BBBB-CCCC"))
        self.assertEqual(licensing.extend("SQA-AAAA-BBBB-CCCC", 5)["error"], "unknown key")

    def test_ticket_signature(self):
        key = self._new()
        m1 = "ABCD-EFGH-JKLM-NPQR"
        ticket = licensing.issue_ticket(key, m1, time.time() + 3600)
        body, sig = ticket.split(".", 1)
        try:
            import licsig
            available = licsig.available()
        except Exception:
            available = False
        if available:
            self.assertTrue(licsig.verify(body.encode(), sig))
            self.assertFalse(licsig.verify((body + "x").encode(), sig))
            self.assertFalse(licsig.verify(body.encode(), "00" * 32))
        else:
            self.assertTrue(licensing.verify_ticket(ticket, m1)["ok"])
            self.assertFalse(licensing.verify_ticket(ticket, "ZZZZ-ZZZZ-ZZZZ-ZZZZ")["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
