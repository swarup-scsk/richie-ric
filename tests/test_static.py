"""Catch undefined names (like a missing import) before they reach the app."""
import glob
import os

import pytest

pyflakes = pytest.importorskip("pyflakes.api")


def test_no_undefined_names():
    from pyflakes.reporter import Reporter
    import io
    out = io.StringIO()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for path in glob.glob(os.path.join(root, "*.py")):
        pyflakes.checkPath(path, Reporter(out, out))
    bad = [ln for ln in out.getvalue().splitlines() if "undefined name" in ln]
    assert not bad, "\n".join(bad)
