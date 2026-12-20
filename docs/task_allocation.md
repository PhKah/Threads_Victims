# Bảng Phân công Công việc Xử lý và Phân tích Dữ liệu NCKH Threads 2026

Tài liệu phân công chi tiết cho 3 thành viên dựa trên 5 giai đoạn, 7 sản phẩm cốt lõi (Slide 9) và 8 tiêu chuẩn QA/QC (Slide 11) trong [`Ke_Hoach_Xu_Ly_Va_Phan_Tich_Du_Lieu_Threads_2026.pdf`](Ke_Hoach_Xu_Ly_Va_Phan_Tich_Du_Lieu_Threads_2026.pdf), cập nhật theo **bộ dữ liệu Crawl `v6`** và ước lượng thời lượng thực tế.

---

## 1. Thông số đầu vào & Ước lượng thời lượng

- **Dữ liệu khảo sát:** `data/raw/survey/` (`N = 511`, đã lọc từ 888 phiếu gốc).
- **Dữ liệu Crawl chính thức:** **Bộ `v6`** (`data/raw/crawl/v6/`):
  - `nckh_v6_arm1_hust.xlsx` (*Arm 1 — HUST Internal Validation*): 449 bài relevant (từ 500 bài audit) + 527 bình luận AI-coded.
  - `nckh_v6_arm2_community.xlsx` (*Arm 2 — Threads General Community Benchmark*): 538 bài relevant (từ 540 bài audit) + 517 bình luận AI-coded.
- **Công cụ phân tích:** *Chưa thống nhất* (sẽ chốt trước khi bắt đầu Nhịp 1).
- **Tổng thời lượng dự kiến (5 giai đoạn — mức tối đa):** **36 giờ** (chia đều **12 giờ/thành viên**).

---

## 2. Phân công theo 5 giai đoạn công việc

| Giai đoạn | Thời lượng | Nhiệm vụ cần thực hiện | Người phụ trách | Người phối hợp & QA chéo | Sản phẩm bàn giao | Trạng thái |
| :--- | :---: | :--- | :--- | :--- | :--- | :--- |
| **GĐ 1. Tiền xử lý & chuẩn hóa** | **4 giờ** | Rà soát dữ liệu thiếu/ngoại lai khảo sát (`N = 511`), biến đổi `B1_GIO` theo $\ln(1+X)$, rà soát mệnh đề Likert khác chiều, ghi nhật ký làm sạch (`cleaning_log.md`); rà soát cấu trúc và khử trùng chéo giữa 2 nhánh `v6` (`Arm 1` & `Arm 2`). | **Vũ Hải Thảo** *(khảo sát: 3 giờ)* | Nguyễn Văn Sơn *(rà soát & chuẩn hóa `v6`: 1 giờ)* | Bộ khảo sát sạch (`data/interim/`), bộ `v6` chuẩn hóa, `cleaning_log.md` | Chưa bắt đầu |
| **GĐ 2. Kiểm định thang đo & EFA** | **5 giờ** | Tính Cronbach's Alpha & McDonald's Omega; chạy EFA (PAF + Promax) tách tiểu nhân tố `NT_Risk`, `NT_Verify`, `AH_Neg`, `AH_Pos`; xuất bộ điểm nhân tố thống nhất *(không dùng CFA, chỉ tham khảo)*. | **Vũ Hải Thảo** *(5 giờ)* | Phạm Nam Khánh *(QA chéo)* | **Bảng 2** & `survey_with_factors.csv` (`data/processed/`) | Chưa bắt đầu |
| **GĐ 3. Phân tích thống kê khảo sát** | **8 giờ** | Thống kê mô tả (`B1–B7`, 15 chủ đề `B5`), kiểm định khác biệt nhóm phi tham số (`GT`, `NAM`, `TRUONG`, `DOITUONG`, `NGUON`), tương quan Spearman và 3 mô hình hồi quy/PLS-SEM (Bài 1, Bài 3, Bài 4). | **Phạm Nam Khánh** *(8 giờ)* | Vũ Hải Thảo *(QA chéo)* | **Bảng 1 (khảo sát)**, **Bảng 3**, **Bảng 4** | Chưa bắt đầu |
| **GĐ 4. Kiểm định dữ liệu Crawl `v6` & AI** | **12 giờ** | Rút mẫu phân tầng 40 bài mù chấm độc lập 2 người tính Cohen's Kappa ($\ge 0.75$) & Krippendorff's Alpha; kiểm định khuếch đại thuật toán (`media_type`, `ai_elm_route`, `ai_sentiment`, so sánh `Arm 1` vs `Arm 2`, tận dụng `view_count`/dual-weight và dữ liệu bình luận); kiểm định rủi ro giải mã kép từ lóng & Ordinal Logistic Regression. | **Nguyễn Văn Sơn** *(10 giờ)* | **Vũ Hải Thảo** *(Coder A chấm mù 40 bài & QA Bảng 5: 2 giờ)* | **Bảng 1 (crawl `v6`)**, **Bảng 5**, **Báo cáo Kappa** | Chưa bắt đầu |
| **GĐ 5. Đối chiếu, trực quan hóa & tổng hợp** | **7 giờ** | Đối chiếu tam giác 15 chủ đề `B5` (Survey `N = 511` vs Crawl `v6` `Arm 1`/`Arm 2`, unweighted & view-weighted, Spearman $\rho$, *Perception–Reality Gap*); khai thác case điển hình HUST; vẽ **Hình 1** & **Hình 2**; rà soát đồng nhất toàn bộ 7/7 sản phẩm (QA 06) và đóng gói mã nguồn (QA 08). | **Phạm Nam Khánh** *(đối chiếu B5, Hình 1 & tổng QA 06: 4 giờ)* | **Vũ Hải Thảo** *(vẽ & QA Hình 2: 2 giờ)*; **Nguyễn Văn Sơn** *(xuất số liệu `v6` & case HUST: 1 giờ)* | **Hình 1**, **Hình 2** & Hồ sơ số liệu bài báo | Chưa bắt đầu |

