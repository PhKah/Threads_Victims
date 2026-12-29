"""Create Vietnamese-facing versions of analysis tables while preserving codes."""
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "outputs/tables"

HEADERS = {
    "variable": "Biến", "question": "Nội dung câu hỏi", "value": "Mã trả lời", "label": "Nhãn trả lời",
    "n": "Cỡ mẫu (n)", "mean": "Trung bình", "sd": "Độ lệch chuẩn", "median": "Trung vị",
    "q1": "Tứ phân vị 1 (Q1)", "q3": "Tứ phân vị 3 (Q3)", "iqr": "Khoảng tứ phân vị (IQR)",
    "minimum": "Nhỏ nhất", "maximum": "Lớn nhất", "selected_n": "Số người chọn",
    "respondent_denominator": "Mẫu số người trả lời", "percent_of_respondents_N511": "% trên N=511",
    "total_selections_in_block": "Tổng lượt chọn trong nhóm", "percent_of_all_selections_in_block": "% trên tổng lượt chọn",
    "response_rule": "Quy tắc trả lời", "group": "Nhóm biến", "item": "Mục hỏi",
    "candidate_group": "Nhóm thang đo dự kiến", "n_items": "Số mục hỏi", "alpha_group": "Cronbach’s Alpha",
    "omega_total_group": "McDonald’s Omega tổng", "pearson_r_two_item": "Tương quan Pearson r (2 mục)",
    "spearman_brown": "Spearman–Brown", "corrected_item_total_r": "Tương quan biến–tổng hiệu chỉnh",
    "method_note": "Ghi chú phương pháp", "block": "Khối câu hỏi", "items": "Số mục hỏi",
    "kmo_overall": "KMO tổng thể", "kmo_item_msa": "MSA từng mục", "bartlett_chi_square": "Bartlett χ²",
    "bartlett_df": "Bậc tự do", "bartlett_p": "p của Bartlett", "parallel_analysis_factors": "Số nhân tố theo phân tích song song",
    "eigenvalue_gt_1_factors": "Số eigenvalue > 1", "factorability_note": "Ghi chú khả năng phân tích nhân tố",
    "component": "Thứ tự nhân tố", "observed_eigenvalue": "Eigenvalue quan sát",
    "parallel_95th_percentile": "Ngưỡng phân tích song song 95%", "retain_by_parallel": "Giữ theo phân tích song song",
    "communality": "Phương sai chung (communality)", "primary_factor": "Nhân tố tải chính",
    "primary_loading": "Tải nhân tố chính", "cross_loading_flag_abs_ge_0.30_gap_lt_0.20": "Tải chéo (ngưỡng .30)",
    "near_cross_loading_flag_abs_ge_0.25_gap_lt_0.20": "Tải chéo gần ngưỡng (.25)",
    "n_factors_retained": "Số nhân tố giữ lại", "parallel_analysis": "Số nhân tố PA",
    "eigenvalue_gt_1": "Số nhân tố eigenvalue > 1", "common_variance_explained_pct": "% phương sai chung",
    "extraction": "Phương pháp trích", "rotation": "Phép xoay", "factor_row": "Nhân tố hàng",
    "factor_column": "Nhân tố cột", "factor_correlation": "Tương quan nhân tố",
    "group_variable": "Biến phân nhóm", "group_value": "Mã nhóm", "group_label": "Nhãn nhóm",
    "outcome": "Biến kết quả", "test": "Kiểm định", "n_total": "Tổng cỡ mẫu",
    "group_ns": "Cỡ mẫu từng nhóm", "statistic": "Thống kê kiểm định", "p_raw": "p chưa hiệu chỉnh",
    "p_value": "p-value", "p_holm_global": "p Holm toàn bộ", "p_bh_global": "p BH toàn bộ",
    "p_holm_within_group_variable": "p Holm trong biến nhóm", "p_bh_within_group_variable": "p BH trong biến nhóm",
    "effect_name": "Tên kích thước ảnh hưởng", "effect_size": "Kích thước ảnh hưởng",
    "effect_ci95_low": "CI 95% dưới (ảnh hưởng)", "effect_ci95_high": "CI 95% trên (ảnh hưởng)",
    "details": "Chi tiết", "formula": "Công thức mô hình", "analysis": "Phân tích",
    "term": "Biến giải thích / hệ số", "B": "Hệ số B", "B_log_odds": "Hệ số log-odds",
    "SE_robust": "Sai số chuẩn vững HC3", "SE_robust_HC0": "Sai số chuẩn vững HC0",
    "SE": "Sai số chuẩn", "CI95_low": "CI 95% dưới", "CI95_high": "CI 95% trên",
    "OR": "Tỷ số odds (OR)", "CI95_low_OR": "CI 95% dưới của OR", "CI95_high_OR": "CI 95% trên của OR",
    "standardized_beta": "Hệ số beta chuẩn hóa", "R2": "R²", "adjR2": "R² hiệu chỉnh",
    "adjusted_R2": "R² hiệu chỉnh", "McFadden_R2": "Pseudo-R² McFadden", "F": "F vững",
    "F_robust": "F vững", "Fp": "p của F", "F_p_value": "p của F", "AIC": "AIC", "BIC": "BIC",
    "converged": "Hội tụ", "VIF": "VIF", "threshold_coeff_min": "Hệ số ngưỡng nhỏ nhất",
    "threshold_coeff_max": "Hệ số ngưỡng lớn nhất", "threshold_coeff_range": "Khoảng biến thiên hệ số ngưỡng",
    "threshold_fits_converged": "Số mô hình ngưỡng hội tụ", "threshold_fits_total": "Tổng mô hình ngưỡng",
    "diagnostic": "Chẩn đoán", "variance": "Phương sai", "zero_n": "Số giá trị 0", "zero_pct": "% giá trị 0",
    "max_n": "Số giá trị bằng 3", "note": "Ghi chú", "original": "Biến gốc", "levels_n<15": "Mức có n<15",
    "rule": "Quy tắc gộp",
}

