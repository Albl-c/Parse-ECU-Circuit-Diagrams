"""Make backend/ and core/ importable when pytest is run from wiring_extract/."""
import sys
from pathlib import Path

_PKG_ROOT = Path(__file__).resolve().parents[1]   # wiring_extract/
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))
