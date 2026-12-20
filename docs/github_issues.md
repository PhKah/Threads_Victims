# Danh sách GitHub Issues theo 5 Giai đoạn (NCKH Threads 2026)

Bộ **13 GitHub Issues** được tách trực tiếp từ [`task_allocation.md`](task_allocation.md) (bộ dữ liệu Crawl `v6`, tổng thời lượng mức tối đa **36 giờ**, chia đều **12 giờ/thành viên**). Mỗi issue có sẵn đầy đủ 5 trường bắt buộc để sao chép hoặc tạo hàng loạt trên GitHub.

> **Gợi ý nhãn (Labels) trên GitHub:** `stage-1`, `stage-2`, `stage-3`, `stage-4`, `stage-5`, `survey`, `crawl-v6`, `qa-qc`, `deliverable`.

---

## Tổng quan tiến độ & phân bổ (13 Issues — 36 giờ)

| Issue ID | Tiêu đề ngắn | Giai đoạn | Phụ trách chính | Phối hợp / QA | Thời lượng | Deadline |
| :--- | :--- | :---: | :--- | :--- | :---: | :---: |
| `[GĐ1-01]` | Chuẩn hóa dữ liệu khảo sát (`N = 511`) & lập nhật ký | GĐ 1 | Vũ Hải Thảo | — | 3 giờ | 22/12/2026 (T3) |
| `[GĐ1-02]` | Rà soát, khử trùng & chuẩn hóa bộ Crawl `v6` | GĐ 1 | Nguyễn Văn Sơn | — | 1 giờ | 22/12/2026 (T3) |
| `[GĐ2-01]` | Kiểm định độ tin cậy nội tại (Alpha & Omega) | GĐ 2 | Vũ Hải Thảo | Phạm Nam Khánh | 2 giờ | 23/12/2026 (T4) |
| `[GĐ2-02]` | Chạy EFA (PAF + Promax), xuất điểm nhân tố & Bảng 2 | GĐ 2 | Vũ Hải Thảo | Phạm Nam Khánh | 3 giờ | 25/12/2026 (T6) |
| `[GĐ3-01]` | Thống kê mô tả thực trạng & Bảng 1 (khảo sát) | GĐ 3 | Phạm Nam Khánh | Vũ Hải Thảo | 2 giờ | 23/12/2026 (T4) |
| `[GĐ3-02]` | Kiểm định so sánh khác biệt nhóm (Bảng 3) | GĐ 3 | Phạm Nam Khánh | Vũ Hải Thảo | 2.5 giờ | 26/12/2026 (T7) |
| `[GĐ3-03]` | Ma trận tương quan & 3 mô hình dự báo (Bảng 4) | GĐ 3 | Phạm Nam Khánh | Vũ Hải Thảo | 3.5 giờ | 28/12/2026 (T2) |
| `[GĐ4-01]` | Thẩm định nhãn AI — Inter-Coder Reliability (40 bài) | GĐ 4 | Nguyễn Văn Sơn | Vũ Hải Thảo (Coder A) | 3.5 giờ | 26/12/2026 (T7) |
| `[GĐ4-02]` | Cơ cấu mẫu `v6` & kiểm định khuếch đại thuật toán (Bảng 5) | GĐ 4 | Nguyễn Văn Sơn | Vũ Hải Thảo | 5 giờ | 28/12/2026 (T2) |
| `[GĐ4-03]` | Phân tích giải mã kép từ lóng, bình luận & Ordinal Logistic | GĐ 4 | Nguyễn Văn Sơn | — | 3.5 giờ | 30/12/2026 (T4) |
| `[GĐ5-01]` | Đối chiếu tam giác 15 chủ đề `B5` & vẽ Hình 1 | GĐ 5 | Phạm Nam Khánh | Nguyễn Văn Sơn | 2.5 giờ | 29/12/2026 (T3) |
| `[GĐ5-02]` | Khai thác case điển hình HUST & vẽ Hình 2 | GĐ 5 | Vũ Hải Thảo | Nguyễn Văn Sơn | 2.5 giờ | 31/12/2026 (T5) |
| `[GĐ5-03]` | Rà soát đồng nhất 7/7 sản phẩm theo 8 chuẩn QA/QC | GĐ 5 | Phạm Nam Khánh | Thảo & Sơn | 2 giờ | 02/01/2027 (T7) |

