#!/usr/bin/env python3
"""Root-level runner for EG4 setup + SOC.

This wraps the package console entry so you can run it directly from
the repo without installing.
"""

import os
import sys

# Ensure `src` is importable
ROOT = os.path.abspath(os.path.dirname(__file__))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from eg4_inverter_api.cli import main


if __name__ == "__main__":
    main()

