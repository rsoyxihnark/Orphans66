"""Core tests for Orphans66. Run with: python -B -m unittest discover -s tests -v"""

from __future__ import annotations

import csv
import ntpath
import os
import shutil
import struct
import subprocess
import sys
import threading
import types
import unittest
import uuid
from unittest import mock

sys.dont_write_bytecode = True
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT not in sys.path:
    sys.path.insert(0, PROJECT)

from orphans66 import config, core

TEMP_ROOT = r"D:\+ Repository\Persona\Temp"


def _make_linkinfo(local_base: str | None = None, suffix: str = "", net_name: str | None = None) -> bytes:
    flags = 0
    body = b""
    local_off = suffix_off = net_off = 0
    header_size = 0x24
    if local_base is not None:
        flags |= 0x01
        local_b = local_base.encode("mbcs") + b"\x00"
        local_off = header_size
        body += local_b
    if suffix:
        suffix_b = suffix.encode("mbcs") + b"\x00"
        suffix_off = header_size + len(body)
        body += suffix_b
    if net_name is not None:
        flags |= 0x02
        # Place CNRL after local/suffix body; its offsets are relative to itself.
        net_off = header_size + len(body)
        net_name_b = net_name.encode("mbcs") + b"\x00"
        cnrl_size = 0x14 + len(net_name_b)
        cnrl = struct.pack("<IIIII", cnrl_size, 0, 0x14, 0, 0) + net_name_b
        body += cnrl
    total = header_size + len(body)
    header = struct.pack(
        "<IIIIIIIII", total, header_size, flags, 0, local_off, net_off, suffix_off, 0, 0
    )
    return header + body


def _string_data(values: list[str], unicode_strings: bool) -> bytes:
    out = b""
    for value in values:
        raw = value.encode("utf-16-le") if unicode_strings else value.encode("mbcs")
        out += struct.pack("<H", len(value)) + raw
    return out


def _env_block(value: str) -> bytes:
    ansi = value.encode("mbcs")[:259].ljust(260, b"\x00")
    wide = value.encode("utf-16-le")[:518].ljust(520, b"\x00")
    body = ansi + wide
    return struct.pack("<II", 8 + len(body), 0xA0000001) + body


def _dummy_block() -> bytes:
    return struct.pack("<II", 0x10, 0xA0000009) + b"\x00" * 8


def _idlist_item(payload: bytes) -> bytes:
    return struct.pack("<H", len(payload) + 2) + payload


def _idlist_root_mycomputer() -> bytes:
    return _idlist_item(b"\x1f\x50" + bytes.fromhex("e04fd020ea3a6910a2d808002b30309d"))


def _idlist_drive(name: str) -> bytes:
    raw = b"\x2f" + name.encode("ascii") + b"\x00"
    if len(raw) % 2:
        raw += b"\x00"
    return _idlist_item(raw)


def _idlist_entry(name: str, item_type: int = 0x31, short_name: str | None = None) -> bytes:
    ansi = short_name if short_name is not None else name
    payload = struct.pack("<B", item_type) + b"\x00" * 11 + ansi.encode("mbcs") + b"\x00"
    if len(payload) % 2:
        payload += b"\x00"
    uni = name.encode("utf-16-le") + b"\x00\x00"
    ext_size = 0x2E + len(uni)
    ext = bytearray(0x2E)
    struct.pack_into("<HH", ext, 0, ext_size, 9)
    struct.pack_into("<I", ext, 4, 0xBEEF0004)
    struct.pack_into("<I", ext, 0x10, 0x2E)
    payload += bytes(ext) + uni
    return _idlist_item(payload)


def _make_idlist(*items: bytes) -> bytes:
    return b"".join(items) + b"\x00\x00"