---

## Giai đoạn 1: Tiền xử lý & Chuẩn hóa (Tổng: 4 giờ)

### `[GĐ1-01]` Kiểm tra chất lượng, chuẩn hóa dữ liệu khảo sát (`N = 511`) và lập nhật ký làm sạch

- **Người phụ trách:** Vũ Hải Thảo *(3 giờ)*
- **Deadline:** Thứ 3, 22/12/2026 *(Nhịp 1)*
- **Điều kiện tiên quyết:**
  - Có sẵn dữ liệu gốc tại `data/raw/survey/KET_QUA_KHAO_SAT_THREADS.xlsx` và `data/raw/survey/DATASET_CSV.csv`.
  - Nhóm đã chốt công cụ/ngôn ngữ phân tích chung.
- **Tiêu chí chấp nhận:**
  - [ ] Không chỉnh sửa thủ công tập tin trong `data/raw/` (QA 02).
  - [ ] Kiểm tra đầy đủ giá trị thiếu, giá trị ngoại lai và kiểu dữ liệu cho toàn bộ biến (`N = 511`).
  - [ ] Tạo biến chuyển đổi `B1_GIO_log = ln(1 + B1_GIO)` và kiểm chứng phân phối trước/sau biến đổi.
  - [ ] Đánh dấu rõ các mệnh đề Likert khác chiều trong nhóm `NT` (`NT2` vs `NT7`) và `AH` (`AH1–3,7` vs `AH4–6`); không cộng gộp thô thành một điểm duy nhất.
  - [ ] Trích xuất hoàn chỉnh `codebook_survey.csv` và ghi rõ nhật ký lọc 888 → 511 phiếu vào `cleaning_log.md` (QA 01).
  - [ ] Script chạy lại ra đúng kết quả (QA 08).
- **Sản phẩm bàn giao:**
  - `data/interim/survey_standardized.csv`
  - `data/metadata/codebook_survey.csv`
  - `data/metadata/cleaning_log.md`
  - `src/01_preprocess_survey.*`

---

### `[GĐ1-02]` Kiểm tra cấu trúc, khử trùng chéo và chuẩn hóa bộ dữ liệu Crawl `v6` (`Arm 1` & `Arm 2`)

- **Người phụ trách:** Nguyễn Văn Sơn *(1 giờ)*
- **Deadline:** Thứ 3, 22/12/2026 *(Nhịp 1)*
- **Điều kiện tiên quyết:**
  - Có sẵn dữ liệu gốc tại `data/raw/crawl/v6/nckh_v6_arm1_hust.xlsx` và `data/raw/crawl/v6/nckh_v6_arm2_community.xlsx`.
  - Nhóm đã chốt công cụ/ngôn ngữ phân tích chung.
- **Tiêu chí chấp nhận:**
  - [ ] Không chỉnh sửa thủ công tập tin trong `data/raw/` (QA 02).
  - [ ] Kiểm tra trùng lặp `post_id` nội bộ từng file và trùng chéo giữa `Arm 1` (449 bài) với `Arm 2` (538 bài), cùng tập bình luận `Unique_Comments_Coded` (527 + 517 bình luận); ghi rõ quy tắc xử lý trùng vào `cleaning_log.md`.
  - [ ] Xác minh độ phủ và định dạng các trường trọng yếu (`view_count`, `media_type`, `ai_b5_category`, `ai_elm_route`, `ai_sentiment`, `ai_awareness_risk_level`, `ai_double_decoding_slang`, `ai_cognitive_mechanisms`, `ai_credibility_flag`).
  - [ ] Hoàn thiện tài liệu mô tả 63 cột bài đăng và 33 cột bình luận trong `schema_crawl.md` (QA 01).
- **Sản phẩm bàn giao:**
  - `data/interim/crawl_v6_posts_clean.csv`
  - `data/interim/crawl_v6_comments_clean.csv`
  - `data/metadata/schema_crawl.md`
  - `src/01_preprocess_crawl.*`

