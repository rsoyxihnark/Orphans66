"""Scanner core for Orphans66.

Pure standard-library Python. No COM, no shell execution, no network access.
Everything here is read-only: files are opened for reading and never modified.

What gets checked
-----------------
* Windows shortcuts (``.lnk``) whose target no longer exists or which are corrupt.
* Internet shortcuts / web references (``.url``, ``.website``) whose local
  ``URL=file:///...`` target or local ``IconFile=`` is missing. Web URLs are
  never contacted.
* Library descriptors (``.library-ms``) that contain an explicit local path
  (or ``file://`` URL) which no longer exists. ``knownfolder:{GUID}`` entries
  are virtual and intentionally ignored.
* Symbolic links and directory junctions whose destination is missing.

Network targets (``\\\\server\\share`` or mapped network drives) and virtual
shell-only shortcuts (Control Panel, UWP apps, or IDLists with no filesystem
path) are left unchecked instead of being guessed at.
"""

from __future__ import annotations

import codecs
import csv
import ntpath
import os
import re
import stat
import struct
import time
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable, Iterable as _Iterable

from .config import DEFAULT_INTERNAL_WINDOWS_PATHS, DEFAULT_MIRROR_PATH

# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
IO_REPARSE_TAG_SYMLINK = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
IO_REPARSE_TAG_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)

LNK_CLSID = bytes.fromhex("0114020000000000c000000000000046")
MAX_LNK_BYTES = 4 * 1024 * 1024
MAX_TEXT_BYTES = 1024 * 1024
MAX_LIBRARY_BYTES = 8 * 1024 * 1024

# LinkFlags (MS-SHLLINK 2.1.1)
HAS_LINK_TARGET_IDLIST = 0x00000001
HAS_LINK_INFO = 0x00000002
HAS_NAME = 0x00000004
HAS_RELATIVE_PATH = 0x00000008
HAS_WORKING_DIR = 0x00000010
HAS_ARGUMENTS = 0x00000020
HAS_ICON_LOCATION = 0x00000040
IS_UNICODE = 0x00000080
HAS_EXP_STRING = 0x00000200

# ExtraData block signatures
ENV_BLOCK_SIGNATURE = 0xA0000001

# Common "this path simply does not exist" Windows errors. Anything else
# (e.g. access denied) is treated as unknown so we never cry wolf.
_MISSING_WINERRORS = {2, 3, 15, 21, 53, 67, 123, 161, 1920, 1921}
_ENV_TOKEN_RE = re.compile(r"%[^%]+%")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]+:")

CSV_COLUMNS = ["Kind", "Name", "Folder", "Target", "Reason", "Path"]

KIND_SHORTCUT = "Shortcut"
KIND_REFERENCE = "Reference"
KIND_SYMLINK = "Symlink"
KIND_JUNCTION = "Junction"

KIND_ORDER = [KIND_SHORTCUT, KIND_REFERENCE, KIND_SYMLINK, KIND_JUNCTION]


# --------------------------------------------------------------------------
# Data model
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    """One broken shortcut / reference / link."""

    kind: str
    path: str
    target: str
    reason: str

    @property
    def name(self) -> str:
        return ntpath.basename(self.path.rstrip("\\/")) or self.path

    @property
    def folder(self) -> str:
        return ntpath.dirname(self.path)


@dataclass
class ScanStats:
    files_checked: int = 0
    dirs_visited: int = 0
    shortcuts_checked: int = 0
    references_checked: int = 0
    links_checked: int = 0
    skipped: int = 0
    unresolved: int = 0
    ignored: int = 0


@dataclass(frozen=True)
class ScanOptions:
    """Optional orphan-suppression rules (the GUI's home-page toggles)."""

    ignore_cross_drive: bool = False
    ignore_mirror: bool = False
    mirror_path: str = DEFAULT_MIRROR_PATH
    ignore_internal_windows: bool = False
    internal_windows_paths: tuple[str, ...] = DEFAULT_INTERNAL_WINDOWS_PATHS


