"""Withdrawn-window UI flow tests for Orphans66 (no visible windows, no input)."""

from __future__ import annotations

import os
import sys
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest import mock

sys.dont_write_bytecode = True
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT not in sys.path:
    sys.path.insert(0, PROJECT)

from orphans66 import __version__, config, core
from orphans66.ui import Orphans66App, explorer_select_command
from test_core import _Fixture, _make_linkinfo, build_lnk


class UiFlowTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = Orphans66App(self.root)
        self.root.update()

    def tearDown(self):
        try:
            if self.app is not None:
                self.app._on_close()
        except tk.TclError:
            pass
        try:
            if self.root.winfo_exists():
                self.root.destroy()
        except tk.TclError:
            pass

    def _pump_until(self, predicate, timeout=15.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.root.update()
            if predicate():
                return True
            time.sleep(0.01)
        return predicate()

    def _only_scope(self, path: str):
        for scope in self.app._scopes:
            scope["chip"].destroy()
        self.app._scopes.clear()
        self.app._add_scope(path, "fixture", selected=True)
        self.root.update_idletasks()

    def test_initial_state_defaults(self):
        app = self.app
        self.assertGreaterEqual(len(app._scopes), 1)
        self.assertTrue(all(s["chip"].selected for s in app._scopes))
        self.assertEqual(app.scan_btn._text, "Scan for orphans")
        self.assertEqual(app.status_var.get(), "Pick your drives, then let the sniffing begin.")
        self.assertTrue(bool(app.overlay.place_info()))
        self.assertEqual(app.overlay_title.cget("text"), "The orphanage is quiet.")
        self.assertEqual(app.tree.get_children(), ())
        self.assertEqual(app.count_pill.cget("text"), "0")
        self.assertEqual({k: v.cget("text") for k, v in app.stat_labels.items()},
                         {"orphans": "0", "files": "0", "shortcuts": "0", "skipped": "0"})
        self.assertFalse(app.export_btn._enabled)
        for btn in (app.open_btn, app.copy_path_btn, app.copy_target_btn):
            self.assertFalse(btn._enabled)
        self.assertTrue(self.root.winfo_exists())
        self.assertEqual(
            self.root.title(),
            f"Orphans66 v{__version__} — a state-run orphanage for broken shortcuts",
        )
        self.assertIn("v1.1.2", self.root.title())

        # New home-page defaults
        self.assertEqual(app._sort_key, "folder")
        self.assertTrue(app._sort_desc)
        self.assertEqual(app.tree.heading("folder")["text"], "Location ↓")
        self.assertEqual(int(ttk.Style(self.root).lookup("Orphans.Treeview", "rowheight")), 28)
        self.assertEqual(app.f["tree"].cget("size"), 9)
        self.assertTrue(app.rule_cross_chip.selected)
        self.assertTrue(app.rule_mirror_chip.selected)
        self.assertTrue(app.rule_internal_chip.selected)
        self.assertEqual(app.rule_internal_chip._text, "Ignore internal Windows links")
        self.assertNotIn("1 ignored", app.status_var.get())

    def test_chip_toggling(self):
        app = self.app
        before = app._selected_roots()
        target = next((s for s in app._scopes if s["root"].upper() == "D:\\"), None)
        if target is None:
            self.skipTest("no D: drive on this machine")
        target["chip"]._toggle()
        self.assertNotIn("D:\\", [r.upper() for r in app._selected_roots()])
        self.assertIn("D:\\", [r.upper() for r in before])
        target["chip"]._toggle()
        self.assertIn("D:\\", [r.upper() for r in app._selected_roots()])

    def test_rules_are_session_only_with_no_disk_io(self):
        app = self.app
        for name in ("load_settings", "save_settings", "settings_file"):
            self.assertFalse(hasattr(config, name), f"disk settings helper still exists: {name}")
        self.assertNotIn("_settings_path", app.__dict__)
        self.assertTrue(app.rule_cross_chip.selected)
        self.assertTrue(app.rule_mirror_chip.selected)
        self.assertTrue(app.rule_internal_chip.selected)
        app.rule_mirror_chip._toggle()
        app.rule_internal_chip._toggle()
        self.assertFalse(app.rule_mirror_chip.selected)
        self.assertFalse(app.rule_internal_chip.selected)
        self.assertTrue(app.rule_cross_chip.selected)
        self.assertFalse(app.settings["ignore_mirror"])
        self.assertFalse(app.settings["ignore_internal_windows"])
        self.assertTrue(config.DEFAULT_SETTINGS["ignore_mirror"])
        self.assertTrue(config.DEFAULT_SETTINGS["ignore_internal_windows"])

        # A brand-new app starts with all rules ON again: nothing was persisted.
        app._on_close()
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = Orphans66App(self.root)
        self.root.update()
        self.assertTrue(self.app.rule_mirror_chip.selected)
        self.assertTrue(self.app.rule_cross_chip.selected)
        self.assertTrue(self.app.rule_internal_chip.selected)

    def test_open_folder_uses_valid_explorer_select_quoting(self):
        fixture = _Fixture("ui-open")
        try:
            fixture.mkdir("dir with spaces")
            file_path = fixture.write(r"dir with spaces\file with spaces.lnk", b"x")
            finding = core.Finding(core.KIND_SHORTCUT, file_path, r"C:\nowhere\x.exe", "Target not found")
            app = self.app
            app.findings = [finding]
            app._selected_index = 0
            cmd = explorer_select_command(file_path)
            self.assertTrue(cmd.endswith(f'/select,"{file_path}"'), cmd)
            self.assertNotIn(f'"/select,{file_path}"', cmd)
            with mock.patch("orphans66.ui.subprocess.Popen") as popen:
                app._open_selected_folder()
                popen.assert_called_once_with(cmd)
        finally:
            fixture.destroy()

    def test_full_scan_flow_rules_and_filters(self):
        fixture = _Fixture("ui-flow")
        app = self.app
        try:
            existing = fixture.write("exists.exe", b"MZ")
            missing = os.path.join(fixture.path, "gone.exe")
            fixture.write("bad.lnk", build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=missing)))
            fixture.write("good.lnk", build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=existing)))
            fixture.write("corrupt.lnk", b"garbage")
            fixture.write(
                "cross-c.lnk",
                build_lnk(core.HAS_LINK_INFO, linkinfo=_make_linkinfo(local_base=r"C:\Orphans66-No-Such-Folder\app.exe")),
            )
            missing_page = os.path.join(fixture.path, "missing.html")
            fixture.write("page.url", "[InternetShortcut]\r\nURL=file:///" + missing_page.replace("\\", "/") + "\r\n")
            fixture.write("web.url", "[InternetShortcut]\r\nURL=https://example.com\r\n")

            self._only_scope(fixture.path)
            app._start_scan()
            self.assertTrue(app._scanning)
            self.assertEqual(app.scan_btn._text, "Stop scanning")
            self.assertEqual(app.overlay_title.cget("text"), "Sniffing around…")
            self.assertTrue(self._pump_until(lambda: not app._scanning), "scan did not finish in time")
            self.root.update()

            # cross-c.lnk is ignored by the default ON cross-drive rule
            self.assertEqual({f.name for f in app.findings}, {"bad.lnk", "corrupt.lnk", "page.url"})
            self.assertEqual(len(app.tree.get_children()), 3)
            self.assertEqual(app.count_pill.cget("text"), "3")
            self.assertEqual(app.stat_labels["orphans"].cget("text"), "3")
            self.assertEqual(app.stat_labels["shortcuts"].cget("text"), "4")
            self.assertEqual(app.stat_labels["files"].cget("text"), "7")
            self.assertTrue(app.export_btn._enabled)
            self.assertFalse(bool(app.overlay.place_info()))
            self.assertEqual(app.scan_btn._text, "Scan for orphans")
            self.assertTrue(app.status_var.get().startswith("All done in "), app.status_var.get())
            self.assertIn("3 orphans found", app.status_var.get())
            self.assertIn("1 ignored", app.status_var.get())

            # default sort: Location Z->A, then name Z->A within the same folder
            self.assertEqual(app._sort_key, "folder")
            self.assertTrue(app._sort_desc)
            iids = app.tree.get_children()
            names = [app.findings[app._iid_to_index[i]].name for i in iids]
            self.assertEqual(names, ["page.url", "corrupt.lnk", "bad.lnk"])

            # explicit folder ordering: Z folder before A folder
            app.findings = [
                core.Finding(core.KIND_SHORTCUT, r"D:\A Folder\a.lnk", r"D:\A Folder\gone.txt", "Target not found"),
                core.Finding(core.KIND_SHORTCUT, r"D:\Z Folder\z.lnk", r"D:\Z Folder\gone.txt", "Target not found"),
            ]
            app._sort_key = "folder"
            app._sort_desc = True
            app._rebuild_tree()
            order = [app.findings[app._iid_to_index[i]].folder for i in app.tree.get_children()]
            self.assertEqual(order, [r"D:\Z Folder", r"D:\A Folder"])

            # restore the scan findings for the rest of the UI flow checks
            app.findings = []
            app._start_scan()
            self.assertTrue(self._pump_until(lambda: not app._scanning))
            self.root.update()
            self.assertEqual({f.name for f in app.findings}, {"bad.lnk", "corrupt.lnk", "page.url"})
            self.assertEqual(app._sort_key, "folder")
            self.assertTrue(app._sort_desc)

            # select corrupt shortcut: no target -> Copy target disabled
            corrupt_idx = next(i for i, f in enumerate(app.findings) if f.name == "corrupt.lnk")
            app.tree.selection_set(f"f{corrupt_idx}")
            app._on_tree_select()
            self.assertEqual(app.detail_badge.cget("text"), "Shortcut")
            self.assertIn("Not a valid shortcut file", app.detail_meta_var.get())
            self.assertTrue(app.open_btn._enabled)
            self.assertTrue(app.copy_path_btn._enabled)
            self.assertFalse(app.copy_target_btn._enabled)

            # select broken .lnk -> all buttons enabled, clipboard works
            bad = next(f for f in app.findings if f.name == "bad.lnk")
            bad_idx = app.findings.index(bad)
            app.tree.selection_set(f"f{bad_idx}")
            app._on_tree_select()
            meta = app.detail_meta_var.get()
            self.assertTrue(meta.startswith("Points to  "), meta)
            self.assertTrue(meta.endswith("gone.exe    ·    Why  Target not found"), meta)
            self.assertTrue(app.copy_target_btn._enabled)
            app._copy_selected_path()
            self.assertEqual(self.root.clipboard_get(), bad.path)
            app._copy_selected_target()
            self.assertEqual(self.root.clipboard_get(), bad.target)

            # kind filter
            app.kind_var.set("References")
            app._rebuild_tree()
            self.assertEqual(len(app.tree.get_children()), 1)
            self.assertEqual(app.count_pill.cget("text"), "3")
            app.kind_var.set("Junctions")
            app._rebuild_tree()
            self.assertEqual(app.tree.get_children(), ())
            self.assertTrue(bool(app.overlay.place_info()))
            self.assertEqual(app.overlay_title.cget("text"), "No orphans match that filter.")
            app.kind_var.set("All kinds")
            app._rebuild_tree()
            self.assertEqual(len(app.tree.get_children()), 3)

            # text filter
            app.search_entry.set_value("corrupt")
            app._rebuild_tree()
            self.assertEqual(len(app.tree.get_children()), 1)
            app.search_entry.set_value("")
            app._rebuild_tree()
            self.assertEqual(len(app.tree.get_children()), 3)

            # sorting toggles
            app._on_heading("name")  # new column -> ascending
            self.assertEqual(app._sort_key, "name")
            self.assertFalse(app._sort_desc)
            first_iid = app.tree.get_children()[0]
            self.assertEqual(app.findings[app._iid_to_index[first_iid]].name, "bad.lnk")
            app._on_heading("name")
            self.assertTrue(app._sort_desc)
            first_iid = app.tree.get_children()[0]
            self.assertEqual(app.findings[app._iid_to_index[first_iid]].name, "page.url")

            # turning off cross-drive makes cross-c.lnk appear; settings persist; scan resets filters
            app.rule_cross_chip._toggle()
            self.assertFalse(app.rule_cross_chip.selected)
            self.assertTrue(app.status_var.get().startswith("Rules changed"), app.status_var.get())
            self.assertFalse(app.settings["ignore_cross_drive"])
            self.assertTrue(config.DEFAULT_SETTINGS["ignore_cross_drive"])
            app.search_entry.set_value("zzz")
            app.kind_var.set("Junctions")
            app._start_scan()
            self.assertTrue(self._pump_until(lambda: not app._scanning))
            self.root.update()
            self.assertEqual(app.search_entry.value(), "")
            self.assertEqual(app.kind_var.get(), "All kinds")
            self.assertEqual({f.name for f in app.findings}, {"bad.lnk", "corrupt.lnk", "page.url", "cross-c.lnk"})
            self.assertEqual(len(app.tree.get_children()), 4)
            self.assertNotIn("ignored", app.status_var.get())
            self.assertIn("4 orphans found", app.status_var.get())
        finally:
            fixture.destroy()

    def test_min_window_layout(self):
        app = self.app
        self.root.geometry("940x720")
        self.root.update_idletasks()
        self.root.update()
        overlay_req_h = app.overlay.winfo_reqheight()
        holder_h = app.list_holder.winfo_height()
        self.assertGreaterEqual(holder_h, overlay_req_h - 2,
                                f"empty-state overlay {overlay_req_h}px does not fit list area {holder_h}px")


if __name__ == "__main__":
    unittest.main(verbosity=2)
