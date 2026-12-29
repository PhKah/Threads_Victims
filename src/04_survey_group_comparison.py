"""Group comparisons for survey behavior and EFA factor scores."""
from __future__ import annotations

from pathlib import Path
import re

import numpy as np
import pandas as pd
from scipy import stats
from scipy.optimize import brentq
from statsmodels.stats.multitest import multipletests

ROOT = Path(__file__).resolve().parents[1]
SURVEY = ROOT / "data/interim/survey_standardized.csv"
FACTORS = ROOT / "data/processed/survey_with_factors.csv"
XLSX = ROOT / "data/raw/survey/KET_QUA_KHAO_SAT_THREADS.xlsx"
TABLE_DIR = ROOT / "outputs/tables"
REPORT_DIR = ROOT / "outputs/reports"
SEED = 20261229
N_BOOT = 250
N_MC = 9999
GROUPS = ["GT", "NAM", "TRUONG", "DOITUONG", "NGUON", "B2", "B3"]
NUMERIC_OUTCOMES = ["B1_GIO", "B1_GIO_log", *[f"B4_{i}" for i in range(1, 7)]]
CATEGORICAL_OUTCOMES = [*[f"B5_{i}" for i in range(1, 16)], *[f"B6_{i}" for i in range(1, 8)], "B7"]


def cramers_v(a: np.ndarray, b: np.ndarray) -> float:
    _, ai = np.unique(a, return_inverse=True)
    _, bi = np.unique(b, return_inverse=True)
    tab = np.bincount(ai * (bi.max() + 1) + bi, minlength=(ai.max() + 1) * (bi.max() + 1)).reshape(ai.max() + 1, bi.max() + 1)
    if tab.size == 0 or min(tab.shape) < 2 or tab.sum() == 0:
        return np.nan
    expected = np.outer(tab.sum(axis=1), tab.sum(axis=0)) / tab.sum()
    stat = np.sum((tab - expected) ** 2 / np.maximum(expected, 1e-12))
    return float(np.sqrt(stat / (tab.sum() * (min(tab.shape) - 1))))


def bootstrap_ci(effect_fn, a: np.ndarray, b: np.ndarray, rng: np.random.Generator) -> tuple[float, float]:
    vals = []
    for _ in range(N_BOOT):
        ia = rng.integers(0, len(a), len(a))
        ib = rng.integers(0, len(b), len(b))
        val = effect_fn(a[ia], b[ib])
        if np.isfinite(val):
            vals.append(val)
    return (float(np.quantile(vals, .025)), float(np.quantile(vals, .975))) if vals else (np.nan, np.nan)


def rank_biserial(a: np.ndarray, b: np.ndarray) -> float:
    u = stats.mannwhitneyu(a, b, alternative="two-sided", method="asymptotic").statistic
    return float(2 * u / (len(a) * len(b)) - 1)


def epsilon_squared(h: float, n: int, k: int) -> float:
    return float(max(0.0, (h - k + 1) / (n - k))) if n > k else np.nan


def cramers_v_ci(statistic: float, df: int, n: int, min_dim: int) -> tuple[float, float]:
    """95% interval by inversion of the noncentral chi-square distribution."""
    if df <= 0 or n <= 0 or min_dim <= 1:
        return np.nan, np.nan
    def cdf_at(ncp: float) -> float:
        return float(stats.ncx2.cdf(statistic, df, ncp))
    cdf_zero = cdf_at(0.0)
    upper_bound = max(1000.0, statistic * 100 + 100)
    lower_ncp = 0.0 if cdf_zero <= .975 else brentq(lambda v: cdf_at(v) - .975, 0, upper_bound)
    upper_ncp = 0.0 if cdf_zero <= .025 else brentq(lambda v: cdf_at(v) - .025, 0, upper_bound)
    denom = n * (min_dim - 1)
    return float(np.sqrt(lower_ncp / denom)), float(np.sqrt(upper_ncp / denom))


