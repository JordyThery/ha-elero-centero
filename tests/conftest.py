"""Load the integration's pure modules (model, api) without Home Assistant installed."""

import sys
import types
from pathlib import Path

PKG_DIR = Path(__file__).resolve().parent.parent / "custom_components" / "elero_centero"
sys.path.insert(0, str(Path(__file__).resolve().parent))

if "elero_centero" not in sys.modules:
    pkg = types.ModuleType("elero_centero")
    pkg.__path__ = [str(PKG_DIR)]
    sys.modules["elero_centero"] = pkg
