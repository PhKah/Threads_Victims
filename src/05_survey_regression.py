"""Survey regression models, diagnostics, and sensitivity analyses."""
from __future__ import annotations

from pathlib import Path
import warnings

import numpy as np
import pandas as pd
import patsy
import statsmodels.api as sm
from scipy.stats import norm
from scipy.stats import chi2
from statsmodels.miscmodels.ordinal_model import OrderedModel
from statsmodels.stats.multitest import multipletests
from statsmodels.stats.outliers_influence import variance_inflation_factor

ROOT = Path(__file__).resolve().parents[1]
SURVEY = ROOT / "data/interim/survey_standardized.csv"
FACTORS = ROOT / "data/processed/survey_with_factors.csv"
OUT = ROOT / "outputs/tables"
REPORT = ROOT / "outputs/reports/GD4_Regression_Summary.md"


def grouped_data() -> tuple[pd.DataFrame, pd.DataFrame]:
    d = pd.read_csv(SURVEY, encoding="utf-8-sig")
    f = pd.read_csv(FACTORS, encoding="utf-8-sig").drop(columns="ID")
    d = pd.concat([d.reset_index(drop=True), f.reset_index(drop=True)], axis=1)
    d["B2_smartphone"] = (d.B2 == 1).astype(int)
    d["risk_134"] = d[["NT1", "NT3", "NT4"]].mean(axis=1)
    d["risk_34"] = d[["NT3", "NT4"]].mean(axis=1)
    d["AH_Neg_123"] = d[["AH1", "AH2", "AH3"]].mean(axis=1)
    d["AH_Func_4567"] = d[["AH4", "AH5", "AH6", "AH7"]].mean(axis=1)
    d["DH23"] = d[["DH2", "DH3"]].mean(axis=1)
    d["DH45"] = d[["DH4", "DH5"]].mean(axis=1)
    d["B6_active"] = d[["B6_5", "B6_6", "B6_7"]].sum(axis=1).astype(int)
    d["B6_passive"] = d[["B6_1", "B6_2", "B6_3"]].sum(axis=1).astype(int)
    d["NAM_grp"] = d.NAM.astype(str).replace({"5": "4+"})
    # Sparse schools/centres (each n<15) are combined into a single category.
    school_counts = d.TRUONG.value_counts()
    rare_schools = school_counts[school_counts < 15].index
    d["TRUONG_grp"] = d.TRUONG.map(lambda x: "Other (<15 each)" if x in rare_schools else str(int(x)))
    d["DOITUONG_grp"] = d.DOITUONG.astype(str)
    d["B3_grp"] = d.B3.astype(str)
    controls = ["C(GT)", "C(NAM_grp)", "C(TRUONG_grp)", "C(DOITUONG_grp)", "B2_smartphone", "C(B3_grp)", "C(NGUON)"]
    return d, pd.DataFrame({"original": ["NAM", "TRUONG", "DOITUONG", "B3"],
                            "levels_n<15": ["NAM=5 (n=10) merged into year 4+", 
                                            ", ".join(f"TRUONG={int(k)} (n={int(v)})" for k, v in school_counts[school_counts < 15].items()),
                                            "None", "None"],
                            "rule": ["NAM 4 and >4 years combined as 4+", 
                                     "all categories with n<15 combined as Other (<15 each)",
                                     "retain all categories (all n≥15)", "retain all categories (all n≥15)"]}), controls


