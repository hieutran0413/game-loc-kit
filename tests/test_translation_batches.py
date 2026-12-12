"""Safety checks for batch ownership, stale context, and real ledger integration."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SRC_DIR = str(Path(__file__).resolve().parents[1] / "src")
sys.path.insert(0, SRC_DIR)
from game_loc_kit import translation_batches as batches
from game_loc_kit import translation_review as review


def _sub_env():
    env = dict(os.environ)
    env["PYTHONPATH"] = SRC_DIR + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    return env


class BatchChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / review.CONTRACT).parent.mkdir(parents=True)
        (self.root / review.CONTRACT).write_text("Test style contract", encoding="utf-8")
        self.files = ["Example_USen/a.msbt.json", "Example_USen/b.msbt.json"]
        for relative in self.files:
            data = {
                "entries": [
                    {
                        "label": str(i),
                        "src": "{TAG:0000}Hello " + str(i),
                        "dst": "{TAG:0000}Chào " + str(i),
                    }
                    for i in range(5)
                ]
            }
            review.write(self.root / "raw" / relative, data)
            review.write(self.root / "translated" / relative, data)
        self.plan = batches.make_plan(self.root, 2, 2)

    def packet(self):
        packet = batches.export_batch(self.root, self.plan, "b000001", 1)
        for entry in packet["entries"]:
            entry.update(
                proposal=entry["before"],
                approved=True,
                reviewer="fixture reviewer",
                speaker="verified NPC",
                listener="player",
                situation="greeting",
                context_evidence="fixture scene confirms greeting and response",
            )
        return packet

    def test_unique_labels_and_file_ownership(self):
        seen = set()
        owners = {}
        for batch in self.plan["batches"]:
            owners.setdefault(batch["file"], set()).add(batch["worker"])
            for item in batch["items"]:
                key = (batch["file"], item["label"])
                self.assertNotIn(key, seen)
                seen.add(key)
        self.assertEqual(len(seen), 10)
        self.assertTrue(all(len(workers) == 1 for workers in owners.values()))
        self.assertEqual(self.plan["worker_loads"], [5, 5])

    def test_neighbor_change_blocks_even_when_target_unchanged(self):
        packet = self.packet()
        path = self.root / "translated" / packet["file"]
        data = review.read(path)
        data["entries"][-1]["dst"] = "{TAG:0000}Ngữ cảnh đã đổi"
        review.write(path, data)
        with self.assertRaisesRegex(ValueError, "Context changed"):
            batches.validate_packet(self.root, packet)

    def test_branch_link_requires_evidence_and_tracks_cross_file_change(self):
        with self.assertRaisesRegex(ValueError, "requires evidence"):
            batches.export_batch(
                self.root,
                self.plan,
                "b000001",
                1,
                [{"file": self.files[1], "labels": ["0"], "evidence": ""}],
            )
        packet = batches.export_batch(
            self.root,
            self.plan,
            "b000001",
            1,
            [{"file": self.files[1], "labels": ["0"], "evidence": "fixture scene link"}],
        )
        self.assertEqual(packet["linked_context"][0]["entries"][0]["label"], "0")
        path = self.root / "translated" / self.files[1]
        data = review.read(path)
        data["entries"][0]["dst"] += " changed"
        review.write(path, data)
        with self.assertRaisesRegex(ValueError, "Context changed"):
            batches.validate_packet(self.root, packet)

    def test_contract_change_invalidates_export(self):
        (self.root / review.CONTRACT).write_text("New contract", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Contract changed"):
            batches.export_batch(self.root, self.plan, "b000001", 1)

    def test_unknown_scope_is_an_error_instead_of_zero_completion(self):
        with self.assertRaisesRegex(ValueError, "No files found"):
            batches.make_plan(self.root, 2, 2, "Typo_USen")

    def test_original_apply_cannot_bypass_context_snapshot_check(self):
        packet = self.packet()
        path = self.root / "packet.json"
        review.write(path, packet)
        target = self.root / "translated" / packet["file"]
        data = review.read(target)
        data["entries"][-1]["dst"] += " changed"
        review.write(target, data)
        before = target.read_bytes()
        result = subprocess.run(
            [sys.executable, "-B", "-m", "game_loc_kit", "review", "--root", str(self.root), "apply", str(path)],
            capture_output=True,
            text=True,
            env=_sub_env(),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Context changed", result.stderr)
        self.assertEqual(target.read_bytes(), before)
        self.assertFalse((self.root / batches.LEDGER).exists())

    def test_tag_or_missing_approval_never_passes(self):
        packet = self.packet()
        packet["entries"][0]["proposal"] = "No tag"
        with self.assertRaisesRegex(ValueError, "Ordered tags"):
            batches.validate_packet(self.root, packet)
        packet = self.packet()
        packet["entries"][0]["listener"] = ""
        with self.assertRaisesRegex(ValueError, "Missing approval"):
            batches.validate_packet(self.root, packet)

    def test_cli_records_unchanged_review_and_excludes_it_from_next_export(self):
        packet = self.packet()
        path = self.root / "packet.json"
        review.write(path, packet)
        target = self.root / "translated" / packet["file"]
        before = review.read(target)
        result = subprocess.run(
            [sys.executable, "-B", "-m", "game_loc_kit", "batches", "--root", str(self.root), "apply", str(path)],
            capture_output=True,
            text=True,
            env=_sub_env(),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(review.read(target), before)
        self.assertEqual(batches.status(self.root, self.plan)["counts"]["context_reviewed"], 2)
        with self.assertRaisesRegex(ValueError, "already reviewed"):
            batches.export_batch(self.root, self.plan, "b000001", 1)
        data = review.read(target)
        data["entries"][0]["dst"] += "!"
        review.write(target, data)
        self.assertEqual(batches.status(self.root, self.plan)["counts"]["context_reviewed"], 0)
        report_path = self.root / "coverage.json"
        result = subprocess.run(
            [sys.executable, "-B", "-m", "game_loc_kit", "review", "--root", str(self.root), "coverage", "--out", str(report_path)],
            capture_output=True,
            text=True,
            env=_sub_env(),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(review.read(report_path)["context_reviewed"], 0)

    def test_invalid_cli_apply_leaves_translation_and_ledger_untouched(self):
        packet = self.packet()
        packet["entries"][1]["proposal"] = "Missing tag"
        path = self.root / "packet.json"
        review.write(path, packet)
        target = self.root / "translated" / packet["file"]
        before = target.read_bytes()
        result = subprocess.run(
            [sys.executable, "-B", "-m", "game_loc_kit", "batches", "--root", str(self.root), "apply", str(path)],
            capture_output=True,
            text=True,
            env=_sub_env(),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(target.read_bytes(), before)
        self.assertFalse((self.root / batches.LEDGER).exists())


if __name__ == "__main__":
    unittest.main()
