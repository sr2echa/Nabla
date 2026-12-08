"""Load and validate tuned Param_* overrides (Evaluator S-1b / hardening).

Catalog of legal ``Param_*`` names/min/max is derived from Nabla's live ``uci``
option output. The ``params.rs`` fallback is for tooling only and is forbidden
for σ / H5 / exploratory / A′. Values are integer milli-units only.
"""

from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import warnings
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[3]
DEFAULT_NABLA = ROOT / "target" / "release" / "nabla"
PARAMS_RS = ROOT / "crates" / "nabla-core" / "src" / "params.rs"

_UCI_PARAM_RE = re.compile(
    r"^option name (Param_[A-Za-z0-9_]+) type spin default (-?\d+) min (-?\d+) max (-?\d+)\s*$"
)
_SETOPTION_RE = re.compile(r"^setoption name (Param_[A-Za-z0-9_]+) value (.+)\s*$")
# Find every ``name = def, [min, max]`` occurrence on a source line (multi-param lines).
_PARAMS_RS_FINDALL_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([0-9.]+)\s*,\s*\[([0-9.]+)\s*,\s*([0-9.]+)\]"
)
_INT_RE = re.compile(r"^-?\d+$")


def _milli_round(x: float) -> int:
    return int(round(x * 1000.0))


def discover_param_catalog_from_uci(
    nabla_bin: pathlib.Path | None = None,
) -> dict[str, dict[str, int]]:
    """Parse live ``uci`` output. Empty dict if binary missing / no Param lines."""
    catalog: dict[str, dict[str, int]] = {}
    binary = pathlib.Path(nabla_bin) if nabla_bin else DEFAULT_NABLA
    if not binary.is_file():
        return catalog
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
    return catalog


def discover_param_catalog_from_params_rs(
    params_rs: pathlib.Path | None = None,
) -> dict[str, dict[str, int]]:
    """Fallback parser: every ``name = def, [min, max]`` on each line."""
    catalog: dict[str, dict[str, int]] = {}
    rs = pathlib.Path(params_rs) if params_rs else PARAMS_RS
    if not rs.is_file():
        return catalog
    for line in rs.read_text(encoding="utf-8").splitlines():
        for name, default_s, min_s, max_s in _PARAMS_RS_FINDALL_RE.findall(line):
            key = f"Param_{name}"
            catalog[key] = {
                "default": _milli_round(float(default_s)),
                "min": _milli_round(float(min_s)),
                "max": _milli_round(float(max_s)),
            }
    return catalog


def discover_param_catalog(
    *,
    nabla_bin: pathlib.Path | None = None,
    params_rs: pathlib.Path | None = None,
    require_live_uci: bool = False,
) -> dict[str, dict[str, int]]:
    """Return ``{Param_name: {default, min, max}}`` in milli-units.

    σ / H5 / exploratory / A′ must pass ``require_live_uci=True``.
    """
    catalog = discover_param_catalog_from_uci(nabla_bin)
    if catalog:
        return catalog
    if require_live_uci:
        raise RuntimeError(
            "live Nabla `uci` Param_* catalog required for σ/H5/exploratory/A′ "
            f"(binary missing or emitted no Param_ options: {nabla_bin or DEFAULT_NABLA})"
        )
    catalog = discover_param_catalog_from_params_rs(params_rs)
    if catalog:
        msg = (
            "WARNING: Param_* catalog fell back to params.rs parse "
            f"({len(catalog)} entries) — not valid for σ/H5/exploratory/A′"
        )
        print(msg, file=sys.stderr)
        warnings.warn(msg, stacklevel=2)
        return catalog
    raise RuntimeError(
        "could not discover Param_* catalog from nabla uci output or params.rs"
    )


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
    require_live_uci: bool = False,
) -> dict[str, int]:
    """Return validated ``{Param_*: milli_int}`` or raise RuntimeError.

    Refuses duplicate keys (JSON and line formats), UCI declaration lines,
    wrong-case keys, non-Param keys, non-integer / float values, OOR milli.
    """
    if path is None:
        raise RuntimeError("tuned params path is required (no default)")
    p = pathlib.Path(path)
    if not p.is_file():
        raise RuntimeError(f"tuned params file not found: {p}")

    cat = catalog or discover_param_catalog(
        nabla_bin=nabla_bin, require_live_uci=require_live_uci
    )
    raw = p.read_text(encoding="utf-8")
    opts: dict[str, int] = {}

    def _set(key: str, milli: int, *, where: str) -> None:
        if key in opts:
            raise RuntimeError(f"duplicate Param_* key {key!r} in {where}")
        opts[key] = milli

    if p.suffix.lower() == ".json":
        def _no_dup_object(pairs: list[tuple[Any, Any]]) -> dict[str, Any]:
            out: dict[str, Any] = {}
            for k, v in pairs:
                ks = str(k)
                if ks in out:
                    raise RuntimeError(f"duplicate JSON key {ks!r} in {p}")
                out[ks] = v
            return out

        data = json.loads(raw, object_pairs_hook=_no_dup_object)
        if not isinstance(data, dict):
            raise RuntimeError(f"tuned JSON must be an object: {p}")
        if isinstance(data.get("params"), dict):
            # Strict: when a "params" wrapper is present, refuse every other
            # top-level key (Param_* and non-Param metadata such as "note").
            extras = [str(k) for k in data if str(k) != "params"]
            if extras:
                raise RuntimeError(
                    f"{p}: refuse top-level keys {extras} alongside "
                    '"params" wrapper — only "params" is allowed at top level'
                )
            data = data["params"]
            if not isinstance(data, dict):
                raise RuntimeError(f'{p}: "params" must be an object')
        for k, v in data.items():
            key = str(k)
            validate_param_key(key, cat)
            _, milli = validate_param_milli(key, v, cat)
            _set(key, milli, where=str(p))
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
            _set(key, milli, where=f"{p}:{lineno}")

    if not opts:
        raise RuntimeError(
            f"tuned file {p} has no Param_* options — refuse empty / stand-in tuned build"
        )
    return opts


def param_hash_for_options(
    options: dict[str, Any],
    *,
    nabla_bin: pathlib.Path | None = None,
) -> str:
    """Compute Nabla parameter hash after applying Param_* milli overrides."""
    binary = pathlib.Path(nabla_bin) if nabla_bin else DEFAULT_NABLA
    cmds = ["uci"]
    for k, v in options.items():
        if str(k).startswith("Param_"):
            cmds.append(f"setoption name {k} value {v}")
    cmds += ["isready", "bench 0", "quit"]
    proc = subprocess.run(
        [str(binary)],
        input="\n".join(cmds) + "\n",
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    for line in (proc.stdout or "").splitlines():
        if line.startswith("Parameter hash"):
            return line.split(":")[-1].strip()
    raise RuntimeError(
        f"could not read Parameter hash after applying {options!r} "
        f"(stdout tail: {(proc.stdout or '')[-400:]})"
    )