SHEETS = {
    "A1_A4_B2_B3_B7": "Nhân khẩu học và hành vi", "Likert_B1_Totals": "Thống kê Likert và tổng",
    "B5_B6_Multiple": "Câu hỏi chọn nhiều", "KMO_Bartlett": "KMO và Bartlett",
    "Reliability": "Độ tin cậy", "Eigen_PA": "Eigenvalue và PA", "Pattern_Loadings": "Ma trận tải Promax",
    "Decision_Summary": "Tóm tắt cấu trúc", "Factor_Correlations": "Tương quan nhân tố",
    "Tests": "Kiểm định nhóm", "Group_Descriptives": "Mô tả theo nhóm", "Model_Summary": "Tóm tắt mô hình",
    "Primary_Coefficients": "Hệ số mô hình chính", "Sensitivity": "Phân tích độ nhạy",
    "Ordinal_Diagnostics": "Chẩn đoán hồi quy thứ bậc", "VIF": "Đa cộng tuyến VIF",
    "B6_Count_Diagnostics": "Chẩn đoán tổng B6", "Grouping_Rules": "Quy tắc gộp nhóm",
}

def main() -> None:
    for path in TABLES.glob("*.csv"):
        df = pd.read_csv(path, encoding="utf-8-sig")
        df = df.rename(columns={c: HEADERS.get(c, c) for c in df.columns})
        df.to_csv(path, index=False, encoding="utf-8-sig")
    for path in TABLES.glob("*.xlsx"):
        book = pd.ExcelFile(path)
        frames = [(SHEETS.get(s, s)[:31], pd.read_excel(path, sheet_name=s)) for s in book.sheet_names]
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            for sheet, df in frames:
                df = df.rename(columns={c: HEADERS.get(c, c) for c in df.columns})
                df.to_excel(writer, sheet_name=sheet, index=False)
    print("Đã Việt hóa tiêu đề cột và tên sheet của các bảng trong outputs/tables.")

if __name__ == "__main__":
    main()