@dataclass
class ScanResult:
    findings: list[Finding] = field(default_factory=list)
    stats: ScanStats = field(default_factory=ScanStats)
    cancelled: bool = False
    seconds: float = 0.0
    roots: list[str] = field(default_factory=list)


class CorruptShortcut(ValueError):
    """Raised when a .lnk file does not follow the Shell Link format."""


@dataclass
class ShortcutInfo:
    target: str = ""
    target_kind: str = ""  # idlist | env | local | network | relative
    env_target: str = ""
    linkinfo_target: str = ""
    idlist_target: str = ""
    relative_path: str = ""
    working_dir: str = ""
    arguments: str = ""
    icon_location: str = ""
    description: str = ""
    flags: int = 0
    has_idlist: bool = False
    has_link_info: bool = False


# --------------------------------------------------------------------------
# Path helpers
# --------------------------------------------------------------------------


def display_path(path: str) -> str:
    """Turn NT extended paths into something friendly to show a human."""

    if not path:
        return ""
    if path.startswith("\\\\?\\UNC\\") or path.startswith("\\??\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\") or path.startswith("\\??\\"):
        return path[4:]
    return path


def pretty_link_target(path: str) -> str:
    """Make Windows' odd link-target spelling friendly (Global\\C:\\... -> C:\\...)."""

    shown = display_path(path)
    if shown.lower().startswith("global\\") and re.match(r"^global\\[a-z]:[\\/]", shown, re.I):
        shown = shown[7:]
    return shown


def _expand(path: str) -> str:
    return os.path.expandvars(os.path.expanduser(path.strip().strip('"')))


def _is_unc(path: str) -> bool:
    return path.startswith("\\\\") and not path.startswith("\\\\?\\")


def _drive_type(root: str) -> int:
    """Return Win32 drive type, or -1 when unavailable."""

    try:
        import ctypes

        return int(ctypes.windll.kernel32.GetDriveTypeW(root))
    except Exception:
        return -1


def probe_path(path: str) -> str:
    """Classify a local path as ``ok``, ``missing``, ``network`` or ``unknown``.

    Never touches network paths. Access-denied and other ambiguous errors are
    reported as ``unknown`` so they are not mistaken for missing files.
    """

    if not path:
        return "unknown"
    path = display_path(_expand(path))
    if _is_unc(path):
        return "network"
    if _SCHEME_RE.match(path) and not re.match(r"^[A-Za-z]:[\\/]", path):
        return "unknown"
    if _ENV_TOKEN_RE.search(path) or any(ch in path for ch in "*?<>|\r\n"):
        return "unknown"
    drive, rest = ntpath.splitdrive(path)
    if not drive:
        return "unknown"
    root = drive + "\\"
    dtype = _drive_type(root)
    if dtype == 4:  # DRIVE_REMOTE
        return "network"
    if dtype in (0, 1):  # unknown / no root (drive letter not present)
        return "missing"
    if dtype == 5:  # CD-ROM: may simply have no media inserted
        return "unknown"
    try:
        os.stat(path)
        return "ok"
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except OSError as exc:
        if getattr(exc, "winerror", None) in _MISSING_WINERRORS:
            return "missing"
        return "unknown"


def normalize_roots(roots: Iterable[str]) -> list[str]:
    """Expand, deduplicate and collapse nested scan roots."""

    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in roots:
        if raw is None:
            continue
        text = str(raw).strip().strip('"')
        if not text:
            continue
        text = display_path(_expand(text))
        try:
            text = ntpath.abspath(text)
        except Exception:
            continue
        if not text:
            continue
        key = ntpath.normcase(text)
        if key not in seen:
            seen.add(key)
            cleaned.append(text)

    # Shortest first so a drive root wins over folders inside it.
    cleaned.sort(key=lambda p: (len(p), p.lower()))
    kept: list[str] = []
    for candidate in cleaned:
        nested = False
        for parent in kept:
            try:
                if ntpath.commonpath([parent, candidate]).lower() == parent.lower():
                    nested = True
                    break
            except ValueError:
                continue
        if not nested:
            kept.append(candidate)
    kept.sort(key=lambda p: p.lower())
    return kept


# --------------------------------------------------------------------------
# .lnk (MS-SHLLINK) parser
# --------------------------------------------------------------------------


def _u16(data: bytes, pos: int) -> int:
    return struct.unpack_from("<H", data, pos)[0]


def _u32(data: bytes, pos: int) -> int:
    return struct.unpack_from("<I", data, pos)[0]


def _ansi_z(data: bytes, start: int, limit: int) -> str:
    if start < 0 or start >= limit:
        return ""
    end = data.find(b"\x00", start, limit)
    if end < 0:
        end = limit
    return data[start:end].decode("mbcs", errors="replace")


def _wide_z(data: bytes, start: int, limit: int) -> str:
    if start < 0 or start + 1 >= limit:
        return ""
    end = start
    while end + 1 < limit:
        if data[end] == 0 and data[end + 1] == 0:
            break
        end += 2
    return data[start:end].decode("utf-16-le", errors="replace")


def _join_base_suffix(base: str, suffix: str) -> str:
    base = (base or "").rstrip("\x00")
    suffix = (suffix or "").rstrip("\x00")
    if not suffix:
        return base
    if not base:
        return suffix
    if base.endswith(("\\", "/")):
        return base + suffix.lstrip("\\/")
    if suffix.startswith(("\\", "/")):
        return base + suffix
    return base + "\\" + suffix


def _parse_link_info(data: bytes, start: int) -> tuple[str, str]:
    """Return ``(kind, target)`` from a LinkInfo structure at *start*."""

    if start + 0x1C > len(data):
        raise CorruptShortcut("truncated LinkInfo")
    size = _u32(data, start)
    header = _u32(data, start + 4)
    flags = _u32(data, start + 8)
    vol_off = _u32(data, start + 0x0C)
    local_off = _u32(data, start + 0x10)
    net_off = _u32(data, start + 0x14)
    suffix_off = _u32(data, start + 0x18)
    if size < 0x1C or header < 0x1C or start + size > len(data):
        raise CorruptShortcut("bad LinkInfo size")
    limit = start + size

    local_uni = 0
    suffix_uni = 0
    if header >= 0x24:
        if start + 0x24 > limit:
            raise CorruptShortcut("bad LinkInfo header")
        local_uni = _u32(data, start + 0x1C)
        suffix_uni = _u32(data, start + 0x20)

    def read_ansi(offset: int) -> str:
        if not offset or offset >= size:
            return ""
        return _ansi_z(data, start + offset, limit)

    def read_wide(offset: int) -> str:
        if not offset or offset >= size:
            return ""
        return _wide_z(data, start + offset, limit)

    suffix = read_wide(suffix_uni) or read_ansi(suffix_off)

    local_base = ""
    if flags & 0x01:
        local_base = read_wide(local_uni) or read_ansi(local_off)
        if local_base:
            return "local", _join_base_suffix(local_base, suffix)

    if flags & 0x02 and net_off and net_off + 0x14 <= size:
        cn = start + net_off
        cn_size = _u32(data, cn)
        net_name_off = _u32(data, cn + 8)
        if cn_size < 0x14 or cn + cn_size > limit:
            raise CorruptShortcut("bad CommonNetworkRelativeLink")
        cn_limit = cn + cn_size
        net_name_uni = 0
        if cn_size >= 0x1C:
            net_name_uni = _u32(data, cn + 0x14)
        net_name = ""
        if net_name_uni and net_name_uni < cn_size:
            net_name = _wide_z(data, cn + net_name_uni, cn_limit)
        if not net_name and net_name_off and net_name_off < cn_size:
            net_name = _ansi_z(data, cn + net_name_off, cn_limit)
        if net_name:
            return "network", _join_base_suffix(net_name, suffix)

    return "", ""


def _parse_string_data(data: bytes, pos: int, flags: int) -> tuple[dict[str, str], int]:
    unicode_strings = bool(flags & IS_UNICODE)
    fields = [
        ("description", HAS_NAME),
        ("relative_path", HAS_RELATIVE_PATH),
        ("working_dir", HAS_WORKING_DIR),
        ("arguments", HAS_ARGUMENTS),
        ("icon_location", HAS_ICON_LOCATION),
    ]
    out: dict[str, str] = {}
    for name, bit in fields:
        if not (flags & bit):
            continue
        if pos + 2 > len(data):
            raise CorruptShortcut("truncated StringData count")
        count = _u16(data, pos)
        pos += 2
        nbytes = count * 2 if unicode_strings else count
        if pos + nbytes > len(data):
            raise CorruptShortcut("truncated StringData value")
        raw = data[pos:pos + nbytes]
        pos += nbytes
        if unicode_strings:
            out[name] = raw.decode("utf-16-le", errors="replace").rstrip("\x00")
        else:
            out[name] = raw.decode("mbcs", errors="replace").rstrip("\x00")
    return out, pos


def _idlist_ext_name(item: bytes, ext: int) -> str:
    """Unicode name from a BEEF0004 file-entry extension block, or ''."""

    size = _u16(item, ext)
    if _u32(item, ext + 4) != 0xBEEF0004 or size < 0x14 or ext + size > len(item):
        return ""
    name_off = _u32(item, ext + 0x10)
    if name_off < 0x14 or name_off >= size:
        return ""
    raw = item[ext + name_off:ext + size]
    end = 0
    while end + 1 < len(raw) and raw[end:end + 2] != b"\x00\x00":
        end += 2
    return raw[:end].decode("utf-16-le", errors="replace")


def _idlist_file_name(item: bytes) -> str:
    """Long name from a 0x31/0x32 file-entry shell item, or ''."""

    if len(item) < 15:
        return ""
    nul = item.find(b"\x00", 14)
    if nul < 0:
        return ""
    ansi = item[14:nul].decode("mbcs", errors="replace")
    pos = (nul + 2) & ~1  # extension blocks start at the next even offset
    while pos + 8 <= len(item):
        size = _u16(item, pos)
        if size < 8 or pos + size > len(item):
            break
        name = _idlist_ext_name(item, pos)
        if name:
            return name
        pos += size
    return ansi


def _parse_idlist_path(data: bytes) -> str:
    """Extract a plain filesystem path from a LinkTargetIDList, or ''.

    Handles the common Explorer layout: My Computer root (0x1F), drive (0x2F),
    then file-entry items (0x31 folder / 0x32 file). Shell-only or virtual
    IDLists (Control Panel, UWP apps, libraries, ...) return ''.
    """

    items: list[bytes] = []
    pos = 0
    terminated = False
    while pos + 2 <= len(data):
        size = _u16(data, pos)
        if size == 0:
            terminated = True
            break
        if size < 2 or pos + size > len(data):
            return ""
        items.append(data[pos:pos + size])
        pos += size
    if not items or not terminated:
        return ""
    drive = ""
    parts: list[str] = []
    for item in items:
        if len(item) < 3:
            return ""
        item_type = item[2]
        if item_type == 0x1F:
            continue
        if item_type == 0x2F:
            raw = item[3:]
            end = raw.find(b"\x00")
            if end < 0:
                end = len(raw)
            try:
                name = raw[:end].decode("ascii")
            except UnicodeDecodeError:
                return ""
            if len(name) < 3 or name[1] != ":" or name[2] not in "\\/" or not name[0].isalpha():
                return ""
            drive = name
            parts = []
        elif item_type in (0x31, 0x32):
            name = _idlist_file_name(item)
            if not name:
                return ""
            parts.append(name)
        else:
            return ""
    if not drive:
        return ""
    if not parts:
        return drive
    return drive.rstrip("\\/") + "\\" + "\\".join(parts)


def _parse_extra_blocks(data: bytes, pos: int) -> dict[str, str]:
    """Scan ExtraData blocks for the EnvironmentVariableDataBlock."""

    found: dict[str, str] = {}
    if pos + 4 > len(data):
        return found
    # MS-SHLLINK specifies a 4-byte zero TerminalBlock before ExtraData, but
    # Windows' own inbox shortcuts (e.g. Character Map.lnk) omit it and start
    # straight with a block. Accept both layouts.
    if _u32(data, pos) == 0:
        pos += 4
    while pos + 8 <= len(data):
        block_size = _u32(data, pos)
        if block_size == 0 or block_size < 8 or pos + block_size > len(data):
            break
        sig = _u32(data, pos + 4)
        if sig == ENV_BLOCK_SIGNATURE and block_size >= 8 + 260 + 2:
            body = pos + 8
            ansi = _ansi_z(data, body, min(body + 260, pos + block_size))
            uni_limit = min(body + 260 + 520, pos + block_size)
            uni = _wide_z(data, body + 260, uni_limit)
            found["env_target"] = uni or ansi
        pos += block_size
    return found


def parse_lnk_bytes(data: bytes) -> ShortcutInfo:
    """Parse a Windows Shell Link (.lnk) binary blob."""

    if len(data) < 0x4C:
        raise CorruptShortcut("too small")
    if _u32(data, 0) != 0x4C or data[4:20] != LNK_CLSID:
        raise CorruptShortcut("bad header")
    flags = _u32(data, 0x14)
    pos = 0x4C
    info = ShortcutInfo(flags=flags)

    if flags & HAS_LINK_TARGET_IDLIST:
        info.has_idlist = True
        if pos + 2 > len(data):
            raise CorruptShortcut("truncated IDList size")
        idlist_size = _u16(data, pos)
        pos += 2
        if pos + idlist_size > len(data):
            raise CorruptShortcut("truncated IDList")
        info.idlist_target = _parse_idlist_path(data[pos:pos + idlist_size])
        pos += idlist_size

    if flags & HAS_LINK_INFO:
        info.has_link_info = True
        kind, target = _parse_link_info(data, pos)
        if target:
            info.target_kind = kind
            info.linkinfo_target = target
        pos += _u32(data, pos)

    strings, pos = _parse_string_data(data, pos, flags)
    info.description = strings.get("description", "")
    info.relative_path = strings.get("relative_path", "")
    info.working_dir = strings.get("working_dir", "")
    info.arguments = strings.get("arguments", "")
    info.icon_location = strings.get("icon_location", "")

    extra = _parse_extra_blocks(data, pos)
    info.env_target = extra.get("env_target", "")
    if info.idlist_target:
        info.target_kind = "idlist"
        info.target = info.idlist_target
    elif info.env_target and (flags & HAS_EXP_STRING):
        info.target_kind = "env"
        info.target = info.env_target
    elif info.linkinfo_target:
        info.target = info.linkinfo_target
    elif info.relative_path:
        info.target_kind = "relative"
        info.target = info.relative_path
    return info


def read_lnk_info(path: str) -> ShortcutInfo:
    with open(path, "rb") as handle:
        data = handle.read(MAX_LNK_BYTES + 1)
    if len(data) > MAX_LNK_BYTES:
        raise CorruptShortcut("file too large to be a shortcut")
    return parse_lnk_bytes(data)


# --------------------------------------------------------------------------
# Reference files (.url / .website / .library-ms)
# --------------------------------------------------------------------------


def _decode_text(data: bytes) -> str:
    if data.startswith(codecs.BOM_UTF8):
        return data[len(codecs.BOM_UTF8):].decode("utf-8", errors="replace")
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        return data.decode("utf-16", errors="replace")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("mbcs", errors="replace")


def _read_text(path: str, max_bytes: int) -> str:
    with open(path, "rb") as handle:
        data = handle.read(max_bytes)
    return _decode_text(data)


def local_path_from_url(value: str) -> tuple[str | None, str]:
    """Interpret a URL-ish reference as a local path when it is one.

    Returns ``(path, 'local')``, ``(None, 'network')`` for UNC file URLs, or
    ``(None, 'not-local')`` for web/mail/shell/relative references.
    """

    value = (value or "").strip().strip('"')
    if not value:
        return None, "not-local"
    low = value.lower()
    if low.startswith("file:"):
        parsed = urllib.parse.urlsplit(value)
        raw_path = urllib.parse.unquote(parsed.path or "")
        netloc = parsed.netloc or ""
        if netloc and netloc.lower() != "localhost":
            return None, "network"
        if re.match(r"^/[A-Za-z]:", raw_path):
            raw_path = raw_path[1:]
        path = _expand(raw_path.replace("/", "\\"))
        if _is_unc(path):
            return None, "network"
        return (path, "local") if path else (None, "not-local")

    expanded = _expand(value)
    if _is_unc(expanded):
        return None, "network"
    if re.match(r"^[A-Za-z]:[\\/]", expanded) or expanded.startswith("%"):
        return expanded, "local"
    return None, "not-local"


def _parse_ini_like(text: str) -> dict[str, str]:
    """Very forgiving INI reader for .url/.website files (keys are global)."""

    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith((";", "#", "[")):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip().lower()] = value.strip()
    return values


