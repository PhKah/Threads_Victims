"""Reliability and PAF/Promax exploratory factor analysis for survey blocks."""
from __future__ import annotations

from pathlib import Path
import warnings

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from factor_analyzer import Rotator
from factor_analyzer.factor_analyzer import calculate_bartlett_sphericity, calculate_kmo
from scipy.stats import chi2

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/interim/survey_standardized.csv"
TABLE_DIR = ROOT / "outputs/tables"
FIG_DIR = ROOT / "outputs/figures"
REPORT_DIR = ROOT / "outputs/reports"
PROCESSED = ROOT / "data/processed/survey_with_factors.csv"
SEED = 20261229
N_PA = 1000
BLOCKS = {
    "NT": [f"NT{i}" for i in range(1, 8)],
    "AH": [f"AH{i}" for i in range(1, 8)],
    "ĐH": [f"DH{i}" for i in range(1, 6)],
    "B4": [f"B4_{i}" for i in range(1, 7)],
}


def alpha(x: np.ndarray) -> float:
    k = x.shape[1]
    cov = np.cov(x, rowvar=False, ddof=1)
    total = x.sum(axis=1).var(ddof=1)
    return float(k / (k - 1) * (1 - np.trace(cov) / total)) if k > 1 and total > 0 else np.nan


def omega_total_one_factor(x: np.ndarray) -> float:
    """Omega total from a one-factor PAF solution on standardized items."""
    z = (x - x.mean(axis=0)) / x.std(axis=0, ddof=1)
    r = np.corrcoef(z, rowvar=False)
    load, _ = paf(r, 1)
    lam = load[:, 0]
    uniqueness = np.maximum(1 - lam**2, 0)
    numerator = np.sum(lam) ** 2
    return float(numerator / (numerator + uniqueness.sum())) if numerator + uniqueness.sum() else np.nan


def paf(r: np.ndarray, n_factors: int, tol: float = 1e-7, max_iter: int = 1000) -> tuple[np.ndarray, int]:
    """Iterative principal-axis factoring (PAF) from a Pearson correlation matrix."""
    r = np.asarray(r, dtype=float)
    inv = np.linalg.pinv(r)
    h2 = np.clip(1 - 1 / np.diag(inv), 0.05, 0.99)
    for iteration in range(1, max_iter + 1):
        reduced = r.copy()
        np.fill_diagonal(reduced, h2)
        vals, vecs = np.linalg.eigh(reduced)
        idx = np.argsort(vals)[::-1][:n_factors]
        vals_k = np.maximum(vals[idx], 0)
        load = vecs[:, idx] * np.sqrt(vals_k)
        new_h2 = np.clip(np.sum(load**2, axis=1), 0.01, 0.995)
        if np.max(np.abs(new_h2 - h2)) < tol:
            h2 = new_h2
            break
        h2 = new_h2
    reduced = r.copy()
    np.fill_diagonal(reduced, h2)
    vals, vecs = np.linalg.eigh(reduced)
    idx = np.argsort(vals)[::-1][:n_factors]
    return vecs[:, idx] * np.sqrt(np.maximum(vals[idx], 0)), iteration


def parallel_analysis(data: np.ndarray, n_iter: int = N_PA, seed: int = SEED) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    observed = np.linalg.eigvalsh(np.corrcoef(data, rowvar=False))[::-1]
    null = np.empty((n_iter, data.shape[1]))
    for i in range(n_iter):
        perm = np.column_stack([rng.permutation(data[:, j]) for j in range(data.shape[1])])
        null[i] = np.linalg.eigvalsh(np.corrcoef(perm, rowvar=False))[::-1]
    return observed, np.quantile(null, 0.95, axis=0)


