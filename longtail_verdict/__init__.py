"""Read-only research agent for brand-new Solana pools."""

from __future__ import annotations

import sys
from pathlib import Path

__version__ = "0.1.0"

_vendor = Path(__file__).resolve().parent.parent / "vendor"
if _vendor.is_dir():
    vendor_path = str(_vendor)
    if vendor_path not in sys.path:
        sys.path.insert(0, vendor_path)
