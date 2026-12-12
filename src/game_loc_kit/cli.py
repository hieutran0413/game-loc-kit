"""Unified command-line interface for `game-loc-kit`."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from . import (
    archive_io,
    editorial_overrides,
    gemini_gateway,
    init_project,
    local_translate,
    patch_rstc,
    qa_checks,
    snapshot_builder,
    switch_packager,
    translation_batches,
    translation_csv,
    translation_review,
)
from .config import load_project_config


def _cmd_init(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="game-loc-kit init")
    parser.add_argument("target", type=Path, help="Thư mục dự án dịch mới")
    parser.add_argument("--name", required=True, help="Tên game / dự án")
    parser.add_argument("--title-id", default="", help="Nintendo Title ID (16 ký tự hex)")
    parser.add_argument("--version", default="", help="Phiên bản game")
    parser.add_argument("--region", default="USen", help="Mã vùng archive, vd USen")
    parser.add_argument("--force", action="store_true", help="Ghi đè file template có sẵn")
    args = parser.parse_args(argv)
    res = init_project.init_project(
        args.target,
        project_name=args.name,
        title_id=args.title_id,
        game_version=args.version,
        region=args.region,
        force=args.force,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def _cmd_dump(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="game-loc-kit dump")
    parser.add_argument("--romfs", type=Path, required=True, help="Thư mục hoặc file .sarc.zs/.sarc")
    parser.add_argument("--out", type=Path, required=True, help="Thư mục đích (raw/ hoặc translated/)")
    parser.add_argument("--glob", default="*.sarc.zs", help="Pattern tìm archive trong --romfs")
    parser.add_argument("--translated", action="store_true", help="Ghi vào cột dst thay vì src")
    args = parser.parse_args(argv)
    if args.romfs.is_file():
        files, entries = archive_io.dump_archive_to_json(
            args.romfs, args.out, is_translated=args.translated
        )
        print(json.dumps({"files": files, "entries": entries}, ensure_ascii=False))
    else:
        summary = archive_io.dump_directory(
            args.romfs, args.out, pattern=args.glob, is_translated=args.translated
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def _cmd_build(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="game-loc-kit build")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--romfs", type=Path, default=None, help="Thư mục Message nhị phân gốc")
    parser.add_argument("--translated", type=Path, default=None, help="Thư mục translated/")
    parser.add_argument("--out", type=Path, default=None, help="Thư mục output .sarc.zs")
    parser.add_argument("--glob", default="", help="Pattern lọc archive")
    parser.add_argument("--archive", action="append", default=[], help="Tên archive cần build")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    cfg = load_project_config(root)
    romfs_dir = args.romfs or (Path(cfg.romfs_message_dir) if cfg.romfs_message_dir else None)
    if romfs_dir is None:
        raise ValueError("Specify --romfs or configure romfs_message_dir in loc_project.json")
    translated_dir = args.translated or (root / "translated")
    output_dir = args.out or (root / "output")
    results = archive_io.build_all_archives(
        romfs_dir,
        translated_dir,
        output_dir,
        pattern=args.glob or cfg.archive_glob,
        archives=args.archive or None,
    )
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def _cmd_rstc(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="game-loc-kit rstc")
    parser.add_argument("--table", type=Path, required=True, help="Đường dẫn ResourceSizeTable.srsizetable")
    parser.add_argument("--mod-dir", type=Path, required=True, help="Thư mục chứa .sarc.zs đã build")
    parser.add_argument("--prefix", default="Message/", help="Prefix trong RSTC (vd: Message/)")
    parser.add_argument("--headroom-kb", type=int, default=256)
    parser.add_argument("--align", type=int, default=256)
    parser.add_argument("--no-backup", action="store_true")
    args = parser.parse_args(argv)
    res = patch_rstc.patch_rstc_table(
        args.table,
        args.mod_dir,
        prefix=args.prefix,
        headroom_bytes=args.headroom_kb * 1024,
        align=args.align,
        create_backup=not args.no_backup,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def _cmd_snapshot(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="game-loc-kit snapshot")
    parser.add_argument("--base", type=Path, required=True, help="Thư mục translated/ nền")
    parser.add_argument("--csv", type=Path, required=True, help="File CSV checkpoint")
    parser.add_argument("--ledger", type=Path, action="append", default=[], help="JSON override ledger")
    parser.add_argument("--out", type=Path, required=True, help="Thư mục snapshot output mới")
    args = parser.parse_args(argv)
    report = snapshot_builder.materialize_snapshot(
        args.base, args.csv, args.out, ledger_paths=args.ledger
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def _cmd_qa(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="game-loc-kit qa")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--translated", type=Path, default=None)
    parser.add_argument("--raw", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None, help="Thư mục lưu qa-round-n1.json & n2.json")
    parser.add_argument("--single-round", action="store_true")
    parser.add_argument("--check-unchanged", action="store_true")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    cfg = load_project_config(root)
    trans_dir = args.translated or (root / "translated")
    raw_dir = args.raw or ((root / "raw") if (root / "raw").exists() else None)
    patterns = qa_checks.load_qa_patterns(cfg.qa_patterns_path)
    if args.single_round:
        res = qa_checks.run_qa_audit(
            trans_dir,
            raw_dir=raw_dir,
            qa_patterns=patterns,
            persona_rules=cfg.persona_rules,
            check_same_as_source=args.check_unchanged,
        )
        print(json.dumps({k: res[k] for k in ("files_scanned", "entries_scanned", "blocking_errors", "summary")}, ensure_ascii=False, indent=2))
        return 1 if res["blocking_errors"] else 0
    res = qa_checks.run_two_round_qa(
        trans_dir,
        raw_dir=raw_dir,
        qa_patterns=patterns,
        persona_rules=cfg.persona_rules,
        out_dir=args.out,
        check_same_as_source=args.check_unchanged,
    )
    print(
        json.dumps(
            {
                "delta_zero": res["delta_zero"],
                "blocking_errors": res["blocking_errors"],
                "summary": res["summary"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 1 if (not res["delta_zero"] or res["blocking_errors"]) else 0


def _cmd_package_switch(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="game-loc-kit package-switch")
    parser.add_argument("--title-id", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--archives", type=Path, required=True, help="Thư mục chứa *.sarc.zs")
    parser.add_argument("--rstc", type=Path, default=None, help="File ResourceSizeTable.srsizetable gốc")
    parser.add_argument("--fonts", type=Path, default=None, help="Thư mục Font/ tùy chọn")
    parser.add_argument("--staging", type=Path, required=True)
    parser.add_argument("--zip", type=Path, required=True)
    parser.add_argument("--readme", type=Path, default=None)
    parser.add_argument("--rstc-prefix", default="Message/")
    args = parser.parse_args(argv)
    readme_text = args.readme.read_text(encoding="utf-8") if args.readme else ""
    res = switch_packager.package_switch_mod(
        title_id=args.title_id,
        version_tag=args.version,
        built_archives_dir=args.archives,
        base_rstc_path=args.rstc,
        staging_dir=args.staging,
        zip_out_path=args.zip,
        font_dir=args.fonts,
        readme_text=readme_text,
        rstc_prefix=args.rstc_prefix,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


DISPATCH = {
    "init": _cmd_init,
    "dump": _cmd_dump,
    "build": _cmd_build,
    "rstc": _cmd_rstc,
    "csv": translation_csv.main,
    "review": translation_review.main,
    "batches": translation_batches.main,
    "ollama": local_translate.main,
    "gemini": gemini_gateway.main,
    "overrides": editorial_overrides.main,
    "snapshot": _cmd_snapshot,
    "qa": _cmd_qa,
    "package-switch": _cmd_package_switch,
}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print("usage: game-loc-kit <command> [args...]\n")
        print("commands:")
        print("  init            Khởi tạo cấu trúc dự án dịch game mới")
        print("  dump            Bóc SARC/MSBT sang raw/ hoặc translated/ JSON")
        print("  build           Biên dịch translated/ JSON -> .sarc.zs có kiểm round-trip")
        print("  rstc            Vá ResourceSizeTable.srsizetable (Yaz0)")
        print("  csv             Xuất/tách/nhập CSV trao đổi (export, split, merge)")
        print("  review          Duyệt gói ngữ cảnh & sổ ledger (prepare, validate, apply, coverage, scan)")
        print("  batches         Lập hàng đợi duyệt đa worker (plan, export, status, validate, apply)")
        print("  ollama          Dịch local offline qua Ollama (doctor, run, apply)")
        print("  gemini          Dịch/hiệu đính hàng loạt CSV qua Gemini API / Gateway")
        print("  overrides       Áp sổ chỉnh sửa JSON vào CSV bằng flock + fsync")
        print("  snapshot        Kết xuất CSV + sổ overrides ra bản chụp translated/ độc lập")
        print("  qa              Kiểm tra chất lượng & đối chiếu 2 vòng n+1/n+2 (Delta=0)")
        print("  package-switch  Đóng gói Switch Atmosphere LayeredFS + SHA256SUMS.txt + ZIP")
        return 0
    cmd, rest = args[0], args[1:]
    handler = DISPATCH.get(cmd)
    if handler is None:
        print(f"ERROR: Unknown command: {cmd}", file=sys.stderr)
        return 2
    try:
        rc = handler(rest)
        return 0 if rc is None else int(rc)
    except (ValueError, FileNotFoundError, RuntimeError, OSError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
