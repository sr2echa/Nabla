#!/usr/bin/env python3
"""Simulate expected SPRT length under H0 / midpoint / H1 (B2).

Draw rates swept in {5%, 8%, 12%} (measured self-play band). Uses the harness
normalized / logistic GSPRT LLR. Prints a table and optionally writes JSON.
"""

from __future__ import annotations

import argparse
import json
import math
import pathlib
import random
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools" / "benchmark"))

from harness.gsprt import GSPRT, GSPRTConfig, GSPRTDecision  # noqa: E402


def pair_from_score(s: float, draw_rate: float, rng: random.Random) -> tuple[float, float]:
    """Sample one colour-reversed pair with mean game-score ``s`` and draw rate."""
    # Crude but serviceable: each game independently W/D/L with P(D)=draw_rate
    # and P(W)=(1-d)*s_eff, P(L)=(1-d)*(1-s_eff) where s_eff accounts for draws.
    def one(p_win: float) -> float:
        u = rng.random()
        if u < draw_rate:
            return 0.5
        if u < draw_rate + (1.0 - draw_rate) * p_win:
            return 1.0
        return 0.0

    # Solve for p_win so E[score] = s given draw_rate: s = d*0.5 + (1-d)*p_win
    p_win = (s - 0.5 * draw_rate) / max(1e-9, (1.0 - draw_rate))
    p_win = min(max(p_win, 0.0), 1.0)
    return one(p_win), one(p_win)


def logistic_score(elo: float) -> float:
    return 1.0 / (1.0 + 10.0 ** (-elo / 400.0))


def run_sim(
    *,
    elo_model: str,
    elo0: float,
    elo1: float,
    alpha: float,
    beta: float,
    true_elo: float,
    draw_rate: float,
    n_trials: int,
    seed: int,
    hard_cap_pairs: int,
) -> dict:
    rng = random.Random(seed)
    # True score from elo model.
    if elo_model == "logistic":
        s = logistic_score(true_elo)
    else:
        # Approximate normalized Elo → score via logistic as a stand-in for the
        # latent mean; good enough for length planning.
        s = logistic_score(true_elo)

    lengths = []
    decisions = {"accept_h0": 0, "accept_h1": 0, "continue": 0}
    for t in range(n_trials):
        cfg = GSPRTConfig(
            elo0=elo0,
            elo1=elo1,
            alpha=alpha,
            beta=beta,
            elo_model=elo_model,
            max_games=hard_cap_pairs * 2,
        )
        g = GSPRT(config=cfg)
        for p in range(hard_cap_pairs):
            a, b = pair_from_score(s, draw_rate, rng)
            g.add_pair(a, b)
            if g.decision != GSPRTDecision.CONTINUE:
                break
        lengths.append(g.wins + g.losses + g.draws)
        decisions[g.decision.value] += 1
    lengths.sort()
    mean = sum(lengths) / len(lengths)
    return {
        "true_elo": true_elo,
        "draw_rate": draw_rate,
        "mean_games": round(mean, 1),
        "p50_games": lengths[len(lengths) // 2],
        "p90_games": lengths[int(0.9 * (len(lengths) - 1))],
        "decisions": decisions,
        "n_trials": n_trials,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--out", type=pathlib.Path, default=None)
    args = ap.parse_args()

    scenarios = [
        # A-vs-A / exploratory nElo [0,5]
        dict(name="normalized_0_5", elo_model="normalized", elo0=0.0, elo1=5.0, alpha=0.05, beta=0.05),
        # Protocol confirmatory logistic [0,10]
        dict(
            name="logistic_0_10",
            elo_model="logistic",
            elo0=0.0,
            elo1=10.0,
            alpha=0.00625,
            beta=0.05,
        ),
    ]
    rows = []
    for sc in scenarios:
        for dr in (0.05, 0.08, 0.12):
            for true_elo, tag in (
                (sc["elo0"], "H0"),
                ((sc["elo0"] + sc["elo1"]) / 2.0, "mid"),
                (sc["elo1"], "H1"),
            ):
                r = run_sim(
                    elo_model=sc["elo_model"],
                    elo0=sc["elo0"],
                    elo1=sc["elo1"],
                    alpha=sc["alpha"],
                    beta=sc["beta"],
                    true_elo=true_elo,
                    draw_rate=dr,
                    n_trials=args.trials,
                    seed=20261208 + int(dr * 1000) + int(true_elo * 10),
                    hard_cap_pairs=100_000,
                )
                r["scenario"] = sc["name"]
                r["hypothesis"] = tag
                rows.append(r)
                print(
                    f"{sc['name']:16} {tag:3} d={dr:.2f}  mean={r['mean_games']:8.0f}  "
                    f"p50={r['p50_games']:8}  p90={r['p90_games']:8}  {r['decisions']}"
                )

    # Summaries used in registration.
    def pick(scenario: str, hyp: str, dr: float) -> float:
        for r in rows:
            if r["scenario"] == scenario and r["hypothesis"] == hyp and abs(r["draw_rate"] - dr) < 1e-9:
                return r["mean_games"]
        return float("nan")

    summary = {
        "trials_per_cell": args.trials,
        "rows": rows,
        "registration_anchors": {
            "normalized_0_5": {
                "expected_games_h0_at_8pct": pick("normalized_0_5", "H0", 0.08),
                "expected_games_h1_at_8pct": pick("normalized_0_5", "H1", 0.08),
                "expected_games_mid_at_8pct": pick("normalized_0_5", "mid", 0.08),
                "band_5_12_h0": [pick("normalized_0_5", "H0", 0.05), pick("normalized_0_5", "H0", 0.12)],
                "band_5_12_mid": [pick("normalized_0_5", "mid", 0.05), pick("normalized_0_5", "mid", 0.12)],
            },
            "logistic_0_10": {
                "expected_games_h0_at_8pct": pick("logistic_0_10", "H0", 0.08),
                "expected_games_h1_at_8pct": pick("logistic_0_10", "H1", 0.08),
                "expected_games_mid_at_8pct": pick("logistic_0_10", "mid", 0.08),
            },
        },
    }
    out = args.out or (ROOT / "benchmarks" / "harness" / "sprt_length_simulation.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
