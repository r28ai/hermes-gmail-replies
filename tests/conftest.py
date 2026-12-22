"""Loads the plugin the way Hermes does, as a package made of this directory."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent

spec = importlib.util.spec_from_file_location(
    "gmail_replies", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
)
module = importlib.util.module_from_spec(spec)
sys.modules["gmail_replies"] = module
spec.loader.exec_module(module)