---

## Giai đoạn 2: Kiểm định Độ tin cậy Thang đo & EFA (Tổng: 5 giờ)

### `[GĐ2-01]` Đánh giá độ tin cậy nội tại thang đo (Cronbach's Alpha & McDonald's Omega)

- **Người phụ trách:** Vũ Hải Thảo *(2 giờ)* — *QA chéo: Phạm Nam Khánh*
- **Deadline:** Thứ 4, 23/12/2026 *(Nhịp 1 — 1 ngày)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ1-01]` (`data/interim/survey_standardized.csv`).
- **Tiêu chí chấp nhận:**
  - [ ] Tính đầy đủ Cronbach's Alpha ($\alpha$), McDonald's Omega ($\omega$) và `Corrected Item-Total Correlation` cho 4 khối thang đo: `B4`, `NT`, `AH`, `DH`.
  - [ ] Đối chiếu chuẩn đánh giá: $\alpha \ge 0.70$ (tốt), $\alpha \ge 0.60$ (chấp nhận khám phá), tương quan biến–tổng $\ge 0.30$; chỉ rõ hành vi của các biến nhiễu/khác chiều (như `NT7`, `AH4–6`).
  - [ ] Lưu bảng kết quả thống kê gốc kèm phần diễn giải ngắn gọn (QA 03, 04).
- **Sản phẩm bàn giao:**
  - `outputs/reports/gd2_reliability_raw.*`
  - `src/02_reliability.*`

---

### `[GĐ2-02]` Chạy EFA (PAF + Promax), tách tiểu nhân tố, xuất bộ điểm nhân tố và hoàn thiện Bảng 2

- **Người phụ trách:** Vũ Hải Thảo *(3 giờ)* — *QA chéo: Phạm Nam Khánh*
- **Deadline:** Thứ 6, 25/12/2026 *(Nhịp 1 — 2 ngày)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ2-01]`.
- **Tiêu chí chấp nhận:**
  - [ ] Chạy EFA bằng phương pháp trích **Principal Axis Factoring (PAF)** kết hợp xoay **Promax** *(không sử dụng CFA theo quy định tài liệu phương pháp)*.
  - [ ] Kiểm tra và báo cáo đủ: $\text{KMO} \ge 0.60$, kiểm định Bartlett ($p < 0.05$), Eigenvalue $> 1.0$, tổng phương sai trích $\ge 50\%$, Factor Loading $\ge 0.50$.
  - [ ] Tách và xác lập rõ cấu trúc tiểu nhân tố `NT_Risk`, `NT_Verify`, `AH_Neg`, `AH_Pos` cùng `B4`, `DH`; ghi lý do loại biến (nếu có) vào `cleaning_log.md`.
  - [ ] Xuất bộ điểm nhân tố thống nhất (`survey_with_factors.csv`, đủ 511 dòng, không `NaN`).
  - [ ] Hoàn thiện **Bảng 2** chuẩn xuất bản và được Phạm Nam Khánh xác nhận QA chéo (QA 03, 04, 06).
- **Sản phẩm bàn giao:**
  - `data/processed/survey_with_factors.csv`
  - `outputs/tables/Bang_2_Reliability_EFA.*`
  - `src/02_efa_factors.*`

---

## Giai đoạn 3: Phân tích Định lượng Khảo sát `N = 511` (Tổng: 8 giờ)

### `[GĐ3-01]` Thống kê mô tả thực trạng sử dụng Threads và lập Bảng 1 (phần khảo sát)