def inspect_url_reference(path: str) -> list[tuple[str, str]]:
    """Return ``(target, reason)`` pairs for broken local references."""

    text = _read_text(path, MAX_TEXT_BYTES)
    values = _parse_ini_like(text)
    findings: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    def add(target: str, reason: str) -> None:
        key = (ntpath.normcase(target), reason)
        if key not in seen:
            seen.add(key)
            findings.append((target, reason))

    url_seen = "url" in values
    url_value = values.get("url", "")
    if url_value:
        local, kind = local_path_from_url(url_value)
        if kind == "local" and local:
            status = probe_path(local)
            if status == "missing":
                add(local, "Local URL target not found")
    elif not url_seen or not url_value:
        add("", "No URL recorded in this file")

    icon_raw = values.get("iconfile", "")
    if icon_raw:
        icon_path = _expand(icon_raw.strip('"'))
        if _is_unc(icon_path):
            pass
        elif re.match(r"^[A-Za-z]:[\\/]", icon_path):
            if probe_path(icon_path) == "missing":
                add(icon_path, "Icon file not found")
    return findings


def inspect_library_file(path: str) -> list[tuple[str, str]]:
    """Return broken explicit local locations inside a .library-ms file."""

    text = _read_text(path, MAX_LIBRARY_BYTES)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        return []
    findings: list[tuple[str, str]] = []
    seen: set[str] = set()
    for elem in root.iter():
        tag = elem.tag.rsplit("}", 1)[-1].lower()
        if tag not in ("locationpath", "url", "location"):
            continue
        raw = (elem.text or "").strip()
        if not raw:
            continue
        local, kind = local_path_from_url(raw)
        if kind != "local" or not local:
            continue
        key = ntpath.normcase(local)
        if key in seen:
            continue
        seen.add(key)
        if probe_path(local) == "missing":
            findings.append((local, "Library location not found"))
    return findings


