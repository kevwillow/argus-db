"""Shared setup for the atheris fuzz targets in this directory.

The targets import argus_gui and argus_cli from the repository root. Under
ClusterFuzzLite, build.sh passes that root to pyinstaller with --paths; run by
hand, this puts it on sys.path.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Any output that contains this tag let raw input through without escaping.
MARK = "<b id=fz>"
