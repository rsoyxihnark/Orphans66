"""Default in-memory rules for Orphans66.

No settings are read from or written to disk, the registry, or logs.
The app always starts with these defaults; toggles live only for the session.
"""

from __future__ import annotations

DEFAULT_MIRROR_PATH = r"D:\GoogleDrive\Clementine-Dev\@ Programs Shortcuts Mirror (Saved State)"

DEFAULT_SETTINGS = {
    "ignore_cross_drive": True,
    "ignore_mirror": True,
}