- **Người phụ trách:** Phạm Nam Khánh *(2 giờ)* — *QA chéo: Vũ Hải Thảo*
- **Deadline:** Thứ 4, 23/12/2026 *(Nhịp 1 — 1 ngày, chạy song song không cần chờ GĐ 2)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ1-01]` (hoặc chạy trước trên dữ liệu gốc đã làm sạch `data/raw/survey/`).
- **Tiêu chí chấp nhận:**
  - [ ] Báo cáo đầy đủ Mean, SD, Median, IQR và Multiple Response Frequency cho nhân khẩu học (`GT`, `NAM`, `TRUONG`, `DOITUONG`, `NGUON`), thời lượng (`B1_GIO`), thiết bị (`B2`), khung giờ (`B3`), 15 chủ đề (`B5_1–B5_15`), phản xạ tương tác (`B6_1–B6_7`), phản ứng từ lóng (`B7`).
  - [ ] Xuất bảng tỷ lệ 15 chủ đề `B5` (`survey_b5_rates.csv`) chuẩn hóa mã khớp với `ai_b5_category` để phục vụ GĐ 5.
  - [ ] Mọi phân phối khớp chính xác tổng `N = 511` và có script tái lập (QA 04, 08).
- **Sản phẩm bàn giao:**
  - `outputs/tables/Bang_1_Survey_Sample.*`
  - `data/interim/survey_b5_rates.csv`
  - `src/03_survey_descriptive.*`

---

### `[GĐ3-02]` Kiểm định so sánh khác biệt giữa các nhóm sinh viên (Bảng 3)

- **Người phụ trách:** Phạm Nam Khánh *(2.5 giờ)* — *QA chéo: Vũ Hải Thảo*
- **Deadline:** Thứ 7, 26/12/2026 *(Nhịp 2 — 1 ngày)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ2-02]` (`data/processed/survey_with_factors.csv`).
- **Tiêu chí chấp nhận:**
  - [ ] Chạy kiểm định phi tham số phù hợp (Mann-Whitney U, Kruskal-Wallis H kèm hậu kiểm Dunn's test, Chi-square $\chi^2$) theo 5 biến phân nhóm: `GT`, `NAM`, `TRUONG`, `DOITUONG` và `NGUON` (kiểm soát sai lệch giữa nguồn có MSSV và ẩn danh).
  - [ ] So sánh cả biến hành vi gốc (`B1_GIO`, `B5`, `B6`, `B7`) và các tiểu nhân tố chốt sau EFA (`NT_Risk`, `NT_Verify`, `AH_Neg`, `AH_Pos`, `DH`).
  - [ ] Báo cáo đủ cỡ mẫu $n$, trị số thống kê, $p$-value ($p < 0.05$) và kích thước ảnh hưởng ($r$ hoặc $\eta^2$) kèm bảng gốc & diễn giải (QA 03, 04).
- **Sản phẩm bàn giao:**
  - `outputs/tables/Bang_3_Group_Comparison.*`
  - `outputs/reports/gd3_group_tests_raw.*`
  - `src/03_group_comparison.*`

---

### `[GĐ3-03]` Phân tích tương quan và ước lượng 3 mô hình dự báo (Bảng 4)

- **Người phụ trách:** Phạm Nam Khánh *(3.5 giờ)* — *QA chéo: Vũ Hải Thảo*
- **Deadline:** Thứ 2, 28/12/2026 *(Nhịp 2 — 2 ngày)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ2-02]` (`data/processed/survey_with_factors.csv`).
- **Tiêu chí chấp nhận:**
  - [ ] Tính ma trận tương quan Spearman ($\rho$), Point-Biserial và Phi ($\phi$) cho 3 cụm quan hệ: (a) Động cơ (`B4`) – Thời lượng (`B1_GIO`); (b) Tiếp xúc tin độc hại/bóc phốt (`B5_2`, `B5_13`, `B5_14`) – Áp lực/Xao nhãng (`AH1–AH3`); (c) Nhận thức thuật toán (`NT5`, `NT6`) – Kiểm chứng (`NT2`) & tin theo số đông (`NT7`).
  - [ ] Ước lượng đầy đủ 3 mô hình (OLS / Hierarchical Regression / PLS-SEM / Ordinal Logistic theo biến mục tiêu):
    - **Mô hình 1 (Bài 3):** Tác động mức độ sử dụng (`B1_GIO_log`, `B4`) → đánh giá thông tin (`NT2`, `NT7`), xét vai trò điều tiết của nhận thức thuật toán (`NT5`, `NT6`).
    - **Mô hình 2 (Bài 4):** Tác động nhu cầu cập nhật xu hướng (`B4_2`, `B4_5`, `AH7`) → hành vi tương tác chủ động (`B6_5–B6_7`) và thụ động (`B6_1–B6_3`).
    - **Mô hình 3 (Bài 1):** Các nhân tố dự báo nhu cầu định hướng (`DH1–DH5`) và mức độ nắm vững quy chế, pháp luật (`DH2`, `DH3`).
  - [ ] Kiểm tra giả định mô hình (đa cộng tuyến VIF, phân phối phần dư), báo cáo đủ $N$, hệ số, $R^2$, $p$-value, effect size; diễn giải thận trọng không khẳng định nhân quả từ dữ liệu cắt ngang (QA 03, 04, 07).
- **Sản phẩm bàn giao:**
  - `outputs/tables/Bang_4_Correlation_Models.*`
  - `outputs/reports/gd3_models_raw.*`
  - `src/03_correlation_models.*`

---

## Giai đoạn 4: Kiểm định Dữ liệu Crawl `v6` & AI Audit (Tổng: 12 giờ)

### `[GĐ4-01]` Thẩm định độ tin cậy gán nhãn AI — Inter-Coder Reliability (mẫu phân tầng 40 bài)

- **Người phụ trách:** Nguyễn Văn Sơn *(2 giờ — rút mẫu, Coder B, tính chỉ số)* & Vũ Hải Thảo *(1.5 giờ — Coder A chấm mù độc lập)* — **Tổng: 3.5 giờ**
- **Deadline:** Thứ 7, 26/12/2026 *(Nhịp 1 — Sơn chuẩn bị mẫu & chấm trước 23–25/12; Thảo chấm 1.5h & chốt Kappa ngày 26/12)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ1-02]` (`data/interim/crawl_v6_posts_clean.csv`).
- **Tiêu chí chấp nhận:**
  - [ ] Rút ngẫu nhiên phân tầng 40 bài từ bộ `v6` (đại diện cả `Arm 1` & `Arm 2`), ẩn hoàn toàn toàn bộ cột nhãn AI trước khi gửi chấm.
  - [ ] Vũ Hải Thảo (Coder A) và Nguyễn Văn Sơn (Coder B) mã hóa độc lập theo cùng bộ tiêu chí cho 3 biến: `ai_b5_category`, `ai_sentiment`, `ai_awareness_risk_level`.
  - [ ] Tính đủ **Cohen's Kappa ($\kappa$)** và **Krippendorff's Alpha** cho cả cặp Người–Người và Người–AI; đối chiếu ngưỡng tham chiếu $\kappa \ge 0.75$ và ghi rõ phân tích sai lệch cho các ca bất đồng (QA 05).
