"""CSV round trip and rejection gates on isolated fixture data."""

import csv
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from game_loc_kit import translation_csv as exchange
from game_loc_kit import translation_review as review


class CSVChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.relative = "Test_USen/dialog.msbt.json"
        contract = self.root / review.CONTRACT
        contract.parent.mkdir(parents=True)
        contract.write_text("fixture contract", encoding="utf-8")
        data = {
            "archive": "Test_EUen",
            "entries": [
                {"label": "001", "src": 'Hello, "friend"!\n{TAG:0000}\ue0a0', "dst": "Cũ"},
                {"label": "002", "src": "Neighbor", "dst": "Bên cạnh"},
                {"label": "003", "src": "", "dst": ""},
            ],
        }
        review.write(self.root / "raw" / self.relative, data)
        review.write(self.root / "translated" / self.relative, data)
        self.package = self.root / "exchange"
        exchange.export(self.root, self.package)
        self.rows = list(exchange.csv_rows(self.package / "all.csv"))
        self.rows[0].update(
            proposal='Chào, "bạn"!\n{TAG:0000}\ue0a0',
            status="approved",
            reviewer="fixture",
            speaker="NPC",
            listener="Player",
            situation="greeting",
            context_evidence="fixture scene",
        )

    def save(self):
        path = self.root / "edited.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=exchange.FIELDS)
            writer.writeheader()
            writer.writerows(self.rows)
        return path

    def merge(self, apply=False):
        return exchange.merge(
            self.root, self.package / "manifest.json", [self.save()], self.root / "packets", apply
        )

    def test_round_trip_multiline_quotes_label_and_apply(self):
        self.assertEqual(self.rows[0]["label"], "001")
        self.assertIn('"friend"!\n', self.rows[0]["source"])
        result = self.merge(apply=True)
        self.assertEqual(result["changed_rows"], 1)
        target = review.read(self.root / "translated" / self.relative)
        self.assertEqual(target["entries"][0]["dst"], self.rows[0]["proposal"])
        ledger = review.read(self.root / "docs/quality/translation_review_ledger.json")
        record = ledger[self.relative + ":001"]
        self.assertEqual(record["dst_sha256"], review.digest(self.rows[0]["proposal"]))
        self.assertTrue(review.context_dependencies_current(self.root, record))

    def test_staging_leaves_translation_unchanged(self):
        self.merge()
        target = review.read(self.root / "translated" / self.relative)
        self.assertEqual(target["entries"][0]["dst"], "Cũ")
        self.assertFalse((self.root / "docs/quality/translation_review_ledger.json").exists())

    def test_bad_tag_or_glyph_or_missing_evidence_rejected(self):
        for field, value in [
            ("proposal", "Chào!\ue0a0"),
            ("proposal", "Chào!{TAG:0000}"),
            ("context_evidence", ""),
        ]:
            original = self.rows[0][field]
            self.rows[0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.merge(apply=True)
            self.rows[0][field] = original
            self.assertFalse((self.root / "packets").exists())

    def test_duplicate_and_immutable_edit_rejected(self):
        self.rows.append(dict(self.rows[0]))
        with self.assertRaises(ValueError):
            self.merge()
        self.rows.pop()
        self.rows[0]["source"] = "Edited source"
        with self.assertRaises(ValueError):
            self.merge()

    def test_stale_neighbor_rejected(self):
        path = self.root / "translated" / self.relative
        data = review.read(path)
        data["entries"][1]["dst"] = "Changed context"
        review.write(path, data)
        with self.assertRaises(ValueError):
            self.merge()

    def test_split_preserves_all_rows(self):
        result = exchange.split(self.package / "all.csv", self.root / "parts", 2)
        self.assertEqual(result, {"rows": 3, "parts": 2})
        rows = [
            row
            for p in sorted((self.root / "parts").glob("*.csv"))
            for row in exchange.csv_rows(p)
        ]
        self.assertEqual([r["label"] for r in rows], ["001", "002", "003"])


if __name__ == "__main__":
    unittest.main()
