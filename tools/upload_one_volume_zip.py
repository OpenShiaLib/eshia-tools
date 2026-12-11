#!/usr/bin/env python3
"""Upload one book's volumes.zip with retries — used by retry_volume_uploads.sh."""
from __future__ import annotations

import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import build_volumes as V  # noqa: E402

name = sys.argv[1]
repo = pathlib.Path("/home/seyal/Eshia-books") / name
zips = sorted((repo / "release").glob(f"{name}-ar-volumes.zip"))
if not zips:
    print(f"  {name}: no zip on disk")
    raise SystemExit(0)
try:
    V.publish(repo, name, "ar", zips[-1])
except Exception as exc:                              # noqa: BLE001
    print(f"  {name}: failed ({str(exc)[:100]})")
    time.sleep(5)