# --------------------------------------------------------------------------
# Single-item inspection
# --------------------------------------------------------------------------


def _resolve_lnk_target(info: ShortcutInfo, lnk_path: str) -> str:
    target = (info.target or "").strip().strip('"')
    if not target:
        return ""
    target = display_path(_expand(target))
    if info.target_kind == "relative" or not ntpath.isabs(target):
        target = ntpath.normpath(ntpath.join(ntpath.dirname(lnk_path), target))
    return target


def inspect_lnk(path: str) -> tuple[Finding | None, bool]:
    """Inspect one .lnk file.

    Returns ``(finding_or_None, resolved)``. ``resolved`` is False for
    shell-only/network shortcuts that were deliberately left unchecked.
    """

    try:
        info = read_lnk_info(path)
    except CorruptShortcut:
        return Finding(KIND_SHORTCUT, path, "", "Not a valid shortcut file"), True
    except OSError:
        raise

    target = _resolve_lnk_target(info, path)
    if not target:
        return None, False
    status = probe_path(target)
    if status == "ok":
        return None, True
    if status == "missing":
        return Finding(KIND_SHORTCUT, path, target, "Target not found"), True
    return None, False


# --------------------------------------------------------------------------
# Scanner
# --------------------------------------------------------------------------


def _inspect_reparse(entry_path: str, st: os.stat_result, stats: ScanStats) -> Finding | None:
    tag = getattr(st, "st_reparse_tag", 0)
    if tag == IO_REPARSE_TAG_SYMLINK:
        kind = KIND_SYMLINK
    elif tag == IO_REPARSE_TAG_MOUNT_POINT:
        kind = KIND_JUNCTION
    else:
        return None

    stats.links_checked += 1
    try:
        raw_target = os.readlink(entry_path)
    except OSError:
        raw_target = ""
    shown = pretty_link_target(raw_target) if raw_target else ""

    # Windows resolves link targets through its own namespace (junctions may
    # use prefixes such as \\?\Global\C:\... or volume GUIDs). Following the
    # link itself with os.stat is the accurate test; only skip obvious network
    # destinations so a dead share can never stall the scan.
    low_raw = raw_target.lower()
    is_network = shown.startswith("\\\\") or low_raw.startswith(("\\\\?\\unc\\", "\\??\\unc\\"))
    if is_network:
        status = "network"
    else:
        try:
            os.stat(entry_path)
            status = "ok"
        except OSError as exc:
            winerror = getattr(exc, "winerror", None)
            if isinstance(exc, (FileNotFoundError, NotADirectoryError)) or winerror in _MISSING_WINERRORS:
                status = "missing"
            else:
                status = "unknown"

    if status == "missing":
        reason = "Link target not found"
        return Finding(kind, entry_path, shown or "(unreadable link target)", reason)
    return None


