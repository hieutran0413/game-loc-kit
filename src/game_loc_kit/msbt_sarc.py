"""Binary parsers and builders for Nintendo MSBT, SARC, and Zstd containers."""

from __future__ import annotations

from pathlib import Path
import struct
import subprocess
import tempfile


def sarc_hash(name: str, key: int = 0x65) -> int:
    """Compute Nintendo SARC SFAT filename hash."""
    value = 0
    for byte in name.encode("utf-8"):
        value = (value * key + byte) & 0xFFFFFFFF
    return value


def decompress_zstd(path: str | Path) -> bytes:
    """Decompress a `.zs` file via external `zstd` CLI."""
    return subprocess.check_output(["zstd", "-d", "-c", str(path)])


def compress_zstd(data: bytes, out_path: str | Path, level: int = 19) -> None:
    """Compress raw bytes to `.zs` via external `zstd` with Switch `--no-check`."""
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=out.parent, prefix=f".{out.name}.", suffix=".tmp.bin", delete=False
    ) as handle:
        tmp_path = Path(handle.name)
        handle.write(data)
    try:
        subprocess.check_call(
            ["zstd", f"-{level}", "--no-check", "-f", str(tmp_path), "-o", str(out)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        tmp_path.unlink(missing_ok=True)


def unpack_sarc(data: bytes) -> dict[str, bytes]:
    """Unpack a little-endian Nintendo SARC archive into `{relative_path: bytes}`."""
    magic, hdr_len, bom, _file_size, data_offset, _version = struct.unpack_from(
        "<4sHHIIH", data, 0
    )
    if magic != b"SARC":
        raise ValueError("Not a SARC archive")
    if bom != 0xFEFF:
        raise ValueError(f"Unsupported SARC BOM: 0x{bom:04x}")
    sfat_magic, sfat_hdr_len, sfat_node_count, _sfat_hash_key = struct.unpack_from(
        "<4sHHI", data, hdr_len
    )
    if sfat_magic != b"SFAT":
        raise ValueError("Missing SFAT header in SARC")
    cur = hdr_len + sfat_hdr_len
    nodes = [
        struct.unpack_from("<IIII", data, cur + i * 16)
        for i in range(sfat_node_count)
    ]
    sfnt_start = cur + sfat_node_count * 16 + 8

    files: dict[str, bytes] = {}
    for _name_hash, node_off, start, end in nodes:
        name_offset = (node_off & 0xFFFFFF) * 4
        start_pos = sfnt_start + name_offset
        null_pos = data.find(b"\x00", start_pos)
        if null_pos == -1:
            raise ValueError("Unterminated SARC filename entry")
        name = data[start_pos:null_pos].decode("utf-8")
        files[name] = data[start + data_offset : end + data_offset]
    return files


def pack_sarc_python(
    files_dict: dict[str, bytes],
    hash_key: int = 0x65,
    min_alignment: int = 0x100,
) -> bytes:
    """Build a little-endian SARC archive using pure Python."""
    sorted_items = sorted(
        files_dict.items(), key=lambda item: (sarc_hash(item[0], hash_key), item[0])
    )
    node_count = len(sorted_items)

    names_block = bytearray()
    name_offsets: list[int] = []
    for name, _ in sorted_items:
        name_offsets.append(len(names_block))
        names_block.extend(name.encode("utf-8") + b"\x00")
        while len(names_block) % 4 != 0:
            names_block.append(0)

    sfnt_hdr_len = 8
    sfnt_len = sfnt_hdr_len + len(names_block)

    hdr_len = 20
    sfat_hdr_len = 12
    sfat_len = sfat_hdr_len + node_count * 16

    headers_len = hdr_len + sfat_len + sfnt_len
    align = max(32, min_alignment)
    data_offset = (headers_len + align - 1) & ~(align - 1)

    data_block = bytearray()
    file_ranges: list[tuple[int, int]] = []
    for _name, content in sorted_items:
        while len(data_block) % 16 != 0:
            data_block.append(0)
        start = len(data_block)
        data_block.extend(content)
        end = len(data_block)
        file_ranges.append((start, end))

    total_size = data_offset + len(data_block)

    out = bytearray()
    out.extend(
        struct.pack("<4sHHIIHH", b"SARC", hdr_len, 0xFEFF, total_size, data_offset, 0x0100, 0)
    )
    out.extend(struct.pack("<4sHHI", b"SFAT", sfat_hdr_len, node_count, hash_key))
    for i, (name, _) in enumerate(sorted_items):
        h = sarc_hash(name, hash_key)
        node_off = (0x01 << 24) | (name_offsets[i] // 4)
        start, end = file_ranges[i]
        out.extend(struct.pack("<IIII", h, node_off, start, end))
    out.extend(struct.pack("<4sHH", b"SFNT", sfnt_hdr_len, 0))
    out.extend(names_block)

    while len(out) < data_offset:
        out.append(0)
    out.extend(data_block)
    return bytes(out)


def pack_sarc(files_dict: dict[str, bytes], hash_key: int = 0x65) -> bytes:
    """Pack a little-endian SARC archive via `oead` if available, else pure Python."""
    try:
        import oead

        writer = oead.SarcWriter(oead.Endianness.Little)
        writer.set_min_alignment(0x100)
        for name, content in files_dict.items():
            writer.files[name] = bytes(content)
        return bytes(writer.write()[1])
    except ImportError:
        return pack_sarc_python(files_dict, hash_key=hash_key)


def split_msbt_text(raw_bytes: bytes) -> str:
    """Decode UTF-16LE MSBT string bytes while preserving 0x000E/0x000F control tags as `{TAG:hex}`."""
    pos = 0
    parts: list[str] = []
    limit = len(raw_bytes)
    while pos < limit - 1:
        val = raw_bytes[pos] | (raw_bytes[pos + 1] << 8)
        if val == 0x000E:
            if pos + 8 > limit:
                raise ValueError("Truncated MSBT 0x000E control tag")
            plen = raw_bytes[pos + 6] | (raw_bytes[pos + 7] << 8)
            end = pos + 8 + plen
            if end > limit:
                raise ValueError("Truncated MSBT 0x000E control payload")
            parts.append(f"{{TAG:{raw_bytes[pos:end].hex()}}}")
            pos = end
        elif val == 0x000F:
            if pos + 6 > limit:
                raise ValueError("Truncated MSBT 0x000F control tag")
            parts.append(f"{{TAG:{raw_bytes[pos : pos + 6].hex()}}}")
            pos += 6
        elif val == 0x0000 and pos >= limit - 2:
            break
        else:
            parts.append(raw_bytes[pos : pos + 2].decode("utf-16le", errors="strict"))
            pos += 2
    return "".join(parts)


def assemble_msbt_text(text_with_tags: str) -> bytes:
    """Encode a `{TAG:hex}` string back into NUL-terminated UTF-16LE MSBT bytes."""
    out = bytearray()
    pos = 0
    n = len(text_with_tags)
    while pos < n:
        if text_with_tags.startswith("{TAG:", pos):
            end_pos = text_with_tags.find("}", pos)
            if end_pos == -1:
                raise ValueError("Unclosed {TAG:...} token")
            hex_str = (
                text_with_tags[pos + 5 : end_pos]
                .replace(" ", "")
                .replace("\n", "")
                .replace("\t", "")
            )
            if not hex_str or len(hex_str) % 2:
                raise ValueError(f"Invalid tag hex payload: {hex_str!r}")
            out.extend(bytes.fromhex(hex_str))
            pos = end_pos + 1
            continue
        out.extend(text_with_tags[pos].encode("utf-16le"))
        pos += 1
    out.extend(b"\x00\x00")
    return bytes(out)


def parse_msbt(data: bytes) -> tuple[list[bytes], dict[bytes, bytes], list[tuple[str, str]]]:
    """Parse a little-endian UTF-16 `MsgStdBn` MSBT binary."""
    magic, bom, _pad1, _enc, _ver, _sec_count, _pad2, _file_size, _pad3 = struct.unpack_from(
        "<8sHHBBHHI10s", data, 0
    )
    if magic != b"MsgStdBn":
        raise ValueError("Not an MSBT file")
    if bom != 0xFEFF:
        raise ValueError(f"Unsupported MSBT BOM: 0x{bom:04x}")

    pos = 32
    sections: dict[bytes, bytes] = {}
    sec_order: list[bytes] = []
    while pos < len(data):
        smagic, ssize = struct.unpack_from("<4sI", data, pos)
        sdata = data[pos + 16 : pos + 16 + ssize]
        sections[smagic] = sdata
        sec_order.append(smagic)
        pos += 16 + ((ssize + 15) & ~15)

    txt = sections[b"TXT2"]
    num_str = struct.unpack_from("<I", txt, 0)[0]
    str_offsets = [struct.unpack_from("<I", txt, 4 + i * 4)[0] for i in range(num_str)]
    strings: list[str] = []
    for i in range(num_str):
        s_off = str_offsets[i]
        e_off = str_offsets[i + 1] if i + 1 < num_str else len(txt)
        strings.append(split_msbt_text(txt[s_off:e_off]))

    if b"LBL1" in sections:
        lbl = sections[b"LBL1"]
        num_groups = struct.unpack_from("<I", lbl, 0)[0]
        labels: list[tuple[int, str]] = []
        for g in range(num_groups):
            count, off = struct.unpack_from("<II", lbl, 4 + g * 8)
            p = off
            for _ in range(count):
                slen = lbl[p]
                sname = lbl[p + 1 : p + 1 + slen].decode("latin1")
                idx = struct.unpack_from("<I", lbl, p + 1 + slen)[0]
                labels.append((idx, sname))
                p += 1 + slen + 4
        labels.sort()
        entries = [(lbl_name, text) for (_idx, lbl_name), text in zip(labels, strings)]
    else:
        entries = [(f"{i:04d}", text) for i, text in enumerate(strings)]

    return sec_order, sections, entries


def build_msbt(
    sec_order: list[bytes],
    sections: dict[bytes, bytes],
    new_entries: list[tuple[str, str]],
) -> bytes:
    """Rebuild an MSBT binary from existing non-TXT2 sections and updated `(label, text)` pairs."""
    num_str = len(new_entries)
    str_bytes = [assemble_msbt_text(text) for _, text in new_entries]

    offsets_table_len = 4 + num_str * 4
    str_offsets: list[int] = []
    cur_off = offsets_table_len
    for blob in str_bytes:
        str_offsets.append(cur_off)
        cur_off += len(blob)

    new_txt2 = bytearray(struct.pack("<I", num_str))
    for off in str_offsets:
        new_txt2.extend(struct.pack("<I", off))
    for blob in str_bytes:
        new_txt2.extend(blob)

    sections_out = dict(sections)
    sections_out[b"TXT2"] = bytes(new_txt2)

    total_size = 32
    for magic in sec_order:
        sdata = sections_out[magic]
        total_size += 16 + ((len(sdata) + 15) & ~15)

    out = bytearray(
        b"MsgStdBn\xff\xfe\x00\x00\x01\x03"
        + struct.pack("<HHI10s", len(sec_order), 0, total_size, b"\x00" * 10)
    )
    for magic in sec_order:
        sdata = sections_out[magic]
        out.extend(magic + struct.pack("<I8s", len(sdata), b"\x00" * 8))
        out.extend(sdata)
        pad_len = ((len(sdata) + 15) & ~15) - len(sdata)
        out.extend(b"\xab" * pad_len)
    return bytes(out)