- **Sản phẩm bàn giao:**
  - `data/interim/icr_audit/sample_40_blind.xlsx`
  - `data/interim/icr_audit/icr_codings_merged.csv`
  - `outputs/reports/Bao_Cao_Kappa.*`
  - `src/04_icr_kappa.*`

---

### `[GĐ4-02]` Thống kê cơ cấu mẫu `v6` và kiểm định giả thuyết khuếch đại thuật toán (Bảng 1 crawl & Bảng 5)

- **Người phụ trách:** Nguyễn Văn Sơn *(4.5 giờ)* — *QA chéo: Vũ Hải Thảo (0.5 giờ)* — **Tổng: 5 giờ**
- **Deadline:** Thứ 2, 28/12/2026 *(Nhịp 2 — 2 ngày)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ1-02]` và `[GĐ4-01]`.
- **Tiêu chí chấp nhận:**
  - [ ] Lập **Bảng 1 (phần crawl `v6`)** trình bày cơ cấu mẫu `Arm 1` (449 bài + 527 bình luận) và `Arm 2` (538 bài + 517 bình luận), độ phủ `view_count`, phân tầng chủ đề và thời gian.
  - [ ] Chạy Kruskal-Wallis H (kèm hậu kiểm Dunn) và Mann-Whitney U so sánh `weighted_virality_score`, `velocity_per_hour`, `controversy_ratio` (cùng `view_count` & `engagement_rate_per_view` của `v6`) theo 3 chiều: `media_type`, `ai_elm_route`, `ai_sentiment`; thực hiện đối chứng giữa `Arm 1` (HUST) và `Arm 2` (Community).
  - [ ] Báo cáo đủ $n$, Median, IQR, trị số thống kê, $p$-value, effect size; được Vũ Hải Thảo QA chéo (QA 03, 04).
- **Sản phẩm bàn giao:**
  - `outputs/tables/Bang_1_Crawl_v6_Sample.*`
  - `outputs/tables/Bang_5_Algorithmic_Amplification.*`
  - `outputs/reports/gd4_amplification_raw.*`
  - `src/04_algorithmic_amplification.*`

---

### `[GĐ4-03]` Phân tích cơ chế giải mã kép từ lóng, bình luận `v6` và mô hình dự báo rủi ro (Ordinal Logistic)

- **Người phụ trách:** Nguyễn Văn Sơn *(3.5 giờ)*
- **Deadline:** Thứ 4, 30/12/2026 *(Nhịp 2 — 2 ngày)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ1-02]` và `[GĐ4-01]`.
- **Tiêu chí chấp nhận:**
  - [ ] Kiểm định Mann-Whitney U và Chi-square so sánh `ai_awareness_risk_level` (tập trung tỷ lệ mức rủi ro 3–5) và `controversy_ratio` giữa nhóm có/không có `ai_double_decoding_slang` trên bài đăng (`Arm 1`, `Arm 2`) và bình luận (`Unique_Comments_Coded`).
  - [ ] Ước lượng mô hình **Ordinal Logistic Regression** dự báo `ai_awareness_risk_level` từ các cơ chế nhận thức (`ai_cognitive_mechanisms`: *Emotional Contagion*, *Social Proof / Bandwagon*, *FOMO / Comparison*, *Algorithmic Closeness*) và `ai_credibility_flag`.
  - [ ] Kiểm tra giả định proportional odds, báo cáo Odds Ratio, khoảng tin cậy 95%, $p$-value và xuất tệp dữ liệu chuẩn hóa phục vụ vẽ Hình 2 (QA 03, 04, 07).
