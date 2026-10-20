import asyncio
import shutil
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from core.lib.hooks.lifespan import channel
from core.lib.register.plugin_loader import load_lifespan_modules


class TestLifespanLoader:
    def test_recursive_layout_without_init(self):
        base = Path("src") / "lifespan"
        sub = base / "tmploaderprobe"
        sub.mkdir(parents=True, exist_ok=True)
        target = sub / "hookreg.py"
        target.write_text("VALUE = 1\n", encoding="utf-8")
        mod_name = "src.lifespan.tmploaderprobe.hookreg"
        try:
            loaded = load_lifespan_modules()
            assert mod_name in loaded
            assert mod_name in sys.modules
        finally:
            shutil.rmtree(sub)
            sys.modules.pop(mod_name, None)
            sys.modules.pop("src.lifespan.tmploaderprobe", None)

    def test_skips_private_files(self):
        base = Path("src") / "lifespan"
        names = {f.name for f in base.rglob("*.py")}
        private = [n for n in names if n.startswith("_")]
        if not private:
            return
        loaded = load_lifespan_modules()
        for n in private:
            mod = ".".join((*base.parts, n[:-3]))
            assert mod not in loaded