def main() -> None:
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED.parent.mkdir(parents=True, exist_ok=True)
    data = pd.read_csv(DATA, encoding="utf-8-sig")
    adequacy, eigen_rows, reliability_rows, loading_rows, phi_rows = [], [], [], [], []
    factor_scores = pd.DataFrame(index=data.index)
    details: dict[str, dict] = {}
    rng = np.random.default_rng(SEED)

    reliability_groups = {
        "B4_exploratory_candidate": [f"B4_{i}" for i in range(1, 7)],
        "NT_F1_candidate": ["NT1", "NT2", "NT3", "NT4"],
        "NT_F2_candidate": ["NT6", "NT7"],
        "NT_Risk_candidate": ["NT1", "NT3", "NT4"],
        "NT_Algorithm_candidate": ["NT5", "NT6"],
        "AH_F1_candidate": ["AH1", "AH2", "AH3"],
        "AH_F2_candidate": ["AH4", "AH5", "AH6", "AH7"],
        "AH_Neg_candidate": ["AH1", "AH2", "AH3", "AH7"],
        "AH_Function_candidate": ["AH4", "AH5", "AH6"],
        "DH_All_candidate": [f"DH{i}" for i in range(1, 6)],
        "DH_Knowledge_candidate": ["DH2", "DH3"],
        "DH_Support_candidate": ["DH4", "DH5"],
    }
    for group, cols in reliability_groups.items():
        x = data[cols].to_numpy(float)
        r = np.corrcoef(x, rowvar=False)
        at = alpha(x)
        pair_r = float(r[0, 1]) if len(cols) == 2 else np.nan
        sb = float(2 * pair_r / (1 + pair_r)) if len(cols) == 2 and pair_r > -1 else np.nan
        omega = omega_total_one_factor(x) if len(cols) >= 3 else np.nan
        for i, item in enumerate(cols):
            rest = [j for j in range(len(cols)) if j != i]
            citc = float(np.corrcoef(x[:, i], x[:, rest].mean(axis=1))[0, 1])
            reliability_rows.append({"candidate_group": group, "item": item, "n_items": len(cols),
                                     "alpha_group": at, "omega_total_group": omega,
                                     "pearson_r_two_item": pair_r, "spearman_brown": sb,
                                     "corrected_item_total_r": citc,
                                     "method_note": "Two-item group: report Pearson r and Spearman–Brown; alpha is shown for completeness only." if len(cols) == 2 else "Omega is one-factor omega total; interpret only if group is sufficiently unidimensional."})

    for block, cols in BLOCKS.items():
        xdf = data[cols]
        x = xdf.to_numpy(float)
        if xdf.isna().any().any() or (xdf.std() == 0).any():
            raise ValueError(f"{block}: missing or zero-variance item prevents EFA.")
        msas, kmo_total = calculate_kmo(xdf)
        bartlett_chi, bartlett_p = calculate_bartlett_sphericity(xdf)
        observed, pa95 = parallel_analysis(x, seed=SEED + len(cols))
        keep_pa = int(np.sum(observed > pa95))
        eigen_one = int(np.sum(observed > 1.0))
        adequacy.append({"block": block, "n": len(x), "items": len(cols), "kmo_overall": float(kmo_total),
                         "bartlett_chi_square": float(bartlett_chi), "bartlett_df": len(cols)*(len(cols)-1)//2,
                         "bartlett_p": float(bartlett_p), "parallel_analysis_factors": keep_pa,
                         "eigenvalue_gt_1_factors": eigen_one,
                         "factorability_note": "EFA proceeded; factor count follows 95th-percentile permutation parallel analysis and is checked against scree/interpretability."})
        for item, msa in zip(cols, msas):
            adequacy.append({"block": block, "item": item, "n": len(x), "kmo_item_msa": float(msa)})
        for i, (obs, q95) in enumerate(zip(observed, pa95), 1):
            eigen_rows.append({"block": block, "component": i, "observed_eigenvalue": float(obs),
                               "parallel_95th_percentile": float(q95), "retain_by_parallel": bool(obs > q95)})

        fig, ax = plt.subplots(figsize=(7, 4.5))
        positions = np.arange(1, len(cols) + 1)
        ax.plot(positions, observed, marker="o", label="Eigenvalue quan sát")
        ax.plot(positions, pa95, marker="s", linestyle="--", label="Ngưỡng parallel analysis 95%")
        ax.axhline(1, color="gray", linewidth=1, linestyle=":", label="Eigenvalue = 1")
        ax.set(title=f"Scree và parallel analysis – {block}", xlabel="Thứ tự nhân tố", ylabel="Eigenvalue")
        ax.set_xticks(positions)
        ax.legend(frameon=False)
        fig.tight_layout()
        fig.savefig(FIG_DIR / f"PA_Scree_{block}.png", dpi=300)
        plt.close(fig)

        k = max(1, keep_pa)
        unrotated, n_iter = paf(np.corrcoef(x, rowvar=False), k)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            if k > 1:
                rotator = Rotator(method="promax")
                pattern = rotator.fit_transform(unrotated)
                phi = getattr(rotator, "phi_", np.eye(k))
            else:
                pattern, phi = unrotated, np.eye(1)
        # Factor signs are mathematically arbitrary. Orient each factor so its
        # largest absolute pattern coefficient is positive and apply the same
        # sign change to the oblique factor-correlation matrix.
        signs = np.ones(k)
        for j in range(k):
            if pattern[np.argmax(np.abs(pattern[:, j])), j] < 0:
                signs[j] = -1
        pattern = pattern * signs
        phi = np.diag(signs) @ phi @ np.diag(signs)
        for i in range(k):
            for j in range(k):
                phi_rows.append({"block": block, "factor_row": f"{block}_F{i+1}",
                                 "factor_column": f"{block}_F{j+1}", "factor_correlation": float(phi[i, j])})
        communalities = np.sum((pattern @ phi) * pattern, axis=1)
        for i, item in enumerate(cols):
            abs_loads = np.abs(pattern[i])
            primary = int(np.argmax(abs_loads))
            sorted_loads = np.sort(abs_loads)[::-1]
            cross = bool(len(sorted_loads) > 1 and sorted_loads[1] >= .30 and sorted_loads[0] - sorted_loads[1] < .20)
            near_cross = bool(len(sorted_loads) > 1 and sorted_loads[1] >= .25 and sorted_loads[0] - sorted_loads[1] < .20)
            row = {"block": block, "item": item, "communality": float(communalities[i]),
                   "primary_factor": f"{block}_F{primary+1}", "primary_loading": float(pattern[i, primary]),
                   "cross_loading_flag_abs_ge_0.30_gap_lt_0.20": cross,
                   "near_cross_loading_flag_abs_ge_0.25_gap_lt_0.20": near_cross}
            for j in range(k):
                row[f"{block}_F{j+1}"] = float(pattern[i, j])
            loading_rows.append(row)

        # Regression factor scores from the oblique common-factor model.
        z = (x - x.mean(axis=0)) / x.std(axis=0, ddof=1)
        r = np.corrcoef(z, rowvar=False)
        uniqueness = np.maximum(1 - np.diag(pattern @ phi @ pattern.T), 1e-5)
        sigma = pattern @ phi @ pattern.T + np.diag(uniqueness)
        weights = np.linalg.pinv(sigma) @ pattern @ phi
        scores = z @ weights
        for j in range(k):
            factor_scores[f"{block}_F{j+1}"] = scores[:, j]
        details[block] = {"k": k, "k_pa": keep_pa, "eigen_gt1": eigen_one, "iterations": n_iter,
                          "phi": phi.tolist(), "loads": pattern.tolist(), "items": cols,
                          "common_variance_explained_pct": float(100 * communalities.sum() / len(cols))}

    rel = pd.DataFrame(reliability_rows)
    adequacy_df = pd.DataFrame(adequacy)
    eigen_df = pd.DataFrame(eigen_rows)
    loading_df = pd.DataFrame(loading_rows)
    phi_df = pd.DataFrame(phi_rows)
    # Concise, publication-oriented Bảng 2 workbook and machine-readable CSVs.
    with pd.ExcelWriter(TABLE_DIR / "Bang_2_Reliability_EFA.xlsx", engine="openpyxl") as writer:
        adequacy_df.to_excel(writer, sheet_name="KMO_Bartlett", index=False)
        rel.to_excel(writer, sheet_name="Reliability", index=False)
        eigen_df.to_excel(writer, sheet_name="Eigen_PA", index=False)
        loading_df.to_excel(writer, sheet_name="Pattern_Loadings", index=False)
        phi_df.to_excel(writer, sheet_name="Factor_Correlations", index=False)
        pd.DataFrame([{"block": b, "n_factors_retained": v["k"], "parallel_analysis": v["k_pa"],
                       "eigenvalue_gt_1": v["eigen_gt1"], "common_variance_explained_pct": v["common_variance_explained_pct"],
                       "extraction": "PAF", "rotation": "Promax"}
                      for b, v in details.items()]).to_excel(writer, sheet_name="Decision_Summary", index=False)
    rel.to_csv(TABLE_DIR / "Bang_2_Reliability.csv", index=False, encoding="utf-8-sig")
    adequacy_df.to_csv(TABLE_DIR / "Bang_2_KMO_Bartlett.csv", index=False, encoding="utf-8-sig")
    loading_df.to_csv(TABLE_DIR / "Bang_2_EFA_Loadings.csv", index=False, encoding="utf-8-sig")
    eigen_df.to_csv(TABLE_DIR / "Bang_2_Eigen_PA.csv", index=False, encoding="utf-8-sig")
    phi_df.to_csv(TABLE_DIR / "Bang_2_Factor_Correlations.csv", index=False, encoding="utf-8-sig")
    factor_scores.insert(0, "ID", data["ID"])
    factor_scores.to_csv(PROCESSED, index=False, encoding="utf-8-sig")
    # Save method and decisions alongside machine-readable results.
    (REPORT_DIR / "gd2_efa_reliability_method.md").write_text(
        "# GĐ2 – Phương pháp và quyết định EFA\n\n"
        f"- Parallel analysis: {N_PA} hoán vị độc lập theo từng item, ngưỡng phân vị 95%, seed {SEED}.\n"
        "- Ma trận đầu vào: Pearson correlation trên item Likert 1–5; trích PAF lặp với communalities khởi tạo SMC; xoay Promax khi giữ từ 2 nhân tố.\n"
        "- Chọn số nhân tố theo số eigenvalue quan sát vượt ngưỡng PA; scree và eigenvalue > 1 được báo cáo đối chiếu. Không áp đặt nhân tố chỉ theo tên nhóm dự kiến.\n"
        "- Cross-loading chính được gắn cờ khi tải phụ tuyệt đối ≥ .30 và chênh tải lớn nhất/nhì < .20; cột near-cross bổ sung ngưỡng tải phụ ≥ .25 để nhận diện tải gần ngang nhau.\n"
        "- Điểm nhân tố xuất bằng regression factor scores từ mô hình oblique PAF/Promax; giữ cả điểm âm/dương, không chuẩn hóa lại sau chấm. Lý do: phản ánh đồng thời tải item và tương quan nhân tố, phù hợp cho phân tích tiếp theo hơn mean score khi cấu trúc chưa được xác nhận.\n"
        "- Kiểm định độ tin cậy dùng các nhóm ứng viên đã duyệt; omega là omega total một nhân tố và cần đọc cùng bằng chứng đơn hướng. Nhóm 2 item báo Pearson r và Spearman–Brown; không tính độ tin cậy cho item đơn.\n",
        encoding="utf-8")
    print("Retained factors:", {b.encode("ascii", "backslashreplace").decode(): d["k"] for b, d in details.items()})
    print("Created Bảng 2, diagnostics, scree/PA figures, and regression factor scores.")


if __name__ == "__main__":
    main()
