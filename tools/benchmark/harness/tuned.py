"""Load tuned Param_* overrides from a .uci script or params JSON.

Required for measure-sigma-pg and run-h5 (A1-rev1 / Evaluator S-1): no default,
no perturb-milli stand-in.
"""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any

_SETOPTION_RE = re.compile(
    r"(?i)^setoption\s+name\s+(\S+)\s+value\s+(.+?)\s*$"
)


def load_tuned_param_options(path: pathlib.Path) -> dict[str, Any]:
    """Return UCI option dict containing at least one ``Param_*`` override.

    Accepted forms:
    - ``tuned.uci`` lines: ``setoption name Param_chi value 350``
    - JSON object of ``Param_*`` → value
    - JSON ``{"params": {"Param_chi": 350, ...}}``
    """
    if path is None:
        raise RuntimeError("tuned params path is required (no default)")
    p = pathlib.Path(path)
    if not p.is_file():
        raise RuntimeError(f"tuned params file not found: {p}")

    raw = p.read_text(encoding="utf-8")
    opts: dict[str, Any] = {}
    if p.suffix.lower() == ".json":
        data = json.loads(raw)
        if isinstance(data, dict) and isinstance(data.get("params"), dict):
            data = data["params"]
        if not isinstance(data, dict):
            raise RuntimeError(f"tuned JSON must be an object: {p}")
        for k, v in data.items():
            name = k if str(k).startswith("Param_") else f"Param_{k}"
            opts[name] = v
    else:
        for line in raw.splitlines():
            s = line.strip()
            if not s or s.startswith("#") or s.startswith("//"):
                continue
            m = _SETOPTION_RE.match(s)
            if not m:
                continue
            opts[m.group(1)] = m.group(2).strip()

    param_opts = {k: v for k, v in opts.items() if str(k).startswith("Param_")}
    if not param_opts:
        raise RuntimeError(
            f"tuned file {p} has no Param_* options — refuse stand-in / empty tuned build"
        )
    return param_opts
