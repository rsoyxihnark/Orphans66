"""Orphans66 launcher (double-click this or run Orphans66.exe)."""

import os
import sys

sys.dont_write_bytecode = True

_HERE = os.path.dirname(os.path.abspath(__file__))
if not getattr(sys, "frozen", False) and _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from orphans66.app import main

if __name__ == "__main__":
    raise SystemExit(main())