---

## 3. Lộ trình triển khai song song theo 3 nhịp

1. **Nhịp 1 — Khởi động song song (`22/12/2026 – 26/12/2026`):**
   - **Vũ Hải Thảo:** Thực hiện GĐ 1 (khảo sát `N = 511`, `B1_GIO` log) và GĐ 2 (Alpha/Omega, EFA) → chốt **Bảng 2** và `survey_with_factors.csv`.
   - **Phạm Nam Khánh:** Chạy trước phần GĐ 3 không phụ thuộc EFA — thống kê mô tả (`B1–B7`, 15 chủ đề `B5`), lập **Bảng 1 (khảo sát)** và so sánh nhóm trên các biến gốc.
   - **Nguyễn Văn Sơn:** Kiểm tra cấu trúc & khử trùng bộ `v6` (`Arm 1` & `Arm 2`), lập **Bảng 1 (crawl `v6`)**, rút mẫu phân tầng 40 bài mù gửi **Vũ Hải Thảo**. Cả **Vũ Hải Thảo** và **Nguyễn Văn Sơn** chấm độc lập 40 bài.

2. **Nhịp 2 — Phân tích & kiểm định chuyên sâu (`26/12/2026 – 30/12/2026`):**
   - **Vũ Hải Thảo:** Bàn giao `survey_with_factors.csv` cho **Phạm Nam Khánh** và file chấm mù 40 bài cho **Nguyễn Văn Sơn**.
   - **Phạm Nam Khánh:** Hoàn thiện **Bảng 3** (bổ sung tiểu nhân tố EFA), chạy tương quan Spearman và 3 mô hình dự báo → chốt **Bảng 4**.
   - **Nguyễn Văn Sơn:** Tính Cohen's Kappa & Krippendorff's Alpha → xuất **Báo cáo Kappa**; chạy kiểm định khuếch đại thuật toán (kèm so sánh `Arm 1` vs `Arm 2` và phân tích bình luận) & Ordinal Logistic Regression → chốt **Bảng 5**; trích xuất case điển hình HUST.

3. **Nhịp 3 — Đối chiếu tam giác, trực quan hóa & Nghiệm thu (`29/12/2026 – 02/01/2027`):**
   - **Phạm Nam Khánh** ghép tỷ lệ 15 chủ đề `B5` (khảo sát) với bảng `B5_Dual_Weighted` (`v6` từ **Nguyễn Văn Sơn**), tính Spearman $\rho$ (*Perception–Reality Gap*) và vẽ **Hình 1**.
   - **Vũ Hải Thảo** phối hợp **Nguyễn Văn Sơn** xuất **Hình 2** (Boxplot rủi ro nhận thức & tỷ lệ tranh cãi theo giải mã kép từ lóng) và QA chéo **Bảng 5**.
   - **Cả 3 thành viên** (**Phạm Nam Khánh** chủ trì QA 06): Đối chiếu chéo số liệu 7/7 sản phẩm (**Bảng 1–5**, **Hình 1–2**), kiểm tra đủ cỡ mẫu, trị số thống kê, p-value, effect size (QA 04) và lưu mã nguồn vào `src/` (QA 08).

---

## 4. Hạng mục cần chốt trước khi chạy Nhịp 1

- [x] **Phiên bản dữ liệu Crawl:** Chốt dùng **bộ `v6`** (`data/raw/crawl/v6/nckh_v6_arm1_hust.xlsx` và `nckh_v6_arm2_community.xlsx`).
- [ ] **Công cụ/ngôn ngữ phân tích:** *Chưa thống nhất* — cần chốt stack dùng chung (ví dụ: Python, R, SPSS/SmartPLS) để bảo đảm khả năng kiểm tra chéo và tái lập (QA 08).
- [x] **Mốc thời gian (deadline):** Khởi đầu từ Thứ 3 `22/12/2026` (`[GĐ1-01]`, `[GĐ1-02]`) đến hoàn tất nghiệm thu QA Thứ 7 `02/01/2027` (`[GĐ5-03]`, quy ước task $\le 2.5$ giờ = 1 ngày, $> 2.5$ giờ = 2 ngày); chi tiết từng issue xem tại [`github_issues.md`](github_issues.md).