def _norm_compare(path: str) -> str:
    try:
        return ntpath.normcase(ntpath.normpath(display_path(_expand(path)))).rstrip("\\/")
    except Exception:
        return ntpath.normcase(str(path)).rstrip("\\/")


def _same_or_under(path: str, root: str) -> bool:
    p = _norm_compare(path)
    r = _norm_compare(root)
    if not p or not r:
        return False
    return p == r or p.startswith(r + "\\")


def _local_target_from(link_path: str, target: str) -> str | None:
    """Resolve a finding's target to a local absolute path for rule checks."""

    target = (target or "").strip().strip('"')
    if not target:
        return None
    target = pretty_link_target(target)
    if not target or _is_unc(target):
        return None
    if _SCHEME_RE.match(target) and not re.match(r"^[A-Za-z]:[\\/]", target):
        return None
    target = _expand(target)
    if not target or _is_unc(target):
        return None
    if not ntpath.isabs(target):
        target = ntpath.normpath(ntpath.join(ntpath.dirname(link_path), target))
    return target


def is_cross_drive(link_path: str, target: str) -> bool:
    """True when *link_path* and its local *target* live on different drives."""

    resolved = _local_target_from(link_path, target)
    if not resolved:
        return False
    link_drive = ntpath.splitdrive(display_path(link_path))[0]
    target_drive = ntpath.splitdrive(resolved)[0]
    if not link_drive or not target_drive:
        return False
    return link_drive.lower() != target_drive.lower()


