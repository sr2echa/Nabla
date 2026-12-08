"""Load and validate tuned Param_* overrides (Evaluator S-1b).

Catalog of legal ``Param_*`` names/min/max is derived from Nabla's ``uci``
option output (preferred) or, if the binary is unavailable, from
``crates/nabla-core/src/params.rs``. Values are integer milli-units only.
Unknown keys are never silently dropped or auto-prefixed.
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[3]
DEFAULT_NABLA = ROOT / "target" / "release" / "nabla"
PARAMS_RS = ROOT / "crates" / "nabla-core" / "src" / "params.rs"

# Exact UCI option line Nabla emits (case-exact Param_* name).
_UCI_PARAM_RE = re.compile(
    r"^option name (Param_[A-Za-z0-9_]+) type spin default (-?\d+) min (-?\d+) max (-?\d+)\s*$"
)
# Only exact setoption lines are accepted in .uci files (not "option name …").
_SETOPTION_RE = re.compile(r"^setoption name (Param_[A-Za-z0-9_]+) value (.+)\s*$")
_PARAMS_RS_RE = re.compile(
    r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([0-9.]+)\s*,\s*\[([0-9.]+)\s*,\s*([0-9.]+)\]"
)
_INT_RE = re.compile(r"^-?\d+$")


def _milli_round(x: float) -> int:
    return int(round(x * 1000.0))


def discover_param_catalog(
    *,
    nabla_bin: pathlib.Path | None = None,
    params_rs: pathlib.Path | None = None,
) -> dict[str, dict[str, int]]:
    """Return ``{Param_name: {default, min, max}}`` in milli-units.

    Prefers live ``uci`` output from the engine binary so the list cannot drift
    from what fastchess will actually set (case-sensitive option names).
    """
    catalog: dict[str, dict[str, int]] = {}
    binary = pathlib.Path(nabla_bin) if nabla_bin else DEFAULT_NABLA
    if binary.is_file():
        proc = subprocess.run(
            [str(binary)],
            input="uci\nquit\n",
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        for line in (proc.stdout or "").splitlines():
            m = _UCI_PARAM_RE.match(line.strip())
            if not m:
                continue
            catalog[m.group(1)] = {
                "default": int(m.group(2)),
                "min": int(m.group(3)),
                "max": int(m.group(4)),
            }
    if catalog:
        return catalog

    rs = pathlib.Path(params_rs) if params_rs else PARAMS_RS
    if rs.is_file():
        for line in rs.read_text(encoding="utf-8").splitlines():
            m = _PARAMS_RS_RE.match(line)
            if not m:
                continue
            name, default_s, min_s, max_s = m.groups()
            key = f"Param_{name}"
            catalog[key] = {
                "default": _milli_round(float(default_s)),
                "min": _milli_round(float(min_s)),
                "max": _milli_round(float(max_s)),
            }
    if not catalog:
        raise RuntimeError(
            "could not discover Param_* catalog from nabla uci output or params.rs"
        )
    return catalog


def parse_milli_int(value: Any, *, label: str) -> int:
    """Refuse floats / non-integers (pawn-unit 0.35 must not become 0)."""
    if isinstance(value, bool):
        raise RuntimeError(f"{label}: boolean is not a milli-integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        raise RuntimeError(
            f"{label}: non-integer value {value!r} refused "
            "(milli-units must be integers; pawn-unit floats are invalid)"
        )
    s = str(value).strip()
    if not _INT_RE.fullmatch(s):
        raise RuntimeError(
            f"{label}: value {value!r} is not an integer milli-unit "
            "(no floats, no suffixes)"
        )
    return int(s)


def validate_param_key(name: str, catalog: dict[str, dict[str, int]]) -> str:
    """Require case-exact ``Param_*`` present in the engine catalog."""
    if name not in catalog:
        hint = ""
        if name.startswith("param_"):
            hint = " (Param_* names are case-exact; lowercase param_* is invalid)"
        elif not name.startswith("Param_"):
            hint = " (keys must be exact Param_* names; no auto-prefixing)"
        raise RuntimeError(f"unknown or invalid param key {name!r}{hint}")
    return name


def validate_param_milli(
    name: str,
    milli: Any,
    catalog: dict[str, dict[str, int]] | None = None,
) -> tuple[str, int]:
    cat = catalog or discover_param_catalog()
    key = name if name.startswith("Param_") else f"Param_{name}"
    # Accept bare symbol only when calling with symbol form; still require catalog hit.
    if key not in cat and name in cat:
        key = name
    validate_param_key(key, cat)
    v = parse_milli_int(milli, label=key)
    lo, hi = cat[key]["min"], cat[key]["max"]
    if not (lo <= v <= hi):
        raise RuntimeError(f"{key}={v} outside engine range [{lo}, {hi}]")
    return key, v


def load_tuned_param_options(
    path: pathlib.Path,
    *,
    catalog: dict[str, dict[str, int]] | None = None,
    nabla_bin: pathlib.Path | None = None,
) -> dict[str, int]:
    """Return validated ``{Param_*: milli_int}`` or raise RuntimeError.

    Refuses: ``option name …`` declaration lines, wrong-case keys, non-Param
    keys, non-integer / float values, out-of-range milli, empty tuned sets.
    """
    if path is None:
        raise RuntimeError("tuned params path is required (no default)")
    p = pathlib.Path(path)
    if not p.is_file():
        raise RuntimeError(f"tuned params file not found: {p}")

    cat = catalog or discover_param_catalog(nabla_bin=nabla_bin)
    raw = p.read_text(encoding="utf-8")
    opts: dict[str, int] = {}

    if p.suffix.lower() == ".json":
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("params"), dict):
            # Wrapper only; keys inside still must be exact Param_*.
            data = data["params"]
        if not isinstance(data, dict):
            raise RuntimeError(f"tuned JSON must be an object: {p}")
        for k, v in data.items():
            key = str(k)
            validate_param_key(key, cat)
            _, milli = validate_param_milli(key, v, cat)
            opts[key] = milli
    else:
        for lineno, line in enumerate(raw.splitlines(), start=1):
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("//"):
                continue
            if s.startswith("option name"):
                raise RuntimeError(
                    f"{p}:{lineno}: refused UCI declaration line {s!r} — "
                    "use 'setoption name Param_* value <milli>'"
                )
            m = _SETOPTION_RE.match(s)
            if not m:
                raise RuntimeError(
                    f"{p}:{lineno}: unparseable tuned line {s!r} "
                    "(expected exact: setoption name Param_<sym> value <int>)"
                )
            key, val_s = m.group(1), m.group(2).strip()
            validate_param_key(key, cat)
            _, milli = validate_param_milli(key, val_s, cat)
            opts[key] = milli

    if not opts:
        raise RuntimeError(
            f"tuned file {p} has no Param_* options — refuse empty / stand-in tuned build"
        )
    return opts
