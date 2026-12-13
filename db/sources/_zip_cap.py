"""Size limits for reading downloaded APK/XAPK archives.

An archive's directory declares each entry's uncompressed size, and zipfile
never returns more than that, so checking the declared size before reading
bounds the memory or disk a hostile archive can claim.

The largest real entry seen in raw/ on 2026-12-13 was a 145 MB inner APK; the
caps sit well above that.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

MAX_ENTRY_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024


def read_capped(z: zipfile.ZipFile, name: str) -> bytes:
    size = z.getinfo(name).file_size
    if size > MAX_ENTRY_BYTES:
        raise ValueError(f"zip entry {name} declares {size} bytes, over {MAX_ENTRY_BYTES}")
    return z.read(name)


def check_total(path: Path) -> None:
    """Refuse an archive whose entries add up to more than MAX_TOTAL_BYTES."""
    with zipfile.ZipFile(path) as z:
        total = sum(i.file_size for i in z.infolist())
    if total > MAX_TOTAL_BYTES:
        raise ValueError(f"{path.name} expands to {total} bytes, over {MAX_TOTAL_BYTES}")
