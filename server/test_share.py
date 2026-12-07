"""Unit tests for answer sharing snapshots.

Run from server/:  python3 -m unittest -v test_share
"""
from __future__ import annotations

import os
import pathlib
import sys
import tempfile
import unittest

_TMP = tempfile.TemporaryDirectory(prefix="sqa-share-test-")
os.environ["SQA_DB"] = os.path.join(_TMP.name, "test.db")
os.environ["SQA_LICENSE_SECRET"] = "unit-test-secret"

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import store  # noqa: E402  (import after env is set)


class ShareTest(unittest.TestCase):
    def setUp(self) -> None:
        store.init()

    def test_create_and_get(self):
        sid = store.create_share("求 $\\frac12$ 的值", "答案是 $\\frac12$", "0.5", "deepseek-chat")
        self.assertTrue(sid and len(sid) == 10 and all(c in "0123456789abcdef" for c in sid))
        got = store.get_share(sid)
        self.assertEqual(got["question"], "求 $\\frac12$ 的值")
        self.assertEqual(got["answer"], "答案是 $\\frac12$")
        self.assertEqual(got["fill"], "0.5")
        self.assertEqual(got["model"], "deepseek-chat")
        self.assertEqual(got["views"], 1)

    def test_views_increment(self):
        sid = store.create_share("题目内容", "答案内容")
        self.assertEqual(store.get_share(sid)["views"], 1)
        self.assertEqual(store.get_share(sid)["views"], 2)
        self.assertEqual(store.get_share(sid)["views"], 3)

    def test_unknown_and_invalid(self):
        self.assertIsNone(store.get_share("deadbeef00"))
        self.assertIsNone(store.get_share(""))
        self.assertIsNone(store.get_share("../../etc/passwd"))
        self.assertIsNone(store.get_share("zzzzzz"))

    def test_truncation(self):
        sid = store.create_share("x" * 30000, "y" * 30000, "f" * 5000, "m" * 100)
        got = store.get_share(sid)
        self.assertEqual(len(got["question"]), 20000)
        self.assertEqual(len(got["answer"]), 20000)
        self.assertEqual(len(got["fill"]), 2000)
        self.assertEqual(len(got["model"]), 40)


if __name__ == "__main__":
    unittest.main()