def build_lnk(
    flags: int = 0,
    *,
    idlist: bytes = b"",
    linkinfo: bytes = b"",
    strings: tuple[str, ...] = (),
    extra_blocks: bytes = b"",
    leading_terminal: bool = True,
    trailing_terminal: bool = True,
) -> bytes:
    out = struct.pack("<I", 0x4C) + core.LNK_CLSID + struct.pack("<I", flags)
    out += b"\x00" * (0x4C - 4 - 16 - 4)
    if flags & core.HAS_LINK_TARGET_IDLIST:
        out += struct.pack("<H", len(idlist)) + idlist
    if flags & core.HAS_LINK_INFO:
        out += linkinfo
    if strings:
        out += _string_data(list(strings), bool(flags & core.IS_UNICODE))
    if extra_blocks:
        if leading_terminal:
            out += struct.pack("<I", 0)
        out += extra_blocks
    if trailing_terminal:
        out += struct.pack("<I", 0)
    return out


class LnkParserTests(unittest.TestCase):
    def test_local_linkinfo_with_suffix_and_strings(self):
        info_bytes = _make_linkinfo(local_base="C:\\Some Folder\\", suffix="app.exe")
        strings = ("My app", "..\\Some Folder\\app.exe", "C:\\Some Folder", "--flag", "shell32.dll")
        flags = (
            core.HAS_LINK_INFO | core.IS_UNICODE | core.HAS_NAME | core.HAS_RELATIVE_PATH
            | core.HAS_WORKING_DIR | core.HAS_ARGUMENTS | core.HAS_ICON_LOCATION
        )
        info = core.parse_lnk_bytes(build_lnk(flags, linkinfo=info_bytes, strings=strings))
        self.assertEqual(info.target_kind, "local")
        self.assertEqual(info.linkinfo_target, "C:\\Some Folder\\app.exe")
        self.assertEqual(info.target, "C:\\Some Folder\\app.exe")
        self.assertEqual(info.description, "My app")
        self.assertEqual(info.working_dir, "C:\\Some Folder")
        self.assertEqual(info.arguments, "--flag")
        self.assertEqual(info.icon_location, "shell32.dll")

    def test_local_linkinfo_without_trailing_separator(self):
        info_bytes = _make_linkinfo(local_base="C:\\Some Folder", suffix="app.exe")
        info = core.parse_lnk_bytes(build_lnk(core.HAS_LINK_INFO, linkinfo=info_bytes))
        self.assertEqual(info.target, "C:\\Some Folder\\app.exe")

    def test_network_linkinfo(self):
        info_bytes = _make_linkinfo(net_name="\\\\server\\share", suffix="folder\\file.txt")
        info = core.parse_lnk_bytes(build_lnk(core.HAS_LINK_INFO, linkinfo=info_bytes))
        self.assertEqual(info.target_kind, "network")
        self.assertEqual(info.target, "\\\\server\\share\\folder\\file.txt")

    def test_env_block_standard_terminal(self):
        flags = core.HAS_EXP_STRING | core.IS_UNICODE
        blob = build_lnk(
            flags,
            extra_blocks=_env_block("%SystemRoot%\\System32\\cmd.exe"),
            leading_terminal=True,
            trailing_terminal=True,
        )
        info = core.parse_lnk_bytes(blob)
        self.assertEqual(info.target_kind, "env")
        self.assertEqual(info.env_target, "%SystemRoot%\\System32\\cmd.exe")

    def test_env_block_without_leading_terminal_real_world_quirk(self):
        flags = core.HAS_EXP_STRING | core.IS_UNICODE
        blocks = _dummy_block() + _env_block("%windir%\\system32\\notepad.exe")
        blob = build_lnk(
            flags,
            extra_blocks=blocks,
            leading_terminal=False,
            trailing_terminal=True,
        )
        info = core.parse_lnk_bytes(blob)
        self.assertEqual(info.env_target, "%windir%\\system32\\notepad.exe")
        self.assertEqual(info.target_kind, "env")

    def test_relative_path_only(self):
        flags = core.HAS_RELATIVE_PATH | core.IS_UNICODE
        info = core.parse_lnk_bytes(build_lnk(flags, strings=("..\\target.txt",)))
        self.assertEqual(info.target_kind, "relative")
        self.assertEqual(info.target, "..\\target.txt")

    def test_idlist_filesystem_target_wins_over_stale_relative_path(self):
        idlist = _make_idlist(
            _idlist_root_mycomputer(),
            _idlist_drive("C:\\"),
            _idlist_entry("Windows", 0x31),
            _idlist_entry("system32", 0x31),
            _idlist_entry("control.exe", 0x32),
        )
        flags = (
            core.HAS_LINK_TARGET_IDLIST | core.HAS_RELATIVE_PATH | core.HAS_WORKING_DIR
            | core.IS_UNICODE
        )
        blob = build_lnk(
            flags,
            idlist=idlist,
            strings=("..\\..\\..\\system32\\control.exe", "C:\\Windows\\system32"),
        )
        info = core.parse_lnk_bytes(blob)
        self.assertEqual(info.idlist_target, r"C:\Windows\system32\control.exe")
        self.assertEqual(info.target_kind, "idlist")
        self.assertEqual(info.target, r"C:\Windows\system32\control.exe")
        self.assertEqual(info.relative_path, r"..\..\..\system32\control.exe")
        self.assertEqual(info.working_dir, r"C:\Windows\system32")
        self.assertEqual(
            core._resolve_lnk_target(
                info,
                r"D:\GoogleDrive\Clementine-Dev\MOD - AtlasDesktop\3. General Configuration\File Sharing\Sharing Settings.lnk",
            ),
            r"C:\Windows\system32\control.exe",
        )

    def test_idlist_unicode_long_names_from_extension_block(self):
        idlist = _make_idlist(
            _idlist_root_mycomputer(),
            _idlist_drive("C:\\"),
            _idlist_entry("Program Files (x86)", 0x31, short_name="PROGRA~2"),
            _idlist_entry("My Ünïcode App.exe", 0x32, short_name="MYUNIC~1.EXE"),
        )
        info = core.parse_lnk_bytes(build_lnk(core.HAS_LINK_TARGET_IDLIST, idlist=idlist))
        self.assertEqual(info.target_kind, "idlist")
        self.assertEqual(info.target, "C:\\Program Files (x86)\\My Ünïcode App.exe")

    def test_idlist_wins_over_linkinfo_env_and_relative(self):
        idlist = _make_idlist(
            _idlist_root_mycomputer(),
            _idlist_drive("C:\\"),
            _idlist_entry("Windows", 0x31),
            _idlist_entry("system32", 0x31),
            _idlist_entry("control.exe", 0x32),
        )
        flags = (
            core.HAS_LINK_TARGET_IDLIST | core.HAS_LINK_INFO | core.HAS_EXP_STRING
            | core.HAS_RELATIVE_PATH | core.IS_UNICODE
        )
        blob = build_lnk(
            flags,
            idlist=idlist,
            linkinfo=_make_linkinfo(local_base=r"C:\Other Folder\other.exe"),
            strings=("..\\other.exe",),
            extra_blocks=_env_block(r"%SystemRoot%\System32\notepad.exe"),
        )
        info = core.parse_lnk_bytes(blob)
        self.assertEqual(info.target_kind, "idlist")
        self.assertEqual(info.target, r"C:\Windows\system32\control.exe")
        self.assertEqual(info.linkinfo_target, r"C:\Other Folder\other.exe")
        self.assertEqual(info.env_target, r"%SystemRoot%\System32\notepad.exe")

    def test_virtual_or_malformed_idlist_falls_back(self):
        virtual = _make_idlist(_idlist_root_mycomputer(), _idlist_item(b"\x74" + b"\x00" * 20))
        flags = core.HAS_LINK_TARGET_IDLIST | core.HAS_RELATIVE_PATH | core.IS_UNICODE
        info = core.parse_lnk_bytes(build_lnk(flags, idlist=virtual, strings=("..\\target.txt",)))
        self.assertEqual(info.idlist_target, "")
        self.assertEqual(info.target_kind, "relative")
        self.assertEqual(info.target, r"..\target.txt")

        shell_only = _make_idlist(_idlist_root_mycomputer())
        info = core.parse_lnk_bytes(build_lnk(core.HAS_LINK_TARGET_IDLIST, idlist=shell_only))
        self.assertEqual(info.target, "")

        malformed = b"\x20\x00\x1f\x00"  # item claims 32 bytes but IDList ends early
        info = core.parse_lnk_bytes(
            build_lnk(
                core.HAS_LINK_TARGET_IDLIST | core.HAS_RELATIVE_PATH | core.IS_UNICODE,
                idlist=malformed,
                strings=("target.txt",),
            )
        )
        self.assertEqual(info.idlist_target, "")
        self.assertEqual(info.target, "target.txt")

    def test_shell_only_shortcut_is_unresolved_not_broken(self):
        blob = build_lnk(core.IS_UNICODE | core.HAS_NAME, strings=("Shell thing",))
        info = core.parse_lnk_bytes(blob)
        self.assertEqual(info.target, "")
        self.assertEqual(info.has_link_info, False)

    def test_corrupt_shortcuts(self):
        for blob in (b"", b"not a shortcut", b"\x00" * 0x4C):
            with self.assertRaises(core.CorruptShortcut):
                core.parse_lnk_bytes(blob)

    def test_scan_skips_unresolved_and_flags_corrupt(self):
        fixture = _Fixture("lnk-scan")
        try:
            corrupt = fixture.write("corrupt.lnk", b"garbage")
            shell_only = fixture.write("shell-only.lnk", build_lnk(core.IS_UNICODE | core.HAS_NAME, strings=("x",)))
            result = core.scan_roots([fixture.path])
            paths = {f.path for f in result.findings}
            self.assertIn(corrupt, paths)
            self.assertNotIn(shell_only, paths)
            finding = next(f for f in result.findings if f.path == corrupt)
            self.assertEqual(finding.kind, core.KIND_SHORTCUT)
            self.assertEqual(finding.reason, "Not a valid shortcut file")
        finally:
            fixture.destroy()


class ReferenceAndProbeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = _Fixture("refs")

    def tearDown(self):
        self.fixture.destroy()

    def test_probe_path(self):
        existing = self.fixture.write("exists.txt", b"hi")
        self.assertEqual(core.probe_path(existing), "ok")
        self.assertEqual(core.probe_path(os.path.join(self.fixture.path, "nope.txt")), "missing")
        self.assertEqual(core.probe_path("\\\\server\\share\\file.txt"), "network")
        self.assertEqual(core.probe_path("%ORPHANS66_NO_SUCH_VAR_XYZ%\\file.txt"), "unknown")

    def test_web_url_is_not_flagged(self):
        url = self.fixture.write(
            "web.url",
            "[InternetShortcut]\r\nURL=https://example.com/somewhere\r\n".encode(),
        )
        self.assertEqual(core.inspect_url_reference(url), [])

    def test_local_file_url_missing_and_existing(self):
        existing = self.fixture.write("exists.txt", b"hi")
        missing = os.path.join(self.fixture.path, "missing file.txt")
        ok_url = self.fixture.write(
            "ok.url",
            "[InternetShortcut]\r\nURL=file:///" + existing.replace("\\", "/") + "\r\n",
        )
        bad_url = self.fixture.write(
            "bad.url",
            "[InternetShortcut]\r\nURL=file:///" + missing.replace("\\", "/") + "\r\n",
        )
        self.assertEqual(core.inspect_url_reference(ok_url), [])
        self.assertEqual(
            core.inspect_url_reference(bad_url),
            [(missing, "Local URL target not found")],
        )

    def test_icon_reference_and_website(self):
        missing_icon = os.path.join(self.fixture.path, "gone.ico")
        url = self.fixture.write(
            "site.url",
            "[InternetShortcut]\r\nURL=https://example.com\r\nIconFile=" + missing_icon + "\r\n",
        )
        self.assertEqual(core.inspect_url_reference(url), [(missing_icon, "Icon file not found")])

        missing_site = os.path.join(self.fixture.path, "site-local.html")
        website = self.fixture.write(
            "local.website",
            "[InternetShortcut]\r\nURL=file:///" + missing_site.replace("\\", "/") + "\r\n",
        )
        self.assertEqual(
            core.inspect_url_reference(website),
            [(missing_site, "Local URL target not found")],
        )

    def test_url_without_url_key(self):
        url = self.fixture.write("empty.url", b"[InternetShortcut]\r\n")
        self.assertEqual(core.inspect_url_reference(url), [("", "No URL recorded in this file")])

    def test_library_references(self):
        existing = os.path.join(self.fixture.path, "exists")
        os.mkdir(existing)
        self.fixture.track("dir", existing)
        missing = os.path.join(self.fixture.path, "vanished")
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<libraryDescription xmlns="http://schemas.microsoft.com/windows/2009/library">
  <name>Test</name>
  <searchConnectorDescriptionList>
    <searchConnectorDescription>
      <simpleLocation><url>knownfolder:{{FDD39AD0-238F-46AF-ADB4-6C85480369C7}}</url></simpleLocation>
    </searchConnectorDescription>
  </searchConnectorDescriptionList>
  <locations>
    <locationPath>{existing}</locationPath>
    <locationPath>{missing}</locationPath>
    <url>file:///{missing.replace(chr(92), "/")}</url>
  </locations>