def label_maps() -> dict[str, dict[str, str]]:
    cb = pd.read_excel(XLSX, sheet_name="Codebook")
    result = {}
    for _, row in cb.iterrows():
        if pd.isna(row.iloc[1]):
            continue
        text = row.iloc[4]
        mapping = {}
        if isinstance(text, str):
            for part in re.split(r"[;\n]+", text):
                m = re.match(r"\s*(\d+(?:\.\d+)?)\s*=\s*(.*?)\s*$", part)
                if m:
                    mapping[m.group(1)] = m.group(2)
        result[str(row.iloc[1])] = mapping
    return result


def main() -> None:
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    survey = pd.read_csv(SURVEY, encoding="utf-8-sig")
    factors = pd.read_csv(FACTORS, encoding="utf-8-sig").drop(columns=["ID"])
    d = pd.concat([survey.reset_index(drop=True), factors.reset_index(drop=True)], axis=1)
    outcome_scores = [c for c in factors.columns if c != "ID"]
    # Factor scores supplement item-level B4 comparisons; the other item blocks
    # are represented by empirically extracted scores to avoid multiplying tests.
    numeric_outcomes = NUMERIC_OUTCOMES + outcome_scores
    labels = label_maps()
    rng = np.random.default_rng(SEED)
    rows, descriptives = [], []

    for group in GROUPS:
        levels = sorted(d[group].dropna().unique().tolist())
        for outcome in numeric_outcomes:
            valid = d[[group, outcome]].dropna()
            groups = [(level, valid.loc[valid[group] == level, outcome].to_numpy(float)) for level in levels]
            groups = [(level, values) for level, values in groups if len(values)]
            for level, values in groups:
                key = str(int(level)) if float(level).is_integer() else str(level)
                descriptives.append({"group_variable": group, "group_value": level,
                                     "group_label": labels.get(group, {}).get(key, ""),
                                     "outcome": outcome, "n": len(values), "mean": np.mean(values),
                                     "sd": np.std(values, ddof=1) if len(values) > 1 else np.nan,
                                     "median": np.median(values), "q1": np.quantile(values, .25),
                                     "q3": np.quantile(values, .75)})
            if len(groups) < 2:
                continue
            ns = [len(v) for _, v in groups]
            if len(groups) == 2:
                (g1, a), (g2, b) = groups
                test = stats.mannwhitneyu(a, b, alternative="two-sided", method="asymptotic")
                eff = rank_biserial(a, b)
                ci_low, ci_high = bootstrap_ci(rank_biserial, a, b, rng)
                test_name, statistic = "Mann–Whitney U", float(test.statistic)
                effect_name = "rank_biserial_r"
                group_note = f"Comparison order: {g1} vs {g2}"
            else:
                test = stats.kruskal(*(v for _, v in groups), nan_policy="omit")
                n_total, k = sum(ns), len(groups)
                eff = epsilon_squared(float(test.statistic), n_total, k)
                # Bootstrap rows within each observed group, preserving group sizes.
                boots = []
                for _ in range(N_BOOT):
                    sample = [rng.choice(v, size=len(v), replace=True) for _, v in groups]
                    h = stats.kruskal(*sample).statistic
                    boots.append(epsilon_squared(float(h), n_total, k))
                ci_low, ci_high = np.quantile(boots, [.025, .975])
                test_name, statistic = "Kruskal–Wallis H", float(test.statistic)
                effect_name = "epsilon_squared_rank"
                group_note = f"Groups: {len(groups)}; group n range {min(ns)}–{max(ns)}"
            rows.append({"group_variable": group, "outcome": outcome, "test": test_name,
                         "n_total": sum(ns), "group_ns": ";".join(f"{g}:{len(v)}" for g, v in groups),
                         "statistic": statistic, "p_raw": float(test.pvalue), "effect_name": effect_name,
                         "effect_size": eff, "effect_ci95_low": float(ci_low), "effect_ci95_high": float(ci_high),
                         "details": group_note})

        for outcome in CATEGORICAL_OUTCOMES:
            valid = d[[group, outcome]].dropna()
            tab = pd.crosstab(valid[group], valid[outcome])
            if tab.shape[0] < 2 or tab.shape[1] < 2:
                continue
            chi = stats.chi2_contingency(tab, correction=False)
            expected = chi.expected_freq
            min_expected = float(expected.min())
            if tab.shape == (2, 2) and min_expected < 5:
                test = stats.fisher_exact(tab.to_numpy(), alternative="two-sided")
                stat_val, pval, test_name = float(test.statistic), float(test.pvalue), "Fisher exact (2×2)"
            elif min_expected < 5:
                # Conditional Monte Carlo test with fixed row/column margins.
                try:
                    mc = stats.MonteCarloMethod(n_resamples=N_MC, rng=rng)
                    mc_test = stats.chi2_contingency(tab, correction=False, method=mc)
                    stat_val, pval, test_name = float(mc_test.statistic), float(mc_test.pvalue), f"Chi-square Monte Carlo ({N_MC})"
                except (AttributeError, TypeError, ValueError):
                    stat_val, pval, test_name = float(chi.statistic), float(chi.pvalue), "Chi-square asymptotic (sparse; fallback)"
            else:
                stat_val, pval, test_name = float(chi.statistic), float(chi.pvalue), "Chi-square"
            eff = cramers_v(valid[group].to_numpy(), valid[outcome].to_numpy())
            ci_low, ci_high = cramers_v_ci(float(chi.statistic), int(chi.dof), int(tab.to_numpy().sum()), min(tab.shape))
            group_ns = ";".join(f"{lvl}:{int((valid[group] == lvl).sum())}" for lvl in tab.index)
            rows.append({"group_variable": group, "outcome": outcome, "test": test_name,
                         "n_total": int(tab.to_numpy().sum()), "group_ns": group_ns,
                         "statistic": stat_val, "p_raw": pval, "effect_name": "Cramers_V",
                         "effect_size": eff, "effect_ci95_low": float(ci_low), "effect_ci95_high": float(ci_high),
                         "details": f"min expected cell={min_expected:.3f}; table={tab.shape[0]}x{tab.shape[1]}"})

    results = pd.DataFrame(rows)
    if len(results):
        results["p_holm_global"] = multipletests(results.p_raw.to_numpy(), method="holm")[1]
        results["p_bh_global"] = multipletests(results.p_raw.to_numpy(), method="fdr_bh")[1]
        results["p_holm_within_group_variable"] = results.groupby("group_variable").p_raw.transform(
            lambda s: multipletests(s.to_numpy(), method="holm")[1])
        results["p_bh_within_group_variable"] = results.groupby("group_variable").p_raw.transform(
            lambda s: multipletests(s.to_numpy(), method="fdr_bh")[1])
    results = results.sort_values(["p_holm_global", "p_raw"], na_position="last")
    desc = pd.DataFrame(descriptives)
    results.to_csv(TABLE_DIR / "Bang_3_Group_Comparison.csv", index=False, encoding="utf-8-sig")
    desc.to_csv(TABLE_DIR / "Bang_3_Group_Descriptives.csv", index=False, encoding="utf-8-sig")
    with pd.ExcelWriter(TABLE_DIR / "Bang_3_Group_Comparison.xlsx", engine="openpyxl") as writer:
        results.to_excel(writer, sheet_name="Tests", index=False)
        desc.to_excel(writer, sheet_name="Group_Descriptives", index=False)
    results.to_csv(REPORT_DIR / "gd3_group_tests_raw.csv", index=False, encoding="utf-8-sig")
    print(f"Completed {len(results)} group-outcome tests; p adjustments cover the full family.")
    print("NGUON rows:")
    print(results[results.group_variable == "NGUON"].head(15)[["outcome", "test", "statistic", "p_raw", "p_holm_global", "effect_size", "effect_ci95_low", "effect_ci95_high"]].to_string(index=False))


if __name__ == "__main__":
    main()
