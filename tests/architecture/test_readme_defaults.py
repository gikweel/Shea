"""The README's `build_runtime` flag table must match the real signature.

The table once said `allow_unsafe_execution` defaulted to `True` (the code
said `False`, and a later README paragraph said `False` too). For security
flags a wrong default in the docs is a wrong promise, so drift fails here.
(That flag has since been removed from `build_runtime` entirely.)
"""

from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

from shea.bootstrap import build_runtime

README = Path(__file__).resolve().parents[2] / "README.md"
ROW = re.compile(r"^\| `(\w+)` \| (.+?) \| .+ \|$")


def _documented_flags() -> dict[str, str]:
    lines = README.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| Flag | Default |"))
    rows: dict[str, str] = {}
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        match = ROW.match(line)
        if match:
            rows[match.group(1)] = match.group(2).strip()
    return rows


def _literal(cell: str) -> object:
    assert cell.startswith("`") and cell.endswith("`"), f"default {cell!r} must be a `literal`"
    return ast.literal_eval(cell.strip("`"))


def test_every_documented_flag_is_a_real_parameter_with_the_documented_default() -> None:
    params = inspect.signature(build_runtime).parameters
    for name, cell in _documented_flags().items():
        assert name in params, f"README documents `{name}`, which build_runtime does not accept"
        assert _literal(cell) == params[name].default, (
            f"README says `{name}` defaults to {cell}, code says {params[name].default!r}"
        )


def test_every_boolean_flag_is_documented() -> None:
    documented = set(_documented_flags())
    undocumented = [
        name
        for name, p in inspect.signature(build_runtime).parameters.items()
        if isinstance(p.default, bool) and name not in documented
    ]
    assert undocumented == [], f"boolean flags missing from the README table: {undocumented}"


def test_the_security_sensitive_defaults_are_the_safe_ones() -> None:
    flags = {n: _literal(c) for n, c in _documented_flags().items()}
    assert "allow_unsafe_execution" not in flags  # removed: there is no unsafe mode
    assert flags["filesystem_roots"] is None  # None -> workspace only, never "everything"
