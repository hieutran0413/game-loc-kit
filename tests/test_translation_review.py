"""Regression checks for review safety gates and binary build tag guards."""

import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from game_loc_kit import archive_io as builder
from game_loc_kit import translation_review as review


class ReviewChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.relative = "Example_USen/example.msbt.json"
        self.src = "{TAG:0e000a000c000000}Hello!"
        review.write(self.root / review.CONTRACT, {})
        data = {
            "archive": "Example_USen",
            "entries": [
                {"label": "one", "src": self.src, "dst": ""},
                {"label": "two", "src": "Neighbor", "dst": ""},
            ],
        }
        review.write(self.root / "raw" / self.relative, data)
        data = copy.deepcopy(data)
        data["entries"][0]["dst"] = self.src
        review.write(self.root / "translated" / self.relative, data)
        self.draft = review.packet(self.root, self.relative, ["one"], 1)
        self.draft["entries"][0].update(
            proposal="{TAG:0e000a000c000000}Chào!",
            approved=True,
            reviewer="human",
            speaker="NPC",
            listener="player",
            situation="greeting",
            context_evidence="verified scene",
        )

    def test_valid_context_and_neighbors(self):
        review.validate(self.root, self.draft, True)
        self.assertEqual(self.draft["entries"][0]["neighbors"][0]["label"], "two")

    def test_changed_or_malformed_tag_rejected(self):
        for dst in (
            "Chào!",
            "{TAG:zz}Chào!",
            "{TAG:0e00",
            "{TAG:0e000a000c000000}{TAG:0e000a000c000000}",
        ):
            with self.subTest(dst=dst), self.assertRaises(ValueError):
                review.check_tags(self.src, dst)

    def test_tag_order_rejected(self):
        with self.assertRaises(ValueError):
            review.check_tags("{TAG:0000}{TAG:0100}", "{TAG:0100}{TAG:0000}")

    def test_stale_content_rejected(self):
        self.draft["entries"][0]["before"] = "stale"
        with self.assertRaises(ValueError):
            review.validate(self.root, self.draft, True)

    def test_contract_change_rejected(self):
        (self.root / review.CONTRACT).write_text("changed", encoding="utf-8")
        with self.assertRaises(ValueError):
            review.validate(self.root, self.draft, True)

    def test_missing_context_rejected(self):
        self.draft["entries"][0]["listener"] = ""
        with self.assertRaises(ValueError):
            review.validate(self.root, self.draft, True)

    def test_duplicate_draft_rejected(self):
        self.draft["entries"].append(copy.deepcopy(self.draft["entries"][0]))
        with self.assertRaises(ValueError):
            review.validate(self.root, self.draft, True)

    def test_path_escape_rejected(self):
        with self.assertRaises(ValueError):
            review.translated_path(self.root, "../../escape.msbt.json")

    def test_apply_writes_exact_label_and_ledger(self):
        draft_path = self.root / "draft.json"
        review.write(draft_path, self.draft)
        review.main(["--root", str(self.root), "apply", str(draft_path)])
        current = review.read(self.root / "translated" / self.relative)
        self.assertEqual(current["entries"][0]["dst"], self.draft["entries"][0]["proposal"])
        self.assertEqual(current["entries"][1]["dst"], "")
        ledger = review.read(self.root / "docs/quality/translation_review_ledger.json")
        self.assertEqual(ledger[self.relative + ":one"]["status"], "context_reviewed")

    def test_invalid_packet_does_not_write(self):
        path = self.root / "translated" / self.relative
        before = path.read_bytes()
        self.draft["entries"].append(dict(self.draft["entries"][0], label="missing"))
        draft_path = self.root / "draft.json"
        review.write(draft_path, self.draft)
        with self.assertRaises(ValueError):
            review.main(["--root", str(self.root), "apply", str(draft_path)])
        self.assertEqual(path.read_bytes(), before)

    def test_duplicate_source_rejected(self):
        with self.assertRaises(ValueError):
            review.index({"entries": [{"label": "one"}, {"label": "one"}]})


class BuildChecks(unittest.TestCase):
    def run_build(self, dst, decoded=None):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Example_USen.sarc.zs").write_bytes(b"vanilla")
            review.write(
                root / "translated/Example_USen/example.msbt.json",
                {"entries": [{"label": "one", "dst": dst}]},
            )
            src = "{TAG:0000}Hello"
            expected = [("one", dst)]
            sarc = {"example.msbt": b"original"}

            def parse(data):
                return (
                    [],
                    {},
                    [("one", src)]
                    if data == b"original"
                    else (expected if decoded is None else decoded),
                )

            def compress(data, path):
                Path(path).write_bytes(data)

            with patch.object(builder, "decompress_zstd", side_effect=lambda p: Path(p).read_bytes()), \
                 patch.object(builder, "unpack_sarc", side_effect=lambda data: sarc if data == b"vanilla" else {"example.msbt": b"rebuilt"}), \
                 patch.object(builder, "parse_msbt", side_effect=parse), \
                 patch.object(builder, "build_msbt", return_value=b"rebuilt"), \
                 patch.object(builder, "pack_sarc", return_value=b"packed"), \
                 patch.object(builder, "compress_zstd", side_effect=compress):
                return builder.build_single_archive(
                    "Example_USen", root, root / "translated", root / "output"
                )

    def test_build_roundtrip_and_preserve_whitespace(self):
        res = self.run_build("{TAG:0000} Chào! ")
        self.assertEqual(res["translated_strings"], 1)

    def test_build_blocks_tag_error(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "Example_USen.sarc.zs").write_bytes(b"vanilla")
            review.write(
                root / "translated/Example_USen/example.msbt.json",
                {"entries": [{"label": "one", "dst": "Chào!"}]},
            )
            src = "{TAG:0000}Hello"
            sarc = {"example.msbt": b"original"}
            with patch.object(builder, "decompress_zstd", side_effect=lambda p: Path(p).read_bytes()), \
                 patch.object(builder, "unpack_sarc", side_effect=lambda data: sarc if data == b"vanilla" else {"example.msbt": b"rebuilt"}), \
                 patch.object(builder, "parse_msbt", return_value=([], {}, [("one", src)])), \
                 patch.object(builder, "build_msbt", return_value=b"rebuilt") as mock_build, \
                 patch.object(builder, "pack_sarc", return_value=b"packed") as mock_pack, \
                 patch.object(builder, "compress_zstd") as mock_compress:
                with self.assertRaises(ValueError) as ctx:
                    builder.build_single_archive(
                        "Example_USen", root, root / "translated", root / "output"
                    )
                self.assertIn("Build blocked due to invalid tag translations", str(ctx.exception))
                mock_build.assert_not_called()
                mock_pack.assert_not_called()
                mock_compress.assert_not_called()

    def test_build_blocks_binary_roundtrip_error(self):
        with self.assertRaises(ValueError):
            self.run_build("{TAG:0000}Chào!", decoded=[("one", "corrupted")])


if __name__ == "__main__":
    unittest.main()
