"""Real binary round-trip tests for MSBT, SARC (pure-Python + oead), Zstd, dump/build & RSTC."""

import binascii
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from game_loc_kit import archive_io, msbt_sarc, patch_rstc


def _make_sample_msbt(entries: list[tuple[str, str]]) -> bytes:
    """Create a valid little-endian MsgStdBn MSBT binary with LBL1 + TXT2."""
    lbl_body = bytearray(struct.pack("<III", 1, len(entries), 12))
    for idx, (label, _text) in enumerate(entries):
        bname = label.encode("latin1")
        lbl_body.append(len(bname))
        lbl_body.extend(bname)
        lbl_body.extend(struct.pack("<I", idx))

    dummy_txt2 = bytearray(struct.pack("<I", len(entries)))
    for _ in entries:
        dummy_txt2.extend(struct.pack("<I", 4 + len(entries) * 4))
    dummy_txt2.extend(b"\x00\x00")

    return msbt_sarc.build_msbt(
        [b"LBL1", b"TXT2"],
        {b"LBL1": bytes(lbl_body), b"TXT2": bytes(dummy_txt2)},
        entries,
    )


def _has_zstd() -> bool:
    return shutil.which("zstd") is not None


def _has_oead() -> bool:
    try:
        import oead  # noqa: F401
        return True
    except ImportError:
        return False


class BinaryRoundTripTests(unittest.TestCase):
    def test_msbt_tag_and_pua_round_trip(self):
        entries = [
            ("001", "{TAG:0e006e0001000000}Xin chào \ue0a0!"),
            ("002", "Có tiếng Việt đầy đủ dấu ăâđêôơư và thẻ ngắn {TAG:0f0001000200}."),
            ("003", ""),
        ]
        blob = _make_sample_msbt(entries)
        sec_order, sections, decoded = msbt_sarc.parse_msbt(blob)
        self.assertEqual(sec_order, [b"LBL1", b"TXT2"])
        self.assertEqual(decoded, entries)

        rebuilt = msbt_sarc.build_msbt(
            sec_order,
            sections,
            [
                ("001", "{TAG:0e006e0001000000}Chào bạn \ue0a0!"),
                ("002", "Chuỗi thứ hai {TAG:0f0001000200} đã dịch."),
                ("003", ""),
            ],
        )
        _, _, after = msbt_sarc.parse_msbt(rebuilt)
        self.assertEqual(after[0][1], "{TAG:0e006e0001000000}Chào bạn \ue0a0!")
        self.assertEqual(after[2][1], "")

    def test_sarc_python_and_default_round_trip(self):
        msbt_a = _make_sample_msbt([("a01", "Hello {TAG:0000}")])
        msbt_b = _make_sample_msbt([("b01", "World")])
        files = {"Folder/Alpha.msbt": msbt_a, "Beta.msbt": msbt_b, "meta.bin": b"\x01\x02\x03"}

        py_sarc = msbt_sarc.pack_sarc_python(files)
        self.assertEqual(msbt_sarc.unpack_sarc(py_sarc), files)

        default_sarc = msbt_sarc.pack_sarc(files)
        self.assertEqual(msbt_sarc.unpack_sarc(default_sarc), files)

    def test_assemble_rejects_malformed_tag(self):
        with self.assertRaises(ValueError):
            msbt_sarc.assemble_msbt_text("{TAG:abc}Bad odd hex")
        with self.assertRaises(ValueError):
            msbt_sarc.assemble_msbt_text("{TAG:0000")

    @unittest.skipUnless(_has_zstd(), "zstd CLI not available")
    def test_dump_and_build_real_sarc_zs_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            romfs = root / "RomFS/Message"
            romfs.mkdir(parents=True)
            entries = [
                ("001", "{TAG:0e00010002000000}Open chest \ue0a0"),
                ("002", "Cancel"),
            ]
            sarc = msbt_sarc.pack_sarc({"Sub/Test.msbt": _make_sample_msbt(entries)})
            msbt_sarc.compress_zstd(sarc, romfs / "Sample_USen.sarc.zs")

            raw_dir = root / "raw"
            trans_dir = root / "translated"
            out_dir = root / "output"
            summary = archive_io.dump_directory(romfs, raw_dir, pattern="*_USen.sarc.zs")
            self.assertEqual(summary["Sample_USen"], (1, 2))
            archive_io.dump_directory(
                romfs, trans_dir, pattern="*_USen.sarc.zs", is_translated=False
            )

            json_file = trans_dir / "Sample_USen/Sub/Test.msbt.json"
            data = msbt_sarc_json = __import__("json").loads(json_file.read_text(encoding="utf-8"))
            data["entries"][0]["dst"] = "{TAG:0e00010002000000}Mở rương \ue0a0"
            data["entries"][1]["dst"] = "Hủy bỏ"
            json_file.write_text(__import__("json").dumps(data, ensure_ascii=False), encoding="utf-8")

            built = archive_io.build_all_archives(romfs, trans_dir, out_dir, pattern="*_USen.sarc.zs")
            self.assertEqual(len(built), 1)
            self.assertEqual(built[0]["translated_strings"], 2)

            unpacked = msbt_sarc.unpack_sarc(msbt_sarc.decompress_zstd(out_dir / "Sample_USen.sarc.zs"))
            _, _, rebuilt_entries = msbt_sarc.parse_msbt(unpacked["Sub/Test.msbt"])
            self.assertEqual(
                rebuilt_entries,
                [("001", "{TAG:0e00010002000000}Mở rương \ue0a0"), ("002", "Hủy bỏ")],
            )

    @unittest.skipUnless(_has_zstd() and _has_oead(), "zstd CLI and oead required")
    def test_patch_real_yaz0_rstc(self):
        import oead

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mod_dir = root / "output"
            mod_dir.mkdir()
            sarc = msbt_sarc.pack_sarc({"Dialog.msbt": _make_sample_msbt([("1", "Xin chào" * 200)])})
            msbt_sarc.compress_zstd(sarc, mod_dir / "Sample_USen.sarc.zs")

            table_path = root / "ResourceSizeTable.srsizetable"
            existing_crc = binascii.crc32(b"Message/Sample_USen.sarc")
            raw_rstc = struct.pack("<4sII", b"RSTC", 1, 0) + struct.pack("<III", existing_crc, 256, 7)
            table_path.write_bytes(bytes(oead.yaz0.compress(raw_rstc)))

            res = patch_rstc.patch_rstc_table(
                table_path, mod_dir, prefix="Message/", headroom_bytes=262144, align=256
            )
            self.assertEqual(res["updated"], 1)
            self.assertTrue((root / "ResourceSizeTable.srsizetable.bak").exists())

            decomp = bytes(oead.yaz0.decompress(table_path.read_bytes()))
            crc, new_sz, unk = struct.unpack("<III", decomp[12:24])
            self.assertEqual(crc, existing_crc)
            self.assertEqual(unk, 7)
            self.assertGreaterEqual(new_sz, len(sarc) + 262144)
            self.assertEqual(new_sz % 256, 0)


if __name__ == "__main__":
    unittest.main()
