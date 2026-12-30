"""Entry logic for Orphans66: GUI by default, optional headless --scan mode."""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import json
import os
import sys

from . import APP_NAME, APP_TAGLINE, __version__, config, core


def _ensure_std_handles() -> None:
    """Windowed (no-console) builds have None stdout/stderr; give argparse a sink."""

    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def run_cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog=APP_NAME, description=APP_TAGLINE)
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument("--scan", action="append", metavar="PATH",
                        help="scan a drive or folder without opening the GUI (repeatable)")
    parser.add_argument("--csv", dest="csv_path", metavar="FILE",
                        help="write findings to a CSV file")
    parser.add_argument("--json", dest="json_path", metavar="FILE",
                        help="write findings and scan stats to a JSON file")
    args = parser.parse_args(argv)
    if not args.scan:
        parser.print_help()
        return 2

    settings = dict(config.DEFAULT_SETTINGS)
    options = core.ScanOptions(
        ignore_cross_drive=bool(settings["ignore_cross_drive"]),
        ignore_mirror=bool(settings["ignore_mirror"]),
        ignore_internal_windows=bool(settings["ignore_internal_windows"]),
    )
    result = core.scan_roots(args.scan, options=options)
    findings = [
        {
            "kind": f.kind,
            "name": f.name,
            "folder": f.folder,
            "target": f.target,
            "reason": f.reason,
            "path": f.path,
        }
        for f in result.findings
    ]
    payload = {
        "app": APP_NAME,
        "version": __version__,
        "roots": result.roots,
        "seconds": result.seconds,
        "cancelled": result.cancelled,
        "rules": {
            "ignore_cross_drive": options.ignore_cross_drive,
            "ignore_mirror": options.ignore_mirror,
            "mirror_path": options.mirror_path if options.ignore_mirror else None,
            "ignore_internal_windows": options.ignore_internal_windows,
            "internal_windows_paths": list(options.internal_windows_paths) if options.ignore_internal_windows else [],
        },
        "stats": dataclasses.asdict(result.stats),
        "findings": findings,
    }
    if args.csv_path:
        core.write_csv(result.findings, args.csv_path)
    if args.json_path:
        with open(args.json_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)

    if sys.stdout is not None:
        with contextlib.suppress(Exception):
            if not args.csv_path and not args.json_path:
                print(json.dumps(payload, ensure_ascii=False, indent=2))
            else:
                count = len(findings)
                print(f"{APP_NAME}: {count} orphan{'s' if count != 1 else ''} found "
                      f"in {result.stats.files_checked:,} files ({result.seconds:.2f} s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] in ("--scan", "--csv", "--json", "--version", "-h", "--help"):
        _ensure_std_handles()
        try:
            return run_cli(args)
        except SystemExit as exc:
            return int(exc.code or 0)
    from .ui import run_app

    return run_app()


if __name__ == "__main__":
    raise SystemExit(main())
