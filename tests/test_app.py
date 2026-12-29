import os
import re
import tempfile
import unittest
from pathlib import Path

# app は import 時に Store を作るため、先に一時ファイルを指す
_tmp = tempfile.mkdtemp()
os.environ["DATA_FILE"] = str(Path(_tmp) / "data.yaml")
os.environ["EMAIL_DOMAIN"] = "example.com"

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import yaml  # noqa: E402

from app import Store, ValidationError, normalize_base_path  # noqa: E402

UUID_V4_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}@example\.com$"
)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = Path(self.dir) / "data.yaml"
        self.store = Store(self.path, domain="example.com")

    def test_suggestion_is_uuid_v4_at_domain(self):
        self.assertRegex(self.store.suggest_email(), UUID_V4_RE)

    def test_suggestion_avoids_existing(self):
        suggestion = self.store.suggest_email()
        self.store.create_entry(
            {"service": "A", "email": suggestion, "memo": ""}
        )
        self.assertNotEqual(self.store.suggest_email(), suggestion)

    def test_create_and_yaml_roundtrip(self):
        entry = self.store.create_entry(
            {
                "service": "テストサービス",
                "email": "abc@example.com",
                "memo": "1行目\n2行目",
            }
        )
        on_disk = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        self.assertNotIn("settings", on_disk)
        self.assertEqual(on_disk["entries"][0]["service"], "テストサービス")
        self.assertEqual(on_disk["entries"][0]["memo"], "1行目\n2行目")

        reloaded = Store(self.path, domain="other.example.org")
        entries = reloaded.list_entries()
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["id"], entry["id"])
        # ドメインはコンストラクタ（環境変数）で決まる
        self.assertEqual(reloaded.domain, "other.example.org")
        self.assertTrue(
            reloaded.suggest_email().endswith("@other.example.org")
        )

    def test_duplicate_email_rejected_case_insensitive(self):
        self.store.create_entry(
            {"service": "A", "email": "x@example.com", "memo": ""}
        )
        with self.assertRaises(ValidationError):
            self.store.create_entry(
                {"service": "B", "email": "X@example.com", "memo": ""}
            )

    def test_update_and_delete(self):
        entry = self.store.create_entry(
            {"service": "A", "email": "x@example.com", "memo": ""}
        )
        updated = self.store.update_entry(
            entry["id"],
            {"service": "A2", "email": "y@example.com", "memo": "m"},
        )
        self.assertEqual(updated["service"], "A2")
        self.assertIsNone(
            self.store.update_entry(
                "missing", {"service": "B", "email": "z@example.com", "memo": ""}
            )
        )
        deleted = self.store.delete_entry(entry["id"])
        self.assertEqual(deleted["id"], entry["id"])
        self.assertIsNone(self.store.delete_entry(entry["id"]))
        self.assertEqual(self.store.list_entries(), [])

    def test_search(self):
        self.store.create_entry(
            {"service": "Alpha", "email": "a@example.com", "memo": "メモ1"}
        )
        self.store.create_entry(
            {"service": "Beta", "email": "b@example.com", "memo": ""}
        )
        self.assertEqual(len(self.store.list_entries("alpha")), 1)
        self.assertEqual(len(self.store.list_entries("メモ1")), 1)
        self.assertEqual(len(self.store.list_entries("example.com")), 2)
        self.assertEqual(len(self.store.list_entries("gamma")), 0)

    def test_validation(self):
        with self.assertRaises(ValidationError):
            self.store.create_entry({"service": "", "email": "a@example.com"})
        with self.assertRaises(ValidationError):
            self.store.create_entry({"service": "A", "email": "not-an-email"})
        with self.assertRaises(ValidationError):
            Store(self.path, domain="not a domain")


    def test_normalize_base_path(self):
        self.assertEqual(normalize_base_path(""), "")
        self.assertEqual(normalize_base_path("/"), "")
        self.assertEqual(normalize_base_path("/aliaslist"), "/aliaslist")
        self.assertEqual(normalize_base_path("aliaslist/"), "/aliaslist")
        self.assertEqual(normalize_base_path("/a/b-c_d"), "/a/b-c_d")
        for bad in ("/a b", "/../etc", "/a/../b", "http://x/y"):
            with self.assertRaises(ValueError):
                normalize_base_path(bad)


if __name__ == "__main__":
    unittest.main()