def fit_ols(d: pd.DataFrame, model: str, outcome: str, predictors: list[str], controls: list[str], sensitivity: str = "primary") -> tuple[dict, pd.DataFrame, object]:
    formula = f"{outcome} ~ " + " + ".join(predictors + controls)
    y, x = patsy.dmatrices(formula, d, return_type="dataframe")
    fit = sm.OLS(y.iloc[:, 0], x).fit(cov_type="HC3")
    ci = fit.conf_int()
    rows = []
    for term in fit.params.index:
        rows.append({"model": model, "outcome": outcome, "analysis": sensitivity, "term": term,
                     "B": fit.params[term], "SE_robust": fit.bse[term], "CI95_low": ci.loc[term, 0],
                     "CI95_high": ci.loc[term, 1], "p_value": fit.pvalues[term],
                     "standardized_beta": fit.params[term] * x[term].std(ddof=0) / y.iloc[:, 0].std(ddof=0) if term in x and term != "Intercept" else np.nan,
                     "n": int(fit.nobs), "R2": fit.rsquared, "adjusted_R2": fit.rsquared_adj,
                     "F_robust": fit.fvalue, "F_p_value": fit.f_pvalue})
    return {"formula": formula, "n": int(fit.nobs), "R2": fit.rsquared, "adjR2": fit.rsquared_adj,
            "F": fit.fvalue, "Fp": fit.f_pvalue, "AIC": fit.aic, "BIC": fit.bic}, pd.DataFrame(rows), fit


def fit_ordinal(d: pd.DataFrame, model: str, outcome: str, predictors: list[str], controls: list[str], sensitivity: str = "primary") -> tuple[dict, pd.DataFrame, object, pd.DataFrame]:
    formula = " + ".join(predictors + controls)
    x = patsy.dmatrix(formula, d, return_type="dataframe", NA_action="drop")
    x = x.drop(columns=[c for c in x.columns if c == "Intercept"], errors="ignore")
    y = d.loc[x.index, outcome].astype(int)
    mod = OrderedModel(y, x, distr="logit")
    fit = mod.fit(method="bfgs", disp=False, maxiter=1000)
    # HC0 sandwich covariance from observation-level scores for robust ordinal SEs.
    scores = np.asarray(fit.model.score_obs(fit.params))
    bread = np.linalg.pinv(-np.asarray(fit.model.hessian(fit.params)))
    robust_cov = bread @ (scores.T @ scores) @ bread
    robust_se = np.sqrt(np.maximum(np.diag(robust_cov), 0))
    z = np.asarray(fit.params) / robust_se
    robust_p = 2 * norm.sf(np.abs(z))
    rows = []
    for term in x.columns:
        b = fit.params[term]
        j = fit.params.index.get_loc(term)
        rows.append({"model": model, "outcome": outcome, "analysis": sensitivity, "term": term,
                     "B_log_odds": b, "SE_robust_HC0": robust_se[j], "OR": np.exp(b),
                     "CI95_low_OR": np.exp(b - 1.96*robust_se[j]), "CI95_high_OR": np.exp(b + 1.96*robust_se[j]),
                     "p_value": robust_p[j], "n": int(fit.nobs)})
    null = OrderedModel(y, np.empty((len(y), 0)), distr="logit").fit(method="bfgs", disp=False, maxiter=1000)
    mcfadden = 1 - fit.llf / null.llf
    threshold_rows = []
    threshold_fits = []
    for threshold in sorted(y.unique())[:-1]:
        binary = (y > threshold).astype(int)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            try:
                fl = sm.Logit(binary, sm.add_constant(x, has_constant="add")).fit(disp=False, maxiter=300, method="lbfgs")
                threshold_fits.append((threshold, fl, bool(fl.mle_retvals.get("converged", False))))
            except Exception as exc:
                threshold_fits.append((threshold, None, False))
    for term in x.columns:
        coeffs = [float(fl.params[term]) for _, fl, converged in threshold_fits if fl is not None and converged]
        threshold_rows.append({"model": model, "outcome": outcome, "term": term,
                               "threshold_coeff_min": min(coeffs) if coeffs else np.nan,
                               "threshold_coeff_max": max(coeffs) if coeffs else np.nan,
                               "threshold_coeff_range": max(coeffs)-min(coeffs) if coeffs else np.nan,
                               "threshold_fits_converged": sum(c for _, _, c in threshold_fits),
                               "threshold_fits_total": len(threshold_fits),
                               "diagnostic": "Threshold-specific binary logit coefficient range; descriptive PO diagnostic, not formal Brant test."})
    return {"formula": formula, "n": int(fit.nobs), "McFadden_R2": mcfadden,
            "AIC": fit.aic, "BIC": fit.bic, "converged": bool(fit.mle_retvals.get("converged", False))}, pd.DataFrame(rows), fit, pd.DataFrame(threshold_rows)


