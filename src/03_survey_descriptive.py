"""Descriptive tables for the HUST survey (Table 1 survey section)."""
from __future__ import annotations

from pathlib import Path
import re

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/interim/survey_standardized.csv"
XLSX = ROOT / "data/raw/survey/KET_QUA_KHAO_SAT_THREADS.xlsx"
OUT = ROOT / "outputs/tables"


def value_label_map(code_text: str) -> dict[str, str]:
    if not isinstance(code_text, str):
        return {}
    mapping = {}
    for part in re.split(r"[;\n]+", code_text):
        m = re.match(r"\s*(\d+(?:\.\d+)?)\s*=\s*(.*?)\s*$", part)
        if m:
            mapping[m.group(1)] = m.group(2)
    return mapping


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    d = pd.read_csv(DATA, encoding="utf-8-sig")
    cb = pd.read_excel(XLSX, sheet_name="Codebook")
    labels = {str(r.iloc[1]): str(r.iloc[2]) for _, r in cb.iterrows() if pd.notna(r.iloc[1]) and pd.notna(r.iloc[2])}
    maps = {str(r.iloc[1]): value_label_map(r.iloc[4]) for _, r in cb.iterrows() if pd.notna(r.iloc[1])}
    n = len(d)

    categorical_vars = ["GT", "NAM", "TRUONG", "DOITUONG", "NGUON", "B2", "B3", "B7"]
    freq_rows = []
    for var in categorical_vars:
        counts = d[var].value_counts(dropna=False).sort_index()
        for value, count in counts.items():
            value_key = str(int(value)) if pd.notna(value) and float(value).is_integer() else str(value)
            freq_rows.append({"variable": var, "question": labels.get(var, var), "value": value,
                              "label": maps.get(var, {}).get(value_key, ""), "n": int(count),
                              "percent_of_respondents_N511": 100 * count / n,
                              "denominator": "All valid respondents (N=511)"})
    categorical = pd.DataFrame(freq_rows)

    numeric_vars = ["B1_GIO", "B1_GIO_log", *[f"B4_{i}" for i in range(1, 7)],
                    *[f"NT{i}" for i in range(1, 8)], *[f"AH{i}" for i in range(1, 8)],
                    *[f"DH{i}" for i in range(1, 6)], "B5_TONG", "B6_TONG"]
    numeric_rows = []
    for var in numeric_vars:
        s = d[var].dropna()
        numeric_rows.append({"variable": var, "question": labels.get(var, var), "n": len(s),
                             "mean": s.mean(), "sd": s.std(ddof=1), "median": s.median(),
                             "q1": s.quantile(.25), "q3": s.quantile(.75), "iqr": s.quantile(.75)-s.quantile(.25),
                             "minimum": s.min(), "maximum": s.max()})
    numeric = pd.DataFrame(numeric_rows)

    multiple_rows = []
    for prefix, count in [("B5", 15), ("B6", 7)]:
        cols = [f"{prefix}_{i}" for i in range(1, count + 1)]
        total_selections = int(d[cols].sum().sum())
        for col in cols:
            selected = int(d[col].sum())
            question = labels.get(col, col)
            multiple_rows.append({"variable": col, "question": question,
                                  "selected_n": selected, "respondent_denominator": n,
                                  "percent_of_respondents_N511": 100 * selected / n,
                                  "total_selections_in_block": total_selections,
                                  "percent_of_all_selections_in_block": 100 * selected / total_selections if total_selections else np.nan,
                                  "response_rule": "Multiple response; B6 max 3 selections" if prefix == "B6" else "Multiple response"})
    multiple = pd.DataFrame(multiple_rows)

    # Descriptive overview for demographics and use behavior, with complete
    # frequency counts for categorical and multiple-response items.
    with pd.ExcelWriter(OUT / "Bang_1_Survey_Sample.xlsx", engine="openpyxl") as writer:
        categorical.to_excel(writer, sheet_name="A1_A4_B2_B3_B7", index=False)
        numeric.to_excel(writer, sheet_name="Likert_B1_Totals", index=False)
        multiple.to_excel(writer, sheet_name="B5_B6_Multiple", index=False)
    categorical.to_csv(OUT / "Bang_1_Survey_Categorical.csv", index=False, encoding="utf-8-sig")
    numeric.to_csv(OUT / "Bang_1_Survey_Continuous_Likert.csv", index=False, encoding="utf-8-sig")
    multiple.to_csv(OUT / "Bang_1_Survey_B5_B6.csv", index=False, encoding="utf-8-sig")
    multiple[multiple.variable.str.startswith("B5_")][["variable", "question", "selected_n", "percent_of_respondents_N511"]].to_csv(
        ROOT / "data/interim/survey_b5_rates.csv", index=False, encoding="utf-8-sig")
    print(f"N={n}; exported {len(categorical)} categorical levels, {len(numeric)} numeric summaries, {len(multiple)} multiple-response rows.")


if __name__ == "__main__":
    main()