- **Sản phẩm bàn giao:**
  - `data/processed/crawl_v6_analysis_ready.csv`
  - `outputs/reports/gd4_slang_risk_ordinal_logistic.*`
  - `src/04_slang_risk_model.*`

---

## Giai đoạn 5: Đối chiếu Tam giác, Trực quan hóa & Tổng hợp QA (Tổng: 7 giờ)

### `[GĐ5-01]` Đối chiếu tam giác 15 chủ đề `B5` (Perception–Reality Gap) và vẽ Hình 1

- **Người phụ trách:** Phạm Nam Khánh *(2 giờ)* — *Phối hợp: Nguyễn Văn Sơn (0.5 giờ xuất số liệu `B5_Dual_Weighted` từ `v6`)* — **Tổng: 2.5 giờ**
- **Deadline:** Thứ 3, 29/12/2026 *(Nhịp 3 — 1 ngày)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ3-01]` (`data/interim/survey_b5_rates.csv`) và `[GĐ4-02]`.
- **Tiêu chí chấp nhận:**
  - [ ] Ghép chính xác 15 nhóm chủ đề `B5` giữa tỷ lệ tự báo cáo khảo sát (`N = 511`) và tỷ lệ thực địa `v6` (`Arm 1` & `Arm 2`, đối chiếu cả *unweighted* và *view-weighted*).
  - [ ] Tính hệ số tương quan hạng Spearman ($\rho$) và lượng hóa *Perception–Reality Gap*, xác định rõ các chủ đề có tần suất xuất hiện thấp nhưng tạo ấn tượng mạnh do chỉ số tranh cãi cao.
  - [ ] Xuất **Hình 1** (Paired Bar hoặc Lollipop Chart) định dạng chuẩn xuất bản ($\ge 300\text{ DPI}$, PNG/SVG), nhãn tiếng Việt rõ ràng, số liệu khớp 100% bảng gốc (QA 06).
- **Sản phẩm bàn giao:**
  - `data/processed/triangulation_b5_15topics.csv`
  - `outputs/figures/Hinh_1_B5_Triangulation.*`
  - `src/05_triangulation_fig1.*`

---

### `[GĐ5-02]` Khai thác case điển hình HUST và vẽ Hình 2 (Boxplot Rủi ro & Tranh cãi)

- **Người phụ trách:** Vũ Hải Thảo *(2 giờ — vẽ & QA Hình 2)* & Nguyễn Văn Sơn *(0.5 giờ — trích xuất case điển hình HUST từ `Arm 1`)* — **Tổng: 2.5 giờ**
- **Deadline:** Thứ 5, 31/12/2026 *(Nhịp 3 — 1 ngày)*
- **Điều kiện tiên quyết:**
  - Hoàn thành `[GĐ4-03]` (`data/processed/crawl_v6_analysis_ready.csv`).
- **Tiêu chí chấp nhận:**
  - [ ] Tuyển chọn và hệ thống hóa bộ tình huống điển hình (*Case Evidence*) liên quan trực tiếp HUST trong `Arm 1` thông qua `ai_key_narratives`, `ai_slang_examples` và bình luận tiêu biểu (phục vụ Chương 2 & đề xuất giải pháp Chương 3).
  - [ ] Vẽ **Hình 2** (Boxplot phân bố `ai_awareness_risk_level` và `controversy_ratio` theo cơ chế giải mã kép từ lóng, hiển thị rõ cỡ mẫu $n$ và mức ý nghĩa kiểm định $p$-value).
  - [ ] Xuất hình đạt chuẩn xuất bản ($\ge 300\text{ DPI}$), số liệu khớp tuyệt đối với báo cáo `[GĐ4-03]` (QA 06).
- **Sản phẩm bàn giao:**
  - `outputs/reports/Case_Evidence_HUST.md`
  - `outputs/figures/Hinh_2_Slang_Risk_Boxplot.*`
  - `src/05_fig2_boxplot.*`

---

### `[GĐ5-03]` Rà soát đồng nhất 7/7 sản phẩm theo 8 tiêu chuẩn QA/QC và đóng gói hồ sơ công bố

- **Người phụ trách:** Phạm Nam Khánh *(2 giờ)* — *Phối hợp: Vũ Hải Thảo & Nguyễn Văn Sơn*
- **Deadline:** Thứ 7, 02/01/2027 *(Nhịp 3 — 1 ngày làm việc, tránh nghỉ Tết Dương lịch 01/01)*
- **Điều kiện tiên quyết:**
  - Hoàn thành toàn bộ các issue từ `[GĐ1-01]` đến `[GĐ5-02]`.
- **Tiêu chí chấp nhận:**
  - [ ] Hợp nhất **Bảng 1** hoàn chỉnh (Khảo sát `N = 511` + Crawl `v6`) và chuẩn hóa định dạng đồng nhất cho đủ **5 Bảng + 2 Hình**.
  - [ ] Kiểm tra chéo số liệu khớp tuyệt đối giữa bảng, hình vẽ, báo cáo gốc và phần diễn giải (QA 06).
  - [ ] Xác nhận vượt qua đầy đủ **8/8 tiêu chuẩn QA/QC** (Slide 11): (01) có nhật ký làm sạch, (02) nguyên vẹn `data/raw/`, (03) có bảng gốc + diễn giải, (04) đủ $N/n$/stat/$p$/effect size, (05) có báo cáo Kappa, (06) đồng nhất bảng–hình–chữ, (07) không suy luận nhân quả sai, (08) toàn bộ script trong `src/` chạy tái lập được.
- **Sản phẩm bàn giao:**
  - Bộ 5 Bảng hoàn chỉnh trong `outputs/tables/` (`Bang_1` – `Bang_5`)
  - Bộ 2 Hình hoàn chỉnh trong `outputs/figures/` (`Hinh_1` – `Hinh_2`)
  - `outputs/reports/QA_Checklist_Signoff.md`
  - Bộ mã nguồn tái lập hoàn chỉnh trong `src/`