</libraryDescription>"""
        lib = self.fixture.write("test.library-ms", xml.encode("utf-8"))
        findings = core.inspect_library_file(lib)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0], (missing, "Library location not found"))

    def test_invalid_library_is_silently_ignored(self):
        lib = self.fixture.write("bad.library-ms", b"<not-xml")
        self.assertEqual(core.inspect_library_file(lib), [])


class LinkAndScanTests(unittest.TestCase):
    def setUp(self):
        self.fixture = _Fixture("scan")

    def tearDown(self):
        self.fixture.destroy()

    def test_broken_and_good_lnk_and_real_finding(self):
        missing = os.path.join(self.fixture.path, "gone.exe")
        linkinfo = _make_linkinfo(local_base=missing)
        broken = self.fixture.write(
            "broken.lnk", build_lnk(core.HAS_LINK_INFO, linkinfo=linkinfo)
        )
        existing = self.fixture.write("exists.exe", b"MZ")
        good = self.fixture.write(
            "good.lnk", build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=existing))
        )
        result = core.scan_roots([self.fixture.path])
        paths = [f.path for f in result.findings]
        self.assertIn(broken, paths)
        self.assertNotIn(good, paths)
        finding = next(f for f in result.findings if f.path == broken)
        self.assertEqual(finding.kind, core.KIND_SHORTCUT)
        self.assertEqual(finding.target, missing)
        self.assertEqual(finding.reason, "Target not found")
        self.assertEqual(result.stats.shortcuts_checked, 2)

    def test_scan_uses_idlist_target_over_stale_relative_path(self):
        idlist = _make_idlist(
            _idlist_root_mycomputer(),
            _idlist_drive("C:\\"),
            _idlist_entry("Windows", 0x31),
            _idlist_entry("system32", 0x31),
            _idlist_entry("control.exe", 0x32),
        )
        flags = core.HAS_LINK_TARGET_IDLIST | core.HAS_RELATIVE_PATH | core.IS_UNICODE
        sharing = self.fixture.write(
            "Sharing Settings.lnk",
            build_lnk(flags, idlist=idlist, strings=("..\\..\\..\\system32\\control.exe",)),
        )
        result = core.scan_roots([self.fixture.path])
        self.assertEqual(result.findings, [])
        self.assertNotIn(sharing, [f.path for f in result.findings])
        self.assertEqual(result.stats.shortcuts_checked, 1)

    def test_broken_junction_and_symlink(self):
        target = os.path.join(self.fixture.path, "junction-target")
        os.mkdir(target)
        self.fixture.track("dir", target)
        junction = os.path.join(self.fixture.path, "broken-junction")
        made = subprocess.run(
            ["cmd", "/c", "mklink", "/J", junction, target],
            capture_output=True, text=True,
        )
        if made.returncode != 0:
            self.skipTest(f"could not create junction: {made.stderr or made.stdout}")
        self.fixture.track("dir", junction)
        os.rename(target, target + "-moved")
        self.fixture.track("dir", target + "-moved")
        # target stays missing; junction now dangles

        symlink = os.path.join(self.fixture.path, "broken-symlink.txt")
        try:
            os.symlink("missing-symlink-target.txt", symlink)
            self.fixture.track("file", symlink)
            can_symlink = True
        except OSError:
            can_symlink = False

        result = core.scan_roots([self.fixture.path])
        kinds = {os.path.basename(f.path): f for f in result.findings}
        self.assertIn("broken-junction", kinds)
        jun = kinds["broken-junction"]
        self.assertEqual(jun.kind, core.KIND_JUNCTION)
        self.assertTrue(jun.target.lower().endswith("junction-target"), jun.target)
        self.assertEqual(jun.reason, "Link target not found")
        if can_symlink:
            self.assertIn("broken-symlink.txt", kinds)
            sym = kinds["broken-symlink.txt"]
            self.assertEqual(sym.kind, core.KIND_SYMLINK)
            self.assertEqual(sym.target, "missing-symlink-target.txt")

    def test_valid_junction_is_not_flagged_or_traversed(self):
        outside = _Fixture("outside-target")
        scan_dir = os.path.join(self.fixture.path, "scan-only")
        os.mkdir(scan_dir)
        self.fixture.track("dir", scan_dir)
        try:
            # Broken shortcut hidden behind a valid junction; must not be found
            # through the junction, and dirs_visited shows we did not descend.
            outside.write(
                "hidden-broken.lnk",
                build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(outside.path, "gone"))),
            )
            junction = os.path.join(scan_dir, "good-junction")
            made = subprocess.run(
                ["cmd", "/c", "mklink", "/J", junction, outside.path],
                capture_output=True, text=True,
            )
            if made.returncode != 0:
                self.skipTest("could not create valid junction")
            self.fixture.track("dir", junction)
            result = core.scan_roots([scan_dir])
            self.assertEqual(result.findings, [])
            self.assertEqual(result.stats.links_checked, 1)
            self.assertEqual(result.stats.dirs_visited, 1)
            self.assertEqual(result.stats.files_checked, 1)
        finally:
            outside.destroy()

    def test_reparse_global_prefix_is_valid_when_link_follows(self):
        self.assertEqual(
            core.display_path("\\\\?\\Global\\C:\\Users\\x\\INetCache\\Low\\IE"),
            "Global\\C:\\Users\\x\\INetCache\\Low\\IE",
        )
        self.assertEqual(
            core.pretty_link_target("\\\\?\\Global\\C:\\Users\\x\\INetCache\\Low\\IE"),
            "C:\\Users\\x\\INetCache\\Low\\IE",
        )
        st = types.SimpleNamespace(st_reparse_tag=core.IO_REPARSE_TAG_MOUNT_POINT)
        stats = core.ScanStats()
        with mock.patch.object(core.os, "readlink", return_value="\\\\?\\Global\\C:\\Users\\x\\IE"), \
                mock.patch.object(core.os, "stat", return_value=object()):
            self.assertIsNone(core._inspect_reparse(r"C:\fake\Content.IE5", st, stats))
        self.assertEqual(stats.links_checked, 1)

    def test_reparse_missing_and_network_status(self):
        st = types.SimpleNamespace(st_reparse_tag=core.IO_REPARSE_TAG_MOUNT_POINT)
        stats = core.ScanStats()
        missing_err = FileNotFoundError(2, "not found", None, 2)
        with mock.patch.object(core.os, "readlink", return_value="\\\\?\\C:\\missing-target"), \
                mock.patch.object(core.os, "stat", side_effect=missing_err):
            finding = core._inspect_reparse(r"C:\fake\broken", st, stats)
        self.assertIsNotNone(finding)
        self.assertEqual(finding.target, "C:\\missing-target")
        self.assertEqual(finding.reason, "Link target not found")

        with mock.patch.object(core.os, "readlink", return_value="\\\\server\\share\\target"), \
                mock.patch.object(core.os, "stat") as stat_mock:
            self.assertIsNone(core._inspect_reparse(r"C:\fake\\network", st, stats))
            stat_mock.assert_not_called()
        self.assertEqual(stats.links_checked, 2)

    def test_cross_drive_rule(self):
        fixture = self.fixture
        same = fixture.write(
            "same.lnk",
            build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(fixture.path, "gone.exe"))),
        )
        cross_c = fixture.write(
            "cross-c.lnk",
            build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=r"C:\Orphans66-No-Such-Folder\app.exe")),
        )
        cross_url = fixture.write(
            "cross-c.url",
            "[InternetShortcut]\r\nURL=file:///C:/Orphans66-No-Such-Folder/page.html\r\n",
        )
        corrupt = fixture.write("corrupt.lnk", b"garbage")

        base = core.scan_roots([fixture.path])
        self.assertEqual({f.path for f in base.findings}, {same, cross_c, cross_url, corrupt})

        filtered = core.scan_roots([fixture.path], options=core.ScanOptions(ignore_cross_drive=True))
        self.assertEqual({f.path for f in filtered.findings}, {same, corrupt})
        self.assertEqual(filtered.stats.ignored, 2)
        self.assertTrue(core.is_cross_drive(r"C:\Tools\app.lnk", r"D:\Missing\app.exe"))
        self.assertTrue(core.is_cross_drive(r"D:\Tools\app.lnk", r"C:\Missing\app.exe"))
        self.assertFalse(core.is_cross_drive(r"D:\Tools\app.lnk", r"D:\Missing\app.exe"))
        self.assertFalse(core.is_cross_drive(r"D:\Tools\app.lnk", r"..\missing.exe"))

    def test_mirror_rule_prunes_folder_and_filters_targets(self):
        fixture = self.fixture
        mirror = fixture.mkdir("mirror")
        inside = fixture.write(
            r"mirror\inside.lnk",
            build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(mirror, "gone.txt"))),
        )
        outside = fixture.write(
            "outside.lnk",
            build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(mirror, "other-gone.txt"))),
        )
        normal = fixture.write(
            "normal.lnk",
            build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(fixture.path, "gone-normal.txt"))),
        )
        base = core.scan_roots([fixture.path])
        self.assertEqual({f.path for f in base.findings}, {inside, outside, normal})

        opts = core.ScanOptions(ignore_mirror=True, mirror_path=mirror)
        filtered = core.scan_roots([fixture.path], options=opts)
        self.assertEqual([f.path for f in filtered.findings], [normal])
        self.assertEqual(filtered.stats.ignored, 2)  # pruned mirror dir + outside.lnk target
        self.assertEqual(filtered.stats.shortcuts_checked, 2)  # inside.lnk never reached

        direct = core.scan_roots([mirror], options=opts)
        self.assertEqual(direct.findings, [])
        self.assertEqual(direct.stats.ignored, 1)
        self.assertEqual(direct.stats.files_checked, 0)

    def test_internal_windows_rule_prunes_folders_and_filters_targets(self):
        fixture = self.fixture
        sxs = fixture.mkdir("win-sxs")
        containers = fixture.mkdir("containers")
        inside = fixture.write(
            r"win-sxs\inside.lnk",
            build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(sxs, "gone.dll"))),
        )
        targets_sxs = fixture.write(
            "targets-sxs.lnk",
            build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(sxs, "other-gone.dll"))),
        )
        targets_containers = fixture.write(
            "targets-containers.lnk",
            build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(containers, "gone.vhdx"))),
        )
        normal = fixture.write(
            "normal.lnk",
            build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(fixture.path, "gone.txt"))),
        )

        base = core.scan_roots([fixture.path])
        self.assertEqual({f.path for f in base.findings}, {inside, targets_sxs, targets_containers, normal})

        opts = core.ScanOptions(ignore_internal_windows=True, internal_windows_paths=(sxs, containers))
        filtered = core.scan_roots([fixture.path], options=opts)
        self.assertEqual([f.path for f in filtered.findings], [normal])
        self.assertEqual(filtered.stats.ignored, 4)  # 2 pruned dirs + 2 target findings
        self.assertEqual(filtered.stats.shortcuts_checked, 3)  # inside.lnk never reached

        direct = core.scan_roots([sxs], options=opts)
        self.assertEqual(direct.findings, [])
        self.assertEqual(direct.stats.ignored, 1)
        self.assertEqual(direct.stats.files_checked, 0)

    def test_normalize_roots_collapses_nested_and_duplicates(self):
        sub = os.path.join(self.fixture.path, "sub")
        os.mkdir(sub)
        self.fixture.track("dir", sub)
        roots = core.normalize_roots(
            [self.fixture.path, sub, self.fixture.path + "\\", self.fixture.path.upper()]
        )
        self.assertEqual(roots, [self.fixture.path])

    def test_cancel_before_start(self):
        for i in range(3):
            self.fixture.write(f"bad{i}.lnk", build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(self.fixture.path, f"missing{i}"))))
        event = threading.Event()
        event.set()
        result = core.scan_roots([self.fixture.path], cancel=event)
        self.assertTrue(result.cancelled)
        self.assertEqual(result.findings, [])
        self.assertEqual(result.stats.dirs_visited, 0)

    def test_csv_export(self):
        for i in range(3):
            self.fixture.write(
                f"bad{i}.lnk",
                build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=os.path.join(self.fixture.path, f"missing{i}"))),
            )
        result = core.scan_roots([self.fixture.path])
        out = os.path.join(self.fixture.path, "report.csv")
        count = core.write_csv(result.findings, out)
        self.fixture.track("file", out)
        self.assertEqual(count, 3)
        with open(out, "r", encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.reader(handle))
        self.assertEqual(rows[0], core.CSV_COLUMNS)
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[1][0], "Shortcut")

    def test_real_attached_shortcut(self):
        attached = r"D:\+ Repository\wushowhide hide windows update.diagcab.lnk"
        if not os.path.exists(attached):
            self.skipTest("attached shortcut not present")
        info = core.read_lnk_info(attached)
        self.assertEqual(info.target.lower(), r"d:\googledrive\clementine-dev\wushowhide hide windows update.diagcab".lower())
        finding, resolved = core.inspect_lnk(attached)
        self.assertTrue(resolved)
        if os.path.exists(info.target):
            self.assertIsNone(finding)
        else:
            self.assertIsNotNone(finding)
            self.assertEqual(finding.reason, "Target not found")


class ConfigTests(unittest.TestCase):
    def test_defaults_are_on_and_no_disk_io_helpers_exist(self):
        self.assertEqual(
            config.DEFAULT_SETTINGS,
            {"ignore_cross_drive": True, "ignore_mirror": True, "ignore_internal_windows": True},
        )
        self.assertEqual(
            config.DEFAULT_MIRROR_PATH,
            r"D:\GoogleDrive\Clementine-Dev\@ Programs Shortcuts Mirror (Saved State)",
        )
        self.assertEqual(
            config.DEFAULT_INTERNAL_WINDOWS_PATHS,
            (r"C:\ProgramData\Microsoft\Windows\Containers", r"C:\Windows\WinSxS"),
        )
        for name in ("load_settings", "save_settings", "settings_file"):
            self.assertFalse(hasattr(config, name), f"disk settings helper still exists: {name}")


class _Fixture:
    """Explicit, non-recursive test fixture inside Persona\\Temp.

    Cleanup removes only the exact paths this fixture created, in reverse order,
    after asserting containment inside the Temp root. No wildcard or recursive
    delete helpers are used.
    """

    def __init__(self, label: str):
        name = f"orphans66-tests-{label}-{uuid.uuid4().hex[:8]}"
        self.path = os.path.join(TEMP_ROOT, name)
        os.makedirs(self.path, exist_ok=False)
        self._created: list[tuple[str, str]] = [("dir", self.path)]

    def track(self, kind: str, path: str) -> None:
        self._created.append((kind, path))

    def mkdir(self, name: str) -> str:
        path = os.path.join(self.path, name)
        os.makedirs(path, exist_ok=False)
        self._created.append(("dir", path))
        return path

    def write(self, name: str, data: bytes | str) -> str:
        path = os.path.join(self.path, name)
        if isinstance(data, str):
            data = data.encode("utf-8")
        with open(path, "wb") as handle:
            handle.write(data)
        self._created.append(("file", path))
        return path

    def destroy(self) -> None:
        root_abs = os.path.abspath(TEMP_ROOT)
        for kind, path in reversed(self._created):
            resolved = os.path.abspath(path)
            if os.path.commonpath([root_abs, resolved]).lower() != root_abs.lower():
                raise RuntimeError(f"refusing to clean outside Temp: {resolved}")
            try:
                if kind == "dir":
                    os.rmdir(resolved)
                else:
                    os.unlink(resolved)
            except FileNotFoundError:
                pass
            except OSError:
                # Directory may still contain an explicitly tracked child; it
                # will be removed on a later attempt by the caller if needed.
                pass


if __name__ == "__main__":
    unittest.main(verbosity=2)
