"""Reproducible preprocessing for the NCKH survey dataset.

The original files under data/raw are read-only inputs. This script creates a
canonical CSV, a standardized codebook, quality checks, and B1 distribution
summaries under data/interim and data/metadata.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "data/raw/survey/DATASET_CSV.csv"
XLSX_PATH = ROOT / "data/raw/survey/KET_QUA_KHAO_SAT_THREADS.xlsx"
OUT_DATA = ROOT / "data/interim/survey_standardized.csv"
OUT_CODEBOOK = ROOT / "data/metadata/codebook_survey.csv"
OUT_QC = ROOT / "data/metadata/survey_quality_checks.csv"
OUT_DIST = ROOT / "data/metadata/survey_b1_distribution.csv"
OUT_LOG = ROOT / "data/metadata/cleaning_log.md"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main() -> None:
    raw = pd.read_csv(CSV_PATH, encoding="utf-8-sig")
    xlsx = pd.read_excel(XLSX_PATH, sheet_name="Dataset").drop(columns=["STT"])

    # Compare data values after numeric type normalization, while preserving
    # the CSV as the canonical input for this pipeline.
    if list(raw.columns) != list(xlsx.columns):
        raise ValueError("CSV and Excel Dataset columns/order do not match.")
    if raw.shape != xlsx.shape:
        raise ValueError("CSV and Excel Dataset dimensions do not match.")
    for col in raw.columns:
        a, b = raw[col], xlsx[col]
        if pd.api.types.is_numeric_dtype(a) and pd.api.types.is_numeric_dtype(b):
            equal = np.array_equal(a.to_numpy(dtype="float64"), b.to_numpy(dtype="float64"), equal_nan=True)
        else:
            equal = a.fillna("<NA>").astype(str).equals(b.fillna("<NA>").astype(str))
        if not equal:
            raise ValueError(f"CSV and Excel values differ in column {col!r}.")

    if "B1_GIO" not in raw:
        raise ValueError("Required variable B1_GIO is missing.")
    if (raw["B1_GIO"] < 0).any():
        raise ValueError("B1_GIO contains negative values; review before log transform.")

    standardized = raw.copy()
    standardized.insert(
        standardized.columns.get_loc("B1_GIO") + 1,
        "B1_GIO_log",
        np.log1p(standardized["B1_GIO"].astype(float)),
    )

    # Basic field-level quality inventory. Invalid values are checked against
    # the instrument's declared coding, not inferred from observed categories.
    expected: dict[str, set[float]] = {}
    for col in ["GT"]:
        expected[col] = {1, 2}
    expected["NAM"] = {1, 2, 3, 4, 5}
    expected["TRUONG"] = set(range(1, 12))
    expected["DOITUONG"] = {1, 2, 3}
    for col in ["B2", "B3"]:
        expected[col] = {1, 2, 3, 4, 5}
    for prefix, end in [("B4_", 6), ("NT", 7), ("AH", 7), ("DH", 5)]:
        for i in range(1, end + 1):
            expected[f"{prefix}{i}"] = {1, 2, 3, 4, 5}
    for prefix, end in [("B5_", 15), ("B6_", 7)]:
        for i in range(1, end + 1):
            expected[f"{prefix}{i}"] = {0, 1}

    quality_rows = []
    for col in raw.columns:
        s = raw[col]
        invalid = int((~s.isin(expected[col])).sum()) if col in expected else 0
        numeric = pd.to_numeric(s, errors="coerce")
        quality_rows.append({
            "variable": col,
            "dtype_in_csv": str(s.dtype),
            "n": len(s),
            "missing_n": int(s.isna().sum()),
            "distinct_n": int(s.nunique(dropna=True)),
            "minimum": numeric.min() if numeric.notna().any() else np.nan,
            "maximum": numeric.max() if numeric.notna().any() else np.nan,
            "invalid_code_n": invalid,
            "duplicate_value_note": "ID duplicates: " + str(int(raw["ID"].duplicated().sum())) if col == "ID" else "",
        })
    quality = pd.DataFrame(quality_rows)

    b1 = raw["B1_GIO"].astype(float)
    b1log = np.log1p(b1)
    distribution = pd.DataFrame([
        {"variable": "B1_GIO", "transform": "raw hours/day", "n": b1.count(),
         "mean": b1.mean(), "sd": b1.std(ddof=1), "median": b1.median(),
         "q1": b1.quantile(.25), "q3": b1.quantile(.75), "minimum": b1.min(),
         "maximum": b1.max(), "skewness": b1.skew()},
        {"variable": "B1_GIO_log", "transform": "ln(1 + B1_GIO)", "n": b1log.count(),
         "mean": b1log.mean(), "sd": b1log.std(ddof=1), "median": b1log.median(),
         "q1": b1log.quantile(.25), "q3": b1log.quantile(.75), "minimum": b1log.min(),
         "maximum": b1log.max(), "skewness": b1log.skew()},
    ])

    # Use the existing survey codebook as the source of labels and definitions.
    cb_raw = pd.read_excel(XLSX_PATH, sheet_name="Codebook")
    codebook = cb_raw.rename(columns={
        "Nhóm": "group", "Tên biến": "variable", "Nội dung câu hỏi / ý nghĩa": "question_or_meaning",
        "Loại biến": "measurement_type", "Giá trị mã hoá": "coding_values",
    }).copy()
    derived = pd.DataFrame([{
        "group": "B. Thói quen sử dụng Threads (derived)",
        "variable": "B1_GIO_log",
        "question_or_meaning": "Biến đổi log thời lượng sử dụng: ln(1 + B1_GIO), đơn vị đầu vào là giờ/ngày.",
        "measurement_type": "Continuous (derived)",
        "coding_values": "Không áp dụng; tạo bằng script 01_preprocess_survey.py.",
    }])
    codebook = pd.concat([codebook, derived], ignore_index=True)

    OUT_DATA.parent.mkdir(parents=True, exist_ok=True)
    OUT_CODEBOOK.parent.mkdir(parents=True, exist_ok=True)
    standardized.to_csv(OUT_DATA, index=False, encoding="utf-8-sig")
    codebook.to_csv(OUT_CODEBOOK, index=False, encoding="utf-8-sig")
    quality.to_csv(OUT_QC, index=False, encoding="utf-8-sig")
    distribution.to_csv(OUT_DIST, index=False, encoding="utf-8-sig")

    log = f"""# Nhật ký làm sạch dữ liệu khảo sát

