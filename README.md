# Orphans66

> **A cozy state-run orphanage for broken shortcuts & wayward links.**

Orphans66 is a cute, minimalist Windows GUI that scans your drives (or selected folders) and lists broken shortcuts, stale local references, symlinks and junctions in one tidy place. It is read-only: it finds and lists orphans, lets you open their folder, copy paths or export a list — and never edits or deletes anything.

**Ships as one portable `.exe` — no install, no Python needed, no settings/logs/registry traces.**

![Orphans66 preview](docs/preview.png)

*Preview uses sample findings for illustration.*

---

## Download

- **Direct exe (v1.1.3):** <https://github.com/rsoyxihnark/Orphans66/releases/download/v1.1.3/Orphans66.exe>
- **Releases page:** <https://github.com/rsoyxihnark/Orphans66/releases/latest>
- **Repository:** <https://github.com/rsoyxihnark/Orphans66>

| | |
| --- | --- |
| File | `Orphans66.exe` (single file, portable) |
| Size | 12,977,172 bytes (~12.4 MB) |
| Version | 1.1.3 |
| SHA-256 | `EDB5B28F9322A552B70695D12C8B1350F6FD506AFF2EDC53BEACE18A19DE3FBB` |
| Requires | Windows 10/11 x64. No Python, no runtime, no extra files. |

The exe is unsigned, so Windows SmartScreen may show a "Windows protected your PC" prompt on first run; use **More info → Run anyway** if you trust this repository.

---

## No disk trace

- **No registry writes, no logs, no config/settings files, no temp reports, no analytics.**
- The home-page rule chips live **in memory only** and always start **ON** each launch. Toggling one lasts for the current session only.
- The only files it ever writes are:
  - an **optional CSV/JSON export** you explicitly save from the app or via CLI `--csv`/`--json`;
  - PyInstaller's standard single-file bootloader extraction into a transient `_MEIxxxxx` folder under `%TEMP%` while the exe runs, which is removed on normal exit (verified: zero `_MEI*` leftovers after both CLI and GUI tests).
- No internet access of any kind is made by the app.

If you close it normally, nothing is left behind.

---

## What it checks

| Kind | Files | What is verified |
| --- | --- | --- |
| **Shortcut** | `.lnk` | Parsed directly from the Shell Link binary format (no COM, no shell execution). Checks LinkInfo local/network targets, environment-variable targets (e.g. `%windir%\system32\...`), relative paths, and flags corrupt `.lnk` files. |
| **Reference** | `.url`, `.website` | Local `URL=file:///...` targets and local `IconFile=` paths. Web URLs (`http`, `https`, `mailto`, …) are never contacted and never flagged. |
| **Reference** | `.library-ms` | Explicit local `locationPath` / `file://` locations. Virtual `knownfolder:{GUID}` entries are ignored. |
| **Symlink** | any symlink | Destination existence checked by following the link itself. Valid links are not traversed during the scan. |
| **Junction** | any directory junction | Same as symlinks; hidden quirks such as `\\?\Global\C:\...` targets are handled. Valid junctions are not traversed. |

### Home-page rules (all three ON by default, every launch)

Under **LOOK IN** there are three chips in the **ALSO IGNORE** row:

- **Ignore cross-drive** — skip a missing target whenever the shortcut/link lives on one drive and its target is on another drive (both `D:` → `C:` and `C:` → `D:`). A shortcut on `D:` pointing into a not-yet-installed app on `C:` is treated as "not installed yet", not an orphan. Corrupt shortcuts and same-drive missing targets are still flagged.
- **Ignore shortcut mirror saved state** — skip `D:\GoogleDrive\Clementine-Dev\@ Programs Shortcuts Mirror (Saved State)` completely (it is not even traversed) and ignore findings whose target lies inside it.
- **Ignore internal Windows links** — skip `C:\ProgramData\Microsoft\Windows\Containers` and `C:\Windows\WinSxS` completely (neither folder is traversed) and ignore findings whose target lies inside them. This removes noisy, Windows-internal shortcuts such as the 22 WinSxS orphans seen in v1.1.0.

Changing a chip applies to the next scan; the status bar tells you when to rescan. **Nothing is persisted** — relaunching starts with all three ON.

### Intentionally left unchecked

- **Web URLs** and internet availability (zero network calls).
- **UNC/network targets** (`\\server\share\...`) and mapped network drives, so dead shares can never stall a scan.
- **Shell-only / IDList-only shortcuts** with no filesystem path — reported as "unchecked", not orphans.
- **Embedded references** inside regular documents, archives, configs or the registry.
- Paths the process cannot read: counted as **skipped**, never flagged. Run elevated for fewer skipped folders.

