"""A/B test analysis -- SIMULATED DATA, method demonstration only.

模拟数据方法演示: no real company experiment is used here. Public
e-commerce experiment logs with a clear licence/provenance are scarce
(the well-known Kaggle "Marketing A/B Testing" file has unclear origin;
the Upworthy Research Archive is real but measures headline clicks,
not e-commerce conversion, and is far larger than this project needs),
so the experiment below is simulated with a fixed seed to demonstrate
the full workflow: power / sample-size design, SRM and covariate
balance checks, primary-metric inference, guardrails and a
pre-specified ship / no-ship decision rule. Simulated lifts must NOT
be quoted as real business impact.

Scenario: adding a free-shipping progress bar ("再买 £X 免邮") on the
cart page. Primary metric: purchase conversion rate. Guardrails:
revenue per user, average order value, order cancellation rate.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats

SEED = 42
BASELINE_RATE = 0.080          # assumed control conversion (design input)
MDE_ABS = 0.008                # minimum detectable effect: +0.8 pp (+10% rel.)
ALPHA = 0.05                   # two-sided
POWER = 0.80
TRUE_EFFECT = 0.009            # data-generating effect (simulation truth)
N_PER_GROUP = 20_000           # rounded up from the required sample size


def required_n_per_group(p1: float, mde: float, alpha: float = ALPHA,
                         power: float = POWER) -> int:
    """Two-proportion sample size (normal approximation, equal split)."""
    p2 = p1 + mde
    p_bar = (p1 + p2) / 2
    z_a = stats.norm.ppf(1 - alpha / 2)
    z_b = stats.norm.ppf(power)
    n = (z_a * math.sqrt(2 * p_bar * (1 - p_bar))
         + z_b * math.sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 / mde ** 2
    return math.ceil(n)


def simulate(rng: np.random.Generator, n_per_group: int = N_PER_GROUP):
    """One row per randomised user; covariates drawn pre-treatment."""
    n = 2 * n_per_group
    # Bernoulli(0.5) assignment per user, so the SRM check below is a
    # real test of the realised split rather than a tautology.
    treated = rng.binomial(1, 0.5, n)
    group = np.where(treated == 1, "treatment", "control")

    device_mobile = rng.binomial(1, 0.65, n)          # 65% mobile traffic
    new_user = rng.binomial(1, 0.40, n)               # 40% new users
    pre_visits = rng.poisson(2.0, n)                  # visits in prior 28d

    # Conversion propensity varies by segment; treatment adds TRUE_EFFECT.
    # Intercept calibrated so the marginal control rate is ~8.0% after
    # the segment adjustments below (mobile/new-user penalties).
    p = (0.0902
         - 0.015 * device_mobile
         - 0.020 * new_user
         + 0.004 * np.minimum(pre_visits, 5)
         + TRUE_EFFECT * treated)
    p = np.clip(p, 0.001, 0.95)
    converted = rng.binomial(1, p)

    # Order value among converters (lognormal, mean ~ GBP 46); the
    # progress bar may slightly raise basket size (+3% in the DGP).
    aov = np.where(converted == 1,
                   rng.lognormal(mean=3.65, sigma=0.55, size=n)
                   * (1 + 0.03 * treated), 0.0)
    # Cancellation among orders: guardrail, no true effect in the DGP.
    cancelled = np.where(converted == 1,
                         rng.binomial(1, 0.04, n), 0)
    return {
        "group": group, "treated": treated,
        "device_mobile": device_mobile, "new_user": new_user,
        "pre_visits": pre_visits, "converted": converted,
        "revenue": aov, "cancelled": cancelled,
    }


def _smd(a: np.ndarray, b: np.ndarray) -> float:
    """Standardised mean difference (balance diagnostic, |SMD| < 0.1 ok)."""
    pooled = math.sqrt((a.var(ddof=1) + b.var(ddof=1)) / 2)
    return float((b.mean() - a.mean()) / pooled) if pooled else 0.0


def _two_proportion(x1, n1, x2, n2):
    """Difference, z-test, chi-square and Wald CI for p2 - p1."""
    p1, p2 = x1 / n1, x2 / n2
    diff = p2 - p1
    p_pool = (x1 + x2) / (n1 + n2)
    se_pool = math.sqrt(p_pool * (1 - p_pool) * (1 / n1 + 1 / n2))
    z = diff / se_pool
    p_value = 2 * (1 - stats.norm.cdf(abs(z)))
    chi2 = z ** 2  # equivalent for a 2x2 table without Yates correction
    se = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    half = stats.norm.ppf(0.975) * se
    return p1, p2, diff, z, p_value, chi2, (diff - half, diff + half)


def run_ab_test() -> tuple[dict, list[dict]]:
    """Returns (summary dict, covariate-balance rows)."""
    rng = np.random.default_rng(SEED)
    d = simulate(rng)
    ctrl, trt = d["treated"] == 0, d["treated"] == 1
    n_c, n_t = int(ctrl.sum()), int(trt.sum())
    x_c, x_t = int(d["converted"][ctrl].sum()), int(d["converted"][trt].sum())

    # --- randomisation checks -------------------------------------------
    # SRM: observed split vs designed 50/50 (chi-square goodness of fit).
    srm_chi2, srm_p = stats.chisquare([n_c, n_t], f_exp=[(n_c + n_t) / 2] * 2)
    balance = []
    for cov in ["device_mobile", "new_user", "pre_visits"]:
        a, b = d[cov][ctrl].astype(float), d[cov][trt].astype(float)
        balance.append({
            "covariate": cov,
            "control_mean": round(float(a.mean()), 4),
            "treatment_mean": round(float(b.mean()), 4),
            "smd": round(_smd(a, b), 4),
            "balanced_abs_smd_lt_0.1": bool(abs(_smd(a, b)) < 0.1),
        })

    # --- primary metric ---------------------------------------------------
    p_c, p_t, diff, z, p_value, chi2, ci = _two_proportion(x_c, n_c, x_t, n_t)

    # --- guardrails ---------------------------------------------------------
    rev_c, rev_t = d["revenue"][ctrl], d["revenue"][trt]
    rpu_diff = float(rev_t.mean() - rev_c.mean())
    rpu_se = math.sqrt(rev_c.var(ddof=1) / n_c + rev_t.var(ddof=1) / n_t)
    rpu_ci = (rpu_diff - 1.96 * rpu_se, rpu_diff + 1.96 * rpu_se)
    aov_c = float(rev_c[rev_c > 0].mean())
    aov_t = float(rev_t[rev_t > 0].mean())
    can_c = int(d["cancelled"][ctrl].sum())
    can_t = int(d["cancelled"][trt].sum())
    _, _, can_diff, _, can_p, _, can_ci = _two_proportion(can_c, x_c, can_t, x_t)

    # --- pre-specified decision rule ---------------------------------------
    # Ship if: primary CI excludes 0 on the positive side AND revenue per
    # user is not significantly negative AND cancellation-rate increase
    # stays within the +1.0 pp non-inferiority margin (upper CI bound).
    primary_ok = ci[0] > 0
    rpu_ok = rpu_ci[0] > -0.05          # tolerate at most GBP 0.05/user loss
    cancel_ok = can_ci[1] < 0.01        # +1.0 pp margin
    ship = bool(primary_ok and rpu_ok and cancel_ok)

    summary = {
        "data_nature": "模拟数据方法演示 (simulated, seed=42); not a real experiment",
        "scenario": "Cart-page free-shipping progress bar 购物车满额包邮进度条",
        "design": {
            "baseline_conversion_assumed": BASELINE_RATE,
            "mde_abs_pp": MDE_ABS * 100,
            "mde_relative_pct": round(100 * MDE_ABS / BASELINE_RATE, 1),
            "alpha_two_sided": ALPHA,
            "power": POWER,
            "required_n_per_group": required_n_per_group(BASELINE_RATE, MDE_ABS),
            "planned_n_per_group": N_PER_GROUP,
            "allocation": "50/50 user-level randomisation",
        },
        "randomisation_checks": {
            "n_control": n_c, "n_treatment": n_t,
            "srm_chi2": round(float(srm_chi2), 4),
            "srm_p_value": round(float(srm_p), 4),
            "srm_flag": bool(srm_p < 0.01),
        },
        "primary_metric": {
            "metric": "purchase conversion rate",
            "control_conversions": x_c, "treatment_conversions": x_t,
            "control_rate": round(p_c, 5), "treatment_rate": round(p_t, 5),
            "abs_diff_pp": round(diff * 100, 3),
            "abs_diff_ci95_pp": [round(ci[0] * 100, 3), round(ci[1] * 100, 3)],
            "relative_lift_pct": round(100 * diff / p_c, 2),
            "z_statistic": round(z, 3),
            "chi2_statistic": round(chi2, 3),
            "p_value": float(f"{p_value:.3g}"),
        },
        "guardrails": {
            "revenue_per_user_gbp_control": round(float(rev_c.mean()), 3),
            "revenue_per_user_gbp_treatment": round(float(rev_t.mean()), 3),
            "revenue_per_user_diff_ci95": [round(rpu_ci[0], 3), round(rpu_ci[1], 3)],
            "aov_gbp_control": round(aov_c, 2),
            "aov_gbp_treatment": round(aov_t, 2),
            "cancellation_rate_control": round(can_c / x_c, 4),
            "cancellation_rate_treatment": round(can_t / x_t, 4),
            "cancellation_diff_pp": round(can_diff * 100, 3),
            "cancellation_diff_ci95_pp": [round(can_ci[0] * 100, 3),
                                          round(can_ci[1] * 100, 3)],
            "cancellation_p_value": round(float(can_p), 4),
        },
        "decision": {
            "rule": "Ship iff primary 95% CI > 0, RPU lower CI > -GBP 0.05, "
                    "and cancellation upper CI < +1.0 pp (pre-specified).",
            "primary_ok": bool(primary_ok), "rpu_ok": bool(rpu_ok),
            "cancellation_ok": bool(cancel_ok),
            "recommendation": "SHIP (in this simulation)" if ship
                              else "DO NOT SHIP / keep testing (in this simulation)",
        },
        "caveats": [
            "Simulated data: the lift reflects the assumed TRUE_EFFECT, "
            "not evidence about any real product.",
            "No peeking correction: analyse once at the planned n, or use "
            "sequential methods if monitoring daily.",
            "Guardrails are checked against pre-set margins, not p-hacked "
            "after seeing results.",
        ],
    }
    return summary, balance


if __name__ == "__main__":
    import json
    s, b = run_ab_test()
    print(json.dumps({"summary": s, "balance": b}, ensure_ascii=False, indent=2))
