"""End-to-end tests for init_project, snapshot_builder, qa_checks, switch_packager & CLI."""

import binascii
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = str(REPO_ROOT / "src")
sys.path.insert(0, SRC_DIR)

from game_loc_kit import (
    archive_io,
    init_project,
    integrity,
    msbt_sarc,
    qa_checks,
    snapshot_builder,
    switch_packager,
    translation_csv,
)


def _has_zstd() -> bool:
    return shutil.which("zstd") is not None


def _has_oead() -> bool:
    try:
        import oead  # noqa: F401
        return True
    except ImportError:
        return False


def _make_msbt(entries: list[tuple[str, str]]) -> bytes:
    lbl_body = bytearray(struct.pack("<III", 1, len(entries), 12))
    for idx, (label, _) in enumerate(entries):
        bname = label.encode("latin1")
        lbl_body.append(len(bname))
        lbl_body.extend(bname)
        lbl_body.extend(struct.pack("<I", idx))
    dummy_txt2 = bytearray(struct.pack("<I", len(entries)))
    for _ in entries:
        dummy_txt2.extend(struct.pack("<I", 4 + len(entries) * 4))
    dummy_txt2.extend(b"\x00\x00")
    return msbt_sarc.build_msbt(
        [b"LBL1", b"TXT2"], {b"LBL1": bytes(lbl_body), b"TXT2": bytes(dummy_txt2)}, entries
    )


