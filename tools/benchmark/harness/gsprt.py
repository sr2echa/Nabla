"""Fishtest-style normalized / pentanomial GSPRT.

Faithful port of the algorithms in
https://github.com/official-stockfish/fishtest (server/fishtest/stats/LLRcalc.py
and the SPRT bounds used by update_SPRT). Defaults match the user request:
elo0=0, elo1=5, alpha=beta=0.05, normalized Elo on pentanomial game pairs.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Sequence

import scipy.optimize

# 800 / ln(10) — fishtest constant relating normalized Elo to a t-value.
NELO_DIVIDED_BY_NT = 800.0 / math.log(10.0)


class GSPRTDecision(str, Enum):
    CONTINUE = "continue"
    ACCEPT_H0 = "accept_h0"
    ACCEPT_H1 = "accept_h1"


@dataclass(frozen=True)
class GSPRTConfig:
    elo0: float = 0.0
    elo1: float = 5.0
    alpha: float = 0.05
    beta: float = 0.05
    elo_model: str = "normalized"  # "normalized" | "logistic"
    max_games: int = 4000  # hard cap (games, not pairs)

    @property
    def lower_bound(self) -> float:
        return math.log(self.beta / (1.0 - self.alpha))

    @property
    def upper_bound(self) -> float:
        return math.log((1.0 - self.beta) / self.alpha)


@dataclass
class GSPRT:
    config: GSPRTConfig = field(default_factory=GSPRTConfig)
    ptnml: list[int] = field(default_factory=lambda: [0, 0, 0, 0, 0])
    wins: int = 0
    losses: int = 0
    draws: int = 0
    llr: float = 0.0
    decision: GSPRTDecision = GSPRTDecision.CONTINUE

    def add_pair(self, score_a: float, score_b: float) -> GSPRTDecision:
        """Record one colour-reversed game pair.

        Each game scores 1 / 0.5 / 0 for win / draw / loss from the candidate's
        point of view. The pair score in {0, 0.25, 0.5, 0.75, 1} maps to the
        pentanomial bins LL, LD, DD/WL, WD, WW.
        """
        if score_a not in (0.0, 0.5, 1.0) or score_b not in (0.0, 0.5, 1.0):
            raise ValueError(f"invalid game scores: {score_a}, {score_b}")
        for s in (score_a, score_b):
            if s == 1.0:
                self.wins += 1
            elif s == 0.0:
                self.losses += 1
            else:
                self.draws += 1
        pair = score_a + score_b
        # bins: 0, 0.25, 0.5, 0.75, 1.0
        idx = int(round(pair * 2))  # 0,1,2,3,4 for pair in {0,0.5,1,1.5,2}
        self.ptnml[idx] += 1
        return self.recompute()

    def add_pentanomial(self, counts: Sequence[int]) -> GSPRTDecision:
        if len(counts) != 5:
            raise ValueError("pentanomial needs 5 bins")
        self.ptnml = [int(c) for c in counts]
        # Reconstruct W/L/D from pairs only approximately via pair scores;
        # callers that care about W/L/D should set them explicitly.
        return self.recompute()

    def recompute(self) -> GSPRTDecision:
        pairs = sum(self.ptnml)
        games = self.wins + self.losses + self.draws
        if pairs == 0:
            self.llr = 0.0
            self.decision = GSPRTDecision.CONTINUE
            return self.decision

        try:
            if self.config.elo_model == "normalized":
                self.llr = llr_normalized(self.config.elo0, self.config.elo1, self.ptnml)
            elif self.config.elo_model == "logistic":
                self.llr = llr_logistic(self.config.elo0, self.config.elo1, self.ptnml)
            else:
                raise ValueError(f"unknown elo_model: {self.config.elo_model}")
        except (ValueError, ZeroDivisionError) as exc:
            # Identical engines at τ=0 → only 0.5-point pairs; σ_pg=0 and the
            # normalized/logistic LLR is undefined (N-E). Surface as NaN.
            self.llr = float("nan")
            self.decision = GSPRTDecision.CONTINUE
            self._llr_error = str(exc)
            return self.decision
        self._llr_error = None

        if games >= self.config.max_games:
            # Cap: decide by which bound is closer if still continuing.
            if self.llr >= self.config.upper_bound:
                self.decision = GSPRTDecision.ACCEPT_H1
            elif self.llr <= self.config.lower_bound:
                self.decision = GSPRTDecision.ACCEPT_H0
            else:
                # Soft stop at cap: pick H0 if LLR <= 0 else continue-as-inconclusive
                # reported as accept_h0 only when LLR clearly favors H0; else H1 only
                # above upper. At cap with |LLR| inside bounds → CONTINUE (caller
                # treats as inconclusive / stopped).
                self.decision = GSPRTDecision.CONTINUE
            return self.decision

        if self.llr >= self.config.upper_bound:
            self.decision = GSPRTDecision.ACCEPT_H1
        elif self.llr <= self.config.lower_bound:
            self.decision = GSPRTDecision.ACCEPT_H0
        else:
            self.decision = GSPRTDecision.CONTINUE
        return self.decision

    def summary(self) -> dict:
        games = self.wins + self.losses + self.draws
        score = (self.wins + 0.5 * self.draws) / max(games, 1)
        elo, elo_lo, elo_hi = pentanomial_elo_ci(self.ptnml)
        return {
            "games": games,
            "pairs": sum(self.ptnml),
            "wins": self.wins,
            "losses": self.losses,
            "draws": self.draws,
            "ptnml": list(self.ptnml),
            "score": round(score, 6),
            "elo": None if elo is None else round(elo, 2),
            "elo_ci95": None
            if elo_lo is None
            else [round(elo_lo, 2), round(elo_hi, 2)],
            "llr": None if self.llr != self.llr else round(self.llr, 6),  # NaN → null
            "llr_undefined": getattr(self, "_llr_error", None),
            "lower_bound": round(self.config.lower_bound, 6),
            "upper_bound": round(self.config.upper_bound, 6),
            "decision": self.decision.value,
            "elo0": self.config.elo0,
            "elo1": self.config.elo1,
            "alpha": self.config.alpha,
            "beta": self.config.beta,
            "elo_model": self.config.elo_model,
            "max_games": self.config.max_games,
        }


# ---------------------------------------------------------------------------
# Core LLRcalc port (fishtest)
# ---------------------------------------------------------------------------


def secular(pdf: list[tuple[float, float]]) -> float:
    epsilon = 1e-9
    values = [ai for ai, _ in pdf]
    v, w = min(values), max(values)
    if v * w >= 0:
        raise ValueError("secular equation requires support straddling zero")
    lower_bound = -1.0 / w
    upper_bound = -1.0 / v

    def f(x: float) -> float:
        return sum(pi * ai / (1.0 + x * ai) for ai, pi in pdf)

    x, res = scipy.optimize.brentq(
        f, lower_bound + epsilon, upper_bound - epsilon, full_output=True, disp=False
    )
    if not res.converged:
        raise ValueError("secular root finding did not converge")
    return float(x)


def uniform(pdf: list[tuple[float, float]]) -> list[tuple[float, float]]:
    n = len(pdf)
    return [(ai, 1.0 / n) for ai, _ in pdf]


def stats(pdf: list[tuple[float, float]]) -> tuple[float, float]:
    epsilon = 1e-3
    for _, pi in pdf:
        assert -epsilon <= pi <= 1.0 + epsilon
    n = sum(pi for _, pi in pdf)
    assert abs(n - 1.0) < epsilon
    s = sum(pi * ai for ai, pi in pdf)
    var = sum(pi * (ai - s) ** 2 for ai, pi in pdf)
    return s, var


def mle_expected(pdfhat: list[tuple[float, float]], s: float) -> list[tuple[float, float]]:
    pdf1 = [(ai - s, pi) for ai, pi in pdfhat]
    x = secular(pdf1)
    pdf_mle = [(ai, pi / (1.0 + x * (ai - s))) for ai, pi in pdfhat]
    s_, _ = stats(pdf_mle)
    assert abs(s - s_) < 1e-6
    return pdf_mle


def mle_t_value(
    pdfhat: list[tuple[float, float]], ref: float, s: float
) -> list[tuple[float, float]]:
    n = len(pdfhat)
    pdf_mle = uniform(pdfhat)
    for _ in range(10):
        pdf_prev = pdf_mle
        mu, var = stats(pdf_mle)
        sigma = var**0.5
        pdf1 = [
            (ai - ref - s * sigma * (1.0 + ((mu - ai) / sigma) ** 2) / 2.0, pi)
            for ai, pi in pdfhat
        ]
        x = secular(pdf1)
        pdf_mle = [(pdfhat[i][0], pdfhat[i][1] / (1.0 + x * pdf1[i][0])) for i in range(n)]
        if max(abs(pdf_prev[i][1] - pdf_mle[i][1]) for i in range(n)) < 1e-9:
            break
    mu, var = stats(pdf_mle)
    assert abs(s - (mu - ref) / var**0.5) < 1e-5
    return pdf_mle


def llr_jumps(
    pdf: list[tuple[float, float]],
    s0: float,
    s1: float,
    ref: float | None = None,
    statistic: str = "expectation",
) -> list[tuple[float, float]]:
    if statistic == "expectation":
        pdf0, pdf1 = [mle_expected(pdf, s) for s in (s0, s1)]
    elif statistic == "t_value":
        assert ref is not None
        pdf0, pdf1 = [mle_t_value(pdf, ref, s) for s in (s0, s1)]
    else:
        raise ValueError(statistic)
    return [
        (math.log(pdf1[i][1]) - math.log(pdf0[i][1]), pdf[i][1]) for i in range(len(pdf))
    ]


def llr(
    pdf: list[tuple[float, float]],
    s0: float,
    s1: float,
    ref: float | None = None,
    statistic: str = "expectation",
) -> float:
    return stats(llr_jumps(pdf, s0, s1, ref=ref, statistic=statistic))[0]


def logistic_score(elo: float) -> float:
    return 1.0 / (1.0 + 10.0 ** (-elo / 400.0))


def regularize(results: Sequence[float | int]) -> list[float]:
    epsilon = 1e-3
    out = [float(x) for x in results]
    for i, v in enumerate(out):
        if v == 0.0:
            out[i] = epsilon
    return out


def results_to_pdf(results: Sequence[float | int]) -> tuple[float, list[tuple[float, float]]]:
    results = regularize(results)
    n = sum(results)
    count = len(results)
    return n, [(i / (count - 1), results[i] / n) for i in range(count)]


def llr_logistic(elo0: float, elo1: float, results: Sequence[float | int]) -> float:
    s0, s1 = logistic_score(elo0), logistic_score(elo1)
    n, pdf = results_to_pdf(results)
    return n * llr(pdf, s0, s1, statistic="expectation")


def llr_normalized(nelo0: float, nelo1: float, results: Sequence[float | int]) -> float:
    nt0, nt1 = nelo0 / NELO_DIVIDED_BY_NT, nelo1 / NELO_DIVIDED_BY_NT
    sqrt2 = 2.0**0.5
    if len(results) == 3:
        t0, t1 = nt0, nt1
    elif len(results) == 5:
        t0, t1 = nt0 * sqrt2, nt1 * sqrt2
    else:
        raise ValueError("results must be length 3 or 5")
    n, pdf = results_to_pdf(results)
    return n * llr(pdf, t0, t1, ref=0.5, statistic="t_value")


def score_to_elo(p: float) -> float:
    p = min(max(p, 1e-4), 1.0 - 1e-4)
    return -400.0 * math.log10(1.0 / p - 1.0)


def _norm_ppf(p: float) -> float:
    """Approximate inverse Φ via Beasley-Springer/Moro (portable, no scipy)."""
    # Coefficients from Peter J. Acklam's approximation.
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    plow = 0.02425
    phigh = 1.0 - plow
    if p <= 0.0 or p >= 1.0:
        raise ValueError("p out of (0,1)")
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (
            (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
            / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )
    if p > phigh:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        return -(
            (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5])
            / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
        )
    q = p - 0.5
    r = q * q
    return (
        (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
        / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    )


def pentanomial_elo_ci(
    ptnml: Sequence[int],
    *,
    confidence: float = 0.95,
) -> tuple[float | None, float | None, float | None]:
    """Logistic Elo point + two-sided CI from pentanomial pair scores.

    ``confidence=0.9875`` yields the informational 98.75% CI (V3-N1); it is
    never a pass rule.
    """
    pairs = sum(ptnml)
    if pairs == 0:
        return None, None, None
    vals = [0.0, 0.25, 0.5, 0.75, 1.0]
    probs = [c / pairs for c in ptnml]
    mean = sum(p * v for p, v in zip(probs, vals))
    var = sum(p * (v - mean) ** 2 for p, v in zip(probs, vals))
    se = math.sqrt(max(var, 1e-12) / pairs)
    z = _norm_ppf(0.5 + confidence / 2.0)
    games = 2 * pairs
    lo_p = min(max(mean - z * se, 0.5 / (games + 1)), 1.0 - 0.5 / (games + 1))
    hi_p = min(max(mean + z * se, 0.5 / (games + 1)), 1.0 - 0.5 / (games + 1))
    return score_to_elo(mean), score_to_elo(lo_p), score_to_elo(hi_p)