## Nguồn chuẩn và đối chiếu

- Nguồn chuẩn cho pipeline: `data/raw/survey/DATASET_CSV.csv` (511 dòng × 59 biến).
- Đối chiếu với sheet `Dataset` trong `KET_QUA_KHAO_SAT_THREADS.xlsx` sau khi bỏ cột `STT`: cùng thứ tự cột, kích thước và giá trị trên toàn bộ 511 × 59 ô sau chuẩn hóa kiểu số. Khác biệt kiểu số nguyên/số thực không làm thay đổi giá trị.
- SHA-256 CSV: `{sha256(CSV_PATH)}`
- SHA-256 Excel: `{sha256(XLSX_PATH)}`
- Các tệp trong `data/raw/` chỉ được đọc, không bị sửa.

## Quy tắc lọc được báo cáo trong đặc tả nghiên cứu

Báo cáo nêu tổng 888 phiếu, loại 377 phiếu và giữ 511 phiếu theo năm tiêu chí:

1. Thời gian hoàn thành dưới 60 giây.
2. Thời lượng dùng Threads bằng 0 giờ/ngày.
3. Thời lượng dùng Threads trên 16 giờ/ngày.
4. Trả lời đối phó (straight-lining) trên thang Likert.
5. Trùng lặp MSSV.

**Hạn chế truy xuất:** repo không lưu tệp raw 888 phiếu gốc, thời gian hoàn thành, MSSV hoặc bảng quyết định loại từng dòng. Do đó, pipeline này không thể tái lập độc lập từng quyết định loại 377 phiếu; các tiêu chí trên được ghi nhận từ tài liệu nghiên cứu, không được áp dụng lại lên 511 dòng.

## Kiểm tra và biến đổi được thực hiện

- Tạo `data/interim/survey_standardized.csv` từ nguồn CSV, giữ nguyên các cột gốc và thêm `B1_GIO_log = ln(1 + B1_GIO)` ngay sau `B1_GIO`.
- Codebook chuẩn hóa được xuất ra `data/metadata/codebook_survey.csv`; các nhãn và định nghĩa lấy từ sheet `Codebook`, có bổ sung định nghĩa biến log.
- Kiểm tra thiếu, số giá trị phân biệt, miền giá trị quan sát và mã ngoài miền theo codebook tại `survey_quality_checks.csv`.
- Thống kê phân phối trước/sau log gồm n, mean, SD, median, Q1, Q3, min, max và skewness tại `survey_b1_distribution.csv`.
- Codebook ghi `B1_GIO` đã được sửa từ 15 → 1,5. Bản dữ liệu đang có giá trị lớn nhất 10 giờ/ngày; việc sửa 15 → 1,5 được ghi nhận theo codebook nhưng không thể xác minh độc lập từ raw 888 phiếu hoặc lịch sử chỉnh sửa.
- Không đảo chiều item và không cộng gộp bất kỳ item nào trong bước này.

## Kết quả kiểm tra hiện tại

- Số dòng/biến đầu vào: {raw.shape[0]} × {raw.shape[1]}.
- Số giá trị thiếu: {int(raw.isna().sum().sum())}.
- Số dòng trùng hoàn toàn: {int(raw.duplicated().sum())}.
- Số ID trùng: {int(raw['ID'].duplicated().sum())}.
- B6_TONG đối chiếu với tổng B6_1–B6_7: {int((raw[[f'B6_{i}' for i in range(1,8)]].sum(axis=1) != raw['B6_TONG']).sum())} dòng không khớp.

Chạy lại bằng: `python src/01_preprocess_survey.py`.
"""
    OUT_LOG.write_text(log, encoding="utf-8")
    print(f"Created {OUT_DATA.relative_to(ROOT)}")
    print(f"Created {OUT_CODEBOOK.relative_to(ROOT)}")
    print(f"Created {OUT_QC.relative_to(ROOT)}")
    print(f"Created {OUT_DIST.relative_to(ROOT)}")
    print(f"Created {OUT_LOG.relative_to(ROOT)}")
    print("B1 distribution:")
    print(distribution.to_string(index=False))


if __name__ == "__main__":
    main()