def _should_ignore_finding(finding: Finding, options: ScanOptions, ignore_norms: tuple[str, ...]) -> bool:
    if ignore_norms:
        if any(_same_or_under(finding.path, root) for root in ignore_norms):
            return True
        resolved = _local_target_from(finding.path, finding.target)
        if resolved and any(_same_or_under(resolved, root) for root in ignore_norms):
            return True
    if options.ignore_cross_drive and is_cross_drive(finding.path, finding.target):
        return True
    return False


def _iter_scan(
    roots: list[str],
    stats: ScanStats,
    cancellation,
    on_finding: Callable[[Finding], None],
    on_progress: Callable[[ScanStats, str], None] | None,
    ignore_norms: tuple[str, ...] = (),
):
    last_tick = 0.0
    counter = 0
    for root in roots:
        stack = [root]
        while stack:
            if cancellation is not None and cancellation.is_set():
                return
            current = stack.pop()
            if ignore_norms and any(_same_or_under(current, root_norm) for root_norm in ignore_norms):
                stats.ignored += 1
                continue
            try:
                iterator = os.scandir(current)
            except OSError:
                stats.skipped += 1
                continue
            stats.dirs_visited += 1
            with iterator as entries:
                for entry in entries:
                    counter += 1
                    if (counter & 0x7F) == 0:
                        if cancellation is not None and cancellation.is_set():
                            return
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        stats.skipped += 1
                        continue

                    path = entry.path
                    tag = getattr(st, "st_reparse_tag", 0)
                    if tag in (IO_REPARSE_TAG_SYMLINK, IO_REPARSE_TAG_MOUNT_POINT):
                        stats.files_checked += 1
                        try:
                            finding = _inspect_reparse(path, st, stats)
                        except OSError:
                            stats.skipped += 1
                            finding = None
                        if finding is not None:
                            on_finding(finding)
                        continue

                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        is_dir = False

                    if is_dir:
                        stack.append(path)
                    else:
                        stats.files_checked += 1
                        ext = ntpath.splitext(entry.name)[1].lower()
                        if ext == ".lnk":
                            stats.shortcuts_checked += 1
                            try:
                                finding, resolved = inspect_lnk(path)
                            except OSError:
                                stats.skipped += 1
                                finding, resolved = None, True
                            if not resolved:
                                stats.unresolved += 1
                            if finding is not None:
                                on_finding(finding)
                        elif ext in (".url", ".website"):
                            stats.references_checked += 1
                            try:
                                refs = inspect_url_reference(path)
                            except OSError:
                                stats.skipped += 1
                                refs = []
                            for target, reason in refs:
                                on_finding(Finding(KIND_REFERENCE, path, target, reason))
                        elif ext == ".library-ms":
                            stats.references_checked += 1
                            try:
                                refs = inspect_library_file(path)
                            except OSError:
                                stats.skipped += 1
                                refs = []
                            for target, reason in refs:
                                on_finding(Finding(KIND_REFERENCE, path, target, reason))

                    if on_progress is not None:
                        now = time.monotonic()
                        if now - last_tick >= 0.2:
                            last_tick = now
                            on_progress(replace(stats), current)