def vif_rows(d: pd.DataFrame, model: str, predictors: list[str], controls: list[str]) -> list[dict]:
    x = patsy.dmatrix(" + ".join(predictors + controls), d, return_type="dataframe")
    x = x.drop(columns=[c for c in x.columns if c == "Intercept"], errors="ignore")
    out = []
    for i, col in enumerate(x.columns):
        try:
            v = variance_inflation_factor(x.to_numpy(), i)
        except Exception:
            v = np.nan
        out.append({"model": model, "term": col, "VIF": v})
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    (ROOT / "outputs/reports").mkdir(parents=True, exist_ok=True)
    d, grouping, controls = grouped_data()
    primary_rows, sensitivity_rows, model_rows, po_rows, diag_rows, vif = [], [], [], [], [], []
    # Model 1: ordinal outcomes and robust OLS risk composites.
    m1pred = ["B1_GIO_log"] + [f"B4_{i}" for i in range(1, 7)]
    for y in ["NT2", "NT7"]:
        summ, res, fit, po = fit_ordinal(d, "M1", y, m1pred, controls)
        primary_rows += res.to_dict("records"); po_rows += po.to_dict("records")
        model_rows.append({"model": "M1", "outcome": y, **summ})
        vif += vif_rows(d, "M1_"+y, m1pred, controls)
        summ2, res2, _, po2 = fit_ordinal(d, "M1", y, ["B1_GIO_log", "B4_F1"], controls, "B4_F1 sensitivity")
        sensitivity_rows += res2.to_dict("records"); po_rows += po2.to_dict("records")
        model_rows.append({"model": "M1_sensitivity_B4_F1", "outcome": y, **summ2})
    for y in ["risk_134", "risk_34"]:
        summ, res, _ = fit_ols(d, "M1", y, m1pred, controls, "primary NT1/3/4" if y == "risk_134" else "sensitivity NT3/4")
        (primary_rows if y == "risk_134" else sensitivity_rows).extend(res.to_dict("records"))
        model_rows.append({"model": "M1", "outcome": y, **summ})
        vif += vif_rows(d, "M1_"+y, m1pred, controls)
    # Model 2: bounded 0..3 ordinal totals plus binary logistic per B6 item.
    m2pred = ["B4_2", "B4_5", "AH7", "B1_GIO_log"]
    for y in ["B6_active", "B6_passive"]:
        summ, res, fit, po = fit_ordinal(d, "M2", y, m2pred, controls)
        primary_rows += res.to_dict("records"); po_rows += po.to_dict("records")
        model_rows.append({"model": "M2_ordinal", "outcome": y, **summ})
        vif += vif_rows(d, "M2_"+y, m2pred, controls)
    item_rows = []
    for i in range(1, 8):
        y = f"B6_{i}"
        formula = y + " ~ " + " + ".join(m2pred + controls)
        yy, xx = patsy.dmatrices(formula, d, return_type="dataframe")
        fit = sm.Logit(yy.iloc[:, 0], xx).fit(disp=False, maxiter=1000)
        ci = fit.conf_int()
        for term in fit.params.index:
            item_rows.append({"model": "M2_item_logistic", "outcome": y, "term": term, "B_log_odds": fit.params[term],
                              "SE": fit.bse[term], "OR": np.exp(fit.params[term]), "CI95_low_OR": np.exp(ci.loc[term, 0]),
                              "CI95_high_OR": np.exp(ci.loc[term, 1]), "p_value": fit.pvalues[term], "n": int(fit.nobs),
                              "converged": bool(fit.mle_retvals.get("converged", False))})
        model_rows.append({"model": "M2_item_logistic", "outcome": y, "n": int(fit.nobs), "AIC": fit.aic, "BIC": fit.bic,
                           "converged": bool(fit.mle_retvals.get("converged", False))})
        vif += vif_rows(d, "M2_"+y, m2pred, controls)
    items = pd.DataFrame(item_rows)
    if len(items):
        items["p_holm_within_term"] = items.groupby("term").p_value.transform(lambda s: multipletests(s, method="holm")[1])
        items["p_bh_within_term"] = items.groupby("term").p_value.transform(lambda s: multipletests(s, method="fdr_bh")[1])
    primary_rows += items.to_dict("records")
    # Model 3 main HC3 OLS and requested item-level ordinal sensitivities.
    m3pred = ["DH1", "DH23", "AH_F1", "AH_F2", "NT2", "NT7", "risk_134", "B1_GIO_log", "B4_2", "B4_5"]
    summ, res, _ = fit_ols(d, "M3", "DH45", m3pred, controls)
    primary_rows += res.to_dict("records"); model_rows.append({"model": "M3", "outcome": "DH45", **summ})
    vif += vif_rows(d, "M3", m3pred, controls)
    m3sens = ["DH1", "DH2", "DH3", "AH_F1", "AH_F2", "NT2", "NT7", "risk_34", "B1_GIO_log", "B4_2", "B4_5"]
    summ, res, _ = fit_ols(d, "M3_sensitivity", "DH45", m3sens, controls, "DH2/DH3 separate; NT3/4 risk")
    sensitivity_rows += res.to_dict("records"); model_rows.append({"model": "M3_sensitivity", "outcome": "DH45", **summ})
    for y in ["DH4", "DH5"]:
        summ, res, fit, po = fit_ordinal(d, "M3_item_sensitivity", y, m3sens, controls, "ordinal item outcome")
        sensitivity_rows += res.to_dict("records"); po_rows += po.to_dict("records")
        model_rows.append({"model": "M3_item_sensitivity", "outcome": y, **summ})
        vif += vif_rows(d, "M3_"+y, m3sens, controls)

    primary = pd.DataFrame(primary_rows)
    sensitivity = pd.DataFrame(sensitivity_rows)
    model_summary = pd.DataFrame(model_rows)
    po = pd.DataFrame(po_rows)
    vif_df = pd.DataFrame(vif)
    diag = pd.DataFrame([{"outcome": y, "mean": d[y].mean(), "variance": d[y].var(ddof=1),
                          "zero_n": int((d[y] == 0).sum()), "zero_pct": 100*(d[y] == 0).mean(),
                          "max_n": int((d[y] == 3).sum()), "note": "Bounded ordinal 0–3; ordinal logit primary, binary item models also reported."}
                         for y in ["B6_active", "B6_passive"]])
    grouping.to_csv(OUT / "Bang_4_Grouping_Rules.csv", index=False, encoding="utf-8-sig")
    primary.to_csv(OUT / "Bang_4_Regression_Detailed.csv", index=False, encoding="utf-8-sig")
    sensitivity.to_csv(OUT / "Bang_4_Sensitivity_Detailed.csv", index=False, encoding="utf-8-sig")
    po.to_csv(OUT / "Bang_4_Ordinal_Diagnostics.csv", index=False, encoding="utf-8-sig")
    vif_df.to_csv(OUT / "Bang_4_VIF.csv", index=False, encoding="utf-8-sig")
    diag.to_csv(OUT / "Bang_4_B6_Count_Diagnostics.csv", index=False, encoding="utf-8-sig")
    with pd.ExcelWriter(OUT / "Bang_4_Regression_Models.xlsx", engine="openpyxl") as w:
        model_summary.to_excel(w, sheet_name="Model_Summary", index=False)
        primary.to_excel(w, sheet_name="Primary_Coefficients", index=False)
        sensitivity.to_excel(w, sheet_name="Sensitivity", index=False)
        po.to_excel(w, sheet_name="Ordinal_Diagnostics", index=False)
        vif_df.to_excel(w, sheet_name="VIF", index=False)
        diag.to_excel(w, sheet_name="B6_Count_Diagnostics", index=False)
        grouping.to_excel(w, sheet_name="Grouping_Rules", index=False)
    print("Regression outputs written.")


if __name__ == "__main__":
    main()
