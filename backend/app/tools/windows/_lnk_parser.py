"""Pure-Python read-only Windows `.lnk` (MS-SHLLINK) shortcut target extractor."""

import struct
from pathlib import Path

_MAX_LNK_BYTES = 131_072
_LNK_HEADER_SIZE = 76
_LNK_MAGIC = b"\x4c\x00\x00\x00"
_LNK_CLSID = b"\x01\x14\x02\x00\x00\x00\x00\x00\xc0\x00\x00\x00\x00\x00\x00\x46"

_FLAG_HAS_IDLIST = 0x01
_FLAG_HAS_LINKINFO = 0x02
_LINKINFO_VOLUME_LOCAL = 0x01


def _read_c_string(buf: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(buf):
        return ""
    end = buf.find(b"\x00", offset)
    if end == -1:
        end = len(buf)
    return buf[offset:end].decode("mbcs", errors="ignore").strip()


def _read_unicode_string(buf: bytes, offset: int) -> str:
    if offset < 0 or offset + 2 > len(buf):
        return ""
    end = offset
    while end + 1 < len(buf):
        if buf[end : end + 2] == b"\x00\x00":
            break
        end += 2
    return buf[offset:end].decode("utf-16-le", errors="ignore").strip()


def read_lnk_target_path(lnk_path: Path) -> str | None:
    """Safely extract local target path from a Windows `.lnk` file without executing COM or shells."""
    try:
        if not lnk_path.is_file() or lnk_path.stat().st_size > _MAX_LNK_BYTES:
            return None
        data = lnk_path.read_bytes()
    except OSError:
        return None

    if len(data) < _LNK_HEADER_SIZE:
        return None
    if data[0:4] != _LNK_MAGIC or data[4:20] != _LNK_CLSID:
        return None

    link_flags = struct.unpack_from("<I", data, 20)[0]
    cursor = _LNK_HEADER_SIZE

    if link_flags & _FLAG_HAS_IDLIST:
        if cursor + 2 > len(data):
            return None
        idlist_size = struct.unpack_from("<H", data, cursor)[0]
        cursor += 2 + idlist_size

    if not (link_flags & _FLAG_HAS_LINKINFO):
        return None
    if cursor + 28 > len(data):
        return None

    linkinfo_size, linkinfo_header_size, linkinfo_flags = struct.unpack_from("<III", data, cursor)
    if linkinfo_size < 28 or cursor + linkinfo_size > len(data):
        return None
    if not (linkinfo_flags & _LINKINFO_VOLUME_LOCAL):
        return None

    local_base_offset = struct.unpack_from("<I", data, cursor + 16)[0]
    common_suffix_offset = struct.unpack_from("<I", data, cursor + 24)[0]

    base_path = ""
    suffix = ""
    if linkinfo_header_size >= 0x24 and cursor + 36 <= len(data):
        unicode_base_off = struct.unpack_from("<I", data, cursor + 28)[0]
        unicode_suffix_off = struct.unpack_from("<I", data, cursor + 32)[0]
        if unicode_base_off:
            base_path = _read_unicode_string(data, cursor + unicode_base_off)
        if unicode_suffix_off:
            suffix = _read_unicode_string(data, cursor + unicode_suffix_off)

    if not base_path and local_base_offset:
        base_path = _read_c_string(data, cursor + local_base_offset)
    if not suffix and common_suffix_offset:
        suffix = _read_c_string(data, cursor + common_suffix_offset)

    combined = f"{base_path}{suffix}".strip()
    return combined or None
