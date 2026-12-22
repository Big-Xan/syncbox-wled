"""Load the HA-free modules without executing the integration's __init__ (which needs HA)."""
import importlib.util, sys, types
from pathlib import Path

PKG = "syncbox_wled"
SRC = Path(__file__).parent.parent / "custom_components" / PKG
if PKG not in sys.modules:
    pkg = types.ModuleType(PKG); pkg.__path__ = [str(SRC)]; sys.modules[PKG] = pkg
    for name in ("protocol", "layout", "regions", "roommap", "sources"):
        spec = importlib.util.spec_from_file_location(f"{PKG}.{name}", SRC / f"{name}.py")
        mod = importlib.util.module_from_spec(spec); sys.modules[spec.name] = mod; spec.loader.exec_module(mod)