`.lnk` parsing was validated against Windows' own `WScript.Shell` on **94/94** real shortcuts from Start Menus, desktops, pinned folders and the repository.

---

## Using the portable exe

Double-click **`Orphans66.exe`** anywhere — USB stick, Desktop, a scratch folder. It needs no companion files.

- **Titlebar:** shows the app version — `Orphans66 v1.1.3 — a state-run orphanage for broken shortcuts`.
- **LOOK IN:** check/uncheck detected fixed drives, or **+ Add folder…**. Nested/duplicate roots collapse automatically.
- **ALSO IGNORE:** `Ignore cross-drive`, `Ignore shortcut mirror saved state`, `Ignore internal Windows links` (all ON each launch).
- **Scan for orphans** (**F5**): live results stream in; **Stop scanning** (**Esc** / **F5**) keeps partial results. **Ctrl+F** focuses the filter.
- **Stats cards:** Orphans found · Files sniffed · Shortcuts sniffed · Unreadable skipped.
- **Default order:** **Location ▼ (Z → A)**, then name Z → A inside the same folder. Click headings to re-sort; click again to reverse. The active heading carries a solid 17×10 px triangle (▼ descending, ▲ ascending) right after its label.
- **Rows:** compact 9 pt text, 28 px row height.
- **Details strip:** select a row for path, target and reason. **Open folder** (also double-click / right-click), **Copy path**, **Copy target**.
  - *Open folder* uses the Windows shell (`SHOpenFolderAndSelectItems`), so Explorer selects the file and scrolls it into view with focus. If the shell API refuses (e.g. an unusual elevation setup), it falls back to `C:\Windows\explorer.exe /select,"<full path>"` — only the path is quoted, so paths with spaces, `@` or parentheses stay in their real folder instead of falling back to Documents.
- **Export CSV:** explicit user action; saves Kind, Name, Folder, Target, Reason, Path. Nothing is exported automatically.
- The status bar reports orphans, files, skipped, unchecked, and ignored counts.

### Command line (optional)

```powershell
Orphans66.exe --scan "D:\+ Repository" --json out.json --csv out.csv
Orphans66.exe --scan C:/ --scan D:/ --json full.json --csv full.csv
```

- `--scan PATH` can be repeated.
- `--json FILE` / `--csv FILE` are written only when you pass them.
- Headless scans use the same defaults: all three ignore rules ON.
- Use forward slashes for drive roots (`C:/`) or omit the trailing backslash; Windows' command-line quoting dislikes `"C:\"`.
- `--version` prints the version; with no `--scan`, the GUI opens.

---

## Verified (v1.1.3, 2026-12-31)

- **Tests:** `36/36` pass — 29 core tests + 7 withdrawn-window UI flow tests.
- **Sort arrow:** headings use pixel-sized triangle images (`assets/arrow-up.png`, `assets/arrow-down.png`, 17×10 px including the 4 px gap) placed right after the 8 pt heading text via a custom Treeview heading layout. UI tests assert the image swaps with sort direction and clears from inactive columns; hidden-desktop captures of the source app and the packaged exe confirm the bundled arrows render.
- **Open folder:** `reveal_in_explorer()` calls `SHOpenFolderAndSelectItems` (COM init/uninit, UTF-16 PIDL, `ILFree`) so Explorer selects, focuses and scrolls the file into view; on failure it falls back to the quoted `explorer.exe /select,"<path>"` command. UI tests cover the shell call sequence, COM balancing (S_OK / S_FALSE / RPC_E_CHANGED_MODE), PIDL cleanup on failure, and fallback quoting. The visible Explorer window itself was not clicked during automated verification, to keep the desktop untouched.
- **Titlebar:** `Orphans66 v1.1.3 — a state-run orphanage for broken shortcuts`, verified in the UI test and in the packaged exe window on a hidden desktop.
- **Packaged exe (PyInstaller 6.22.3):** 12,977,172 bytes (SHA-256 above), copied alone to an isolated Temp folder:
  - GUI launched on a hidden desktop with title `v1.1.3`, PrintWindow capture succeeded, exited 0 after `WM_CLOSE`; no `_MEI*` leftovers in its temp dir and no files beside the exe.
  - CLI `--scan "<tests dir>" --json ... --csv ...` returned 0; JSON reported `"version": "1.1.3"` and CSV was written.