class ProjectQaAndPackagingTests(unittest.TestCase):
    def test_init_project_and_qa_two_round_detectors(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "DemoGame_VietHoa"
            res = init_project.init_project(
                proj,
                project_name="Demo Switch RPG",
                title_id="0100ABCD00001000",
                game_version="1.2.0",
                region="USen",
            )
            self.assertTrue(Path(res["config"]).exists())
            self.assertTrue((proj / "AGENTS.md").exists())
            self.assertIn("Demo Switch RPG", (proj / "AGENTS.md").read_text(encoding="utf-8"))

            integrity.write_json_atomic(
                proj / "raw/Talk/Elder/scene.msbt.json",
                {
                    "entries": [
                        {"label": "001", "src": "{TAG:0000}It is raining cats and dogs.", "dst": ""},
                        {"label": "002", "src": "Please wait.", "dst": ""},
                        {"label": "003", "src": "Hello adventurer", "dst": ""},
                    ]
                },
            )
            integrity.write_json_atomic(
                proj / "translated/Talk/Elder/scene.msbt.json",
                {
                    "entries": [
                        {"label": "001", "src": "", "dst": "{TAG:0000}Ngoài trời mưa chó mèo, tớ chịu rồi ạ."},
                        {"label": "002", "src": "", "dst": "This is a simple English sentence that was not translated"},
                        {"label": "003", "src": "", "dst": "Xin chào nhà thám hiểm [4]"},
                    ]
                },
            )

            report = qa_checks.run_qa_from_project(proj, out_dir=proj / "qa_out", two_round=True)
            self.assertTrue(report["delta_zero"])
            self.assertEqual(report["blocking_errors"], 0)
            self.assertGreaterEqual(report["summary"]["idiom_calques"], 1)
            self.assertGreaterEqual(report["summary"]["untranslated_english"], 1)
            self.assertGreaterEqual(report["summary"]["bracket_artifacts"], 1)
            self.assertGreaterEqual(report["summary"]["persona_violations"], 1)
            self.assertTrue((proj / "qa_out/qa-round-n1.json").exists())
            self.assertTrue((proj / "qa_out/qa-round-n2.json").exists())

    def test_snapshot_builder_applies_checkpoint_and_ledgers_without_touching_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base_trans = root / "translated"
            integrity.write_json_atomic(
                base_trans / "Dialog/Intro.msbt.json",
                {
                    "archive": "Dialog",
                    "entries": [
                        {"label": "1", "src": "Hello", "dst": "Cũ"},
                        {"label": "2", "src": "{TAG:0000}Go", "dst": "{TAG:0000}Cũ 2"},
                    ],
                },
            )
            csv_path = root / "checkpoint.csv"
            translation_csv.write_csv_atomic(
                csv_path,
                [
                    {
                        "file": "Dialog/Intro.msbt.json",
                        "label": "1",
                        "source_archive": "Dialog",
                        "source": "Hello",
                        "current": "Cũ",
                        "neighbors": "[]",
                        "proposal": "Chào nháp",
                        "status": "draft",
                        "reviewer": "",
                        "speaker": "",
                        "listener": "",
                        "situation": "",
                        "context_evidence": "",
                        "notes": "",
                    },
                    {
                        "file": "Dialog/Intro.msbt.json",
                        "label": "2",
                        "source_archive": "Dialog",
                        "source": "{TAG:0000}Go",
                        "current": "{TAG:0000}Cũ 2",
                        "neighbors": "[]",
                        "proposal": "{TAG:0000}Đi nào",
                        "status": "draft",
                        "reviewer": "",
                        "speaker": "",
                        "listener": "",
                        "situation": "",
                        "context_evidence": "",
                        "notes": "",
                    },
                ],
            )
            ledger_path = root / "live_fixes.json"
            integrity.write_json_atomic(
                ledger_path,
                {
                    "Dialog/Intro.msbt.json:1": {
                        "file": "Dialog/Intro.msbt.json",
                        "label": "1",
                        "source": "Hello",
                        "new_proposal": "Xin chào bản cuối",
                        "reason": "QA final",
                    }
                },
            )

            orig_csv_bytes = csv_path.read_bytes()
            report = snapshot_builder.materialize_snapshot(
                base_trans, csv_path, root / "snap", ledger_paths=[ledger_path]
            )
            self.assertEqual(csv_path.read_bytes(), orig_csv_bytes)
            self.assertEqual(report["counts"]["rows_applied"], 2)
            snapped = integrity.read_json(root / "snap/translated/Dialog/Intro.msbt.json")
            self.assertEqual(snapped["entries"][0]["dst"], "Xin chào bản cuối")
            self.assertEqual(snapped["entries"][1]["dst"], "{TAG:0000}Đi nào")

    @unittest.skipUnless(_has_zstd() and _has_oead(), "zstd CLI and oead required")
    def test_package_switch_mod_and_cli_help(self):
        import oead

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            romfs = root / "RomFS/Message"
            romfs.mkdir(parents=True)
            sarc = msbt_sarc.pack_sarc({"Msg.msbt": _make_msbt([("001", "Hello")])})
            msbt_sarc.compress_zstd(sarc, romfs / "Dialog_USen.sarc.zs")

            built_dir = root / "output"
            built_dir.mkdir()
            (built_dir / "Dialog_USen.sarc.zs").write_bytes((romfs / "Dialog_USen.sarc.zs").read_bytes())

            rstc_path = root / "ResourceSizeTable.srsizetable"
            crc = binascii.crc32(b"Message/Dialog_USen.sarc")
            rstc_path.write_bytes(
                bytes(oead.yaz0.compress(struct.pack("<4sII", b"RSTC", 1, 0) + struct.pack("<III", crc, 64, 0)))
            )

            pkg = switch_packager.package_switch_mod(
                title_id="01006F8002326000",
                version_tag="v1.0.0",
                built_archives_dir=built_dir,
                base_rstc_path=rstc_path,
                staging_dir=root / "staging",
                zip_out_path=root / "dist/Mod_Switch_v1.0.0.zip",
                readme_text="# Demo Mod\n",
            )
            zip_file = Path(pkg["zip_path"])
            self.assertTrue(zip_file.exists())
            with zipfile.ZipFile(zip_file) as zf:
                names = set(zf.namelist())
                self.assertIn("atmosphere/contents/01006F8002326000/romfs/Message/Dialog_USen.sarc.zs", names)
                self.assertIn("atmosphere/contents/01006F8002326000/romfs/System/Resource/ResourceSizeTable.srsizetable", names)
                self.assertIn("SHA256SUMS.txt", names)
                self.assertIn("manifest.json", names)

            # Verify CLI binary executes cleanly
            cli_res = subprocess.run(
                [sys.executable, str(REPO_ROOT / "bin/game-loc-kit"), "--help"],
                capture_output=True,
                text=True,
            )
            self.assertEqual(cli_res.returncode, 0, cli_res.stderr)
            self.assertIn("package-switch", cli_res.stdout)


if __name__ == "__main__":
    unittest.main()
