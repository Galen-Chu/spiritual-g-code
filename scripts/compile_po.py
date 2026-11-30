"""Minimal .po → .mo compiler (Phase 9 workaround: GNU gettext not on this Windows).

Django's compilemessages requires msgfmt from GNU gettext. This script
compiles the .po file to .mo using pure Python — enough for our simple
string catalog (no plurals, no context).
"""
import struct
import sys
from pathlib import Path

MAGIC = 0x950412DE


def parse_po(path: Path) -> list[tuple[str, str]]:
    """Parse a simple .po file into (msgid, msgstr) pairs."""
    entries: list[tuple[str, str]] = []
    msgid_lines: list[str] = []
    msgstr_lines: list[str] = []
    in_msgid = in_msgstr = False

    def flush():
        nonlocal msgid_lines, msgstr_lines, in_msgid, in_msgstr
        if msgid_lines or msgstr_lines:
            entries.append(("".join(msgid_lines), "".join(msgstr_lines)))
        msgid_lines, msgstr_lines = [], []
        in_msgid = in_msgstr = False

    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("msgid "):
            flush()
            in_msgid, in_msgstr = True, False
            msgid_lines.append(_unquote(line[6:]))
        elif line.startswith("msgstr "):
            in_msgid, in_msgstr = False, True
            msgstr_lines.append(_unquote(line[7:]))
        elif line.startswith('"') and (in_msgid or in_msgstr):
            text = _unquote(line)
            if in_msgid:
                msgid_lines.append(text)
            else:
                msgstr_lines.append(text)
    flush()

    # Drop the empty header entry
    return [(m, s) for m, s in entries if m]


def _unquote(text: str) -> str:
    return (
        text.strip()
        .strip('"')
        .replace('\\"', '"')
        .replace("\\n", "\n")
        .replace("\\\\", "\\")
    )


def write_mo(entries: list[tuple[str, str]], path: Path) -> None:
    """Write entries as a binary .mo file."""
    # Prepend the header entry (msgid="") — Python's gettext reads the
    # Content-Type charset from it; without it, the catalog decodes as ASCII.
    header = (
        "Project-Id-Version: spiritual-g-code\n"
        "MIME-Version: 1.0\n"
        "Content-Type: text/plain; charset=UTF-8\n"
        "Content-Transfer-Encoding: 8bit\n"
    )
    all_entries = [("", header)] + sorted(entries)
    n = len(all_entries)
    keys = [m.encode("utf-8") for m, _ in all_entries]
    values = [s.encode("utf-8") for _, s in all_entries]

    # Calculate offsets
    koffsets: list[int] = []
    voffsets: list[int] = []
    kdata = b""
    vdata = b""
    for k, v in zip(keys, values, strict=True):
        koffsets.append(len(kdata))
        kdata += k + b"\x00"
        voffsets.append(len(vdata))
        vdata += v + b"\x00"

    keystart = 7 * 4 + 16 * n
    valuestart = keystart + len(kdata)

    output = struct.pack(
        "<7I",
        MAGIC,  # magic
        0,  # version
        n,  # num strings
        7 * 4,  # offset of key table
        7 * 4 + n * 8,  # offset of value table
        0,  # size of hash table
        0,  # offset of hash table
    )
    for i, (k, _v) in enumerate(zip(keys, values, strict=True)):
        output += struct.pack("<2I", len(k), keystart + koffsets[i])
    for i, (_k, v) in enumerate(zip(keys, values, strict=True)):
        output += struct.pack("<2I", len(v), valuestart + voffsets[i])
    output += kdata + vdata

    path.write_bytes(output)


if __name__ == "__main__":
    po_path = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path("locale/zh_Hant/LC_MESSAGES/django.po")
    )
    mo_path = po_path.with_suffix(".mo")
    entries = parse_po(po_path)
    write_mo(entries, mo_path)
    print(f"compiled {len(entries)} entries → {mo_path}")