- **Preview:** `docs/preview.png` regenerated from a hidden-desktop capture of the real app (sample findings, v1.1.3 titlebar, larger arrow).
- **Live fixture:** the attached `wushowhide hide windows update.diagcab.lnk` was re-pointed externally to `D:\GoogleDrive\Clementine-Dev\...` (its target exists now); its test accepts both states — flagged when missing, ignored when present.
- **Unchanged scanner/core checks from v1.1.2:** 94/94 `.lnk` parser agreement vs `WScript.Shell`; full `C:\` + `D:\` scan 11 orphans / 241,468 files / 3.66 s; zero findings inside or targeting the mirror/WinSxS/Containers; zero cross-drive findings.
- **Temp hygiene:** all temporary scripts/test fixtures created during development were removed; source tree has no `__pycache__` / `.pyc`.

---

## Privacy & debloat

- **100% local:** no telemetry, analytics, ads, popups, auto-update, news feeds or network requests.
- **No stored settings, logs, caches or registry keys.** Rule toggles are in-memory only and reset to ON each launch.
- **Read-only scanner:** opens files for reading, follows symlinks/junctions only to test their own target with `os.stat`, never modifies/deletes anything on disk.
- The only persistent artifact of running it is the exe itself (plus CSV/JSON files you explicitly export). PyInstaller's transient `_MEI*` extraction under `%TEMP%` is deleted on normal exit.

---

## Repository layout

```text
Orphans66/
├─ Orphans66.pyw              # app entry point
├─ README.md
├─ .gitignore                 # excludes build/, release/, dist/, caches
├─ assets/                    # logo, icon, empty-state illustration, sort arrows
├─ docs/preview.png           # UI preview used above
├─ orphans66/
│  ├─ __init__.py             # name, tagline, version 1.1.3
│  ├─ __main__.py             # python -m orphans66
│  ├─ app.py                  # GUI/CLI entry routing
│  ├─ config.py               # in-memory default rules only (no disk I/O)
│  ├─ core.py                 # scanner + pure-Python .lnk parser + rule filters
│  └─ ui.py                   # Tkinter GUI
├─ tests/
│  ├─ test_core.py            # 29 core tests
│  └─ test_ui.py              # 7 withdrawn-window flow tests
└─ tools/
   ├─ make_assets.py          # regenerates assets/* (needs Pillow)
   └─ build_dist.ps1          # builds release/Orphans66.exe with PyInstaller
```

`release/Orphans66.exe` and `build/` are local build outputs and are not committed.

---

## Building from source

```powershell
# Build dependency (already installed in the user Python for this release)
& "C:\Users\Clementine\AppData\Local\Programs\Python\Python314\python.exe" -m pip install --user pyinstaller

# Run all tests (no visible windows; fixtures live under Persona\Temp)
cd "D:\+ Repository\Orphans66"
$env:PYTHONDONTWRITEBYTECODE = '1'
& "C:\Users\Clementine\AppData\Local\Programs\Python\Python314\python.exe" -B -m unittest discover -s tests -v

# Regenerate illustrations + icon (optional; needs Pillow)
& "C:\Users\Clementine\AppData\Local\Programs\Python\Python314\python.exe" -B tools\make_assets.py

# Build single-file portable exe -> release\Orphans66.exe
powershell.exe -NoProfile -ExecutionPolicy Bypass -File tools\build_dist.ps1
```

The build script prints the final size and SHA-256. PyInstaller `6.22.3` built the v1.1.3 exe above.

### Notes / limits

- Single-file exe is built with `--onefile --windowed`; it unpacks a transient `_MEI*` runtime under `%TEMP%` and removes it on normal exit. It does not install anything, write registry keys, or create settings/logs.
- Unsigned exe: SmartScreen may ask for confirmation on other machines.
- The scanner is single-threaded per scan (run in a background thread so the GUI stays responsive). Symlink/junction directories are never descended into, preventing loops and accidental network walks.
- Cross-drive is symmetric (`D:` ↔ `C:`); turn the chip off to flag cross-drive missing targets again.
- Internal-Windows rule covers exactly `C:\ProgramData\Microsoft\Windows\Containers` and `C:\Windows\WinSxS`.
- Non-elevated scans skip protected locations (113 in the verified run); run as administrator to include them.
- Whole-drive scan reads only directory metadata and the handful of shortcut/reference files it inspects; no file bodies are scanned.