def scan_roots(
    roots: Iterable[str],
    *,
    on_finding: Callable[[Finding], None] | None = None,
    on_progress: Callable[[ScanStats, str], None] | None = None,
    cancel=None,
    options: ScanOptions | None = None,
) -> ScanResult:
    """Scan *roots* recursively for broken shortcuts, references and links.

    ``cancel`` may be a :class:`threading.Event` (or any object with
    ``is_set()``). ``options`` can suppress cross-drive missing targets and
    the Shortcut Mirror saved-state folder. The scan never follows
    symlinks/junctions and never modifies files.
    """

    options = options or ScanOptions()
    started = time.monotonic()
    normalized = normalize_roots(roots)
    stats = ScanStats()
    findings: list[Finding] = []
    cancelled = False
    ignore_norms: list[str] = []
    if options.ignore_mirror and options.mirror_path:
        ignore_norms.append(_norm_compare(options.mirror_path))
    if options.ignore_internal_windows:
        for internal_path in options.internal_windows_paths:
            if internal_path:
                ignore_norms.append(_norm_compare(internal_path))
    ignore_norms = list(dict.fromkeys(ignore_norms))
    ignore_tuple = tuple(ignore_norms)

    def handle(finding: Finding) -> None:
        if _should_ignore_finding(finding, options, ignore_tuple):
            stats.ignored += 1
            return
        findings.append(finding)
        if on_finding is not None:
            on_finding(finding)

    _iter_scan(normalized, stats, cancel, handle, on_progress, ignore_tuple)
    if cancel is not None and cancel.is_set():
        cancelled = True
    return ScanResult(
        findings=findings,
        stats=stats,
        cancelled=cancelled,
        seconds=round(time.monotonic() - started, 3),
        roots=normalized,
    )


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------


def write_csv(findings: Iterable[Finding], path: str) -> int:
    """Write findings as UTF-8 (BOM) CSV. Returns the number of rows."""

    count = 0
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_COLUMNS)
        for f in findings:
            writer.writerow([f.kind, f.name, f.folder, f.target, f.reason, f.path])
            count += 1
    return count
