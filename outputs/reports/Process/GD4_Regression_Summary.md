# GĐ4 — Tóm tắt hồi quy khảo sát (N=511)

## Thiết lập

Tất cả kết quả là mối liên hệ, không phải tác động nhân quả. Mọi mô hình kiểm soát NGUON. B2 được chuyển thành `B2_smartphone` (smartphone=1, n=485; thiết bị khác=0, n=26). NAM=5 được gộp với NAM=4 thành “năm 4+”. Các khoa/trường có n<15 (mã 7, 8, 9, 10, 11; n lần lượt 5, 13, 2, 8, 1) được gộp thành “Other (<15 each)”. DOITUONG và B3 giữ nguyên vì mọi mức đều n≥15. Quy tắc nằm trong `Bang_4_Grouping_Rules.csv`.

## Mô hình 1 — dùng Threads và đánh giá thông tin

- **NT2 (ordinal logit):** không thấy liên hệ rõ với thời lượng hoặc các động cơ B4; kiểm soát NAM có một tương phản danh mục p=.035. Pseudo-R² McFadden=.028.
- **NT7 (ordinal logit):** B1_GIO_log liên hệ dương với mức NT7 (OR=1.66, CI95% [1.16, 2.37], p=.0055); B4_3 cũng dương (OR=1.25, [1.02, 1.54], p=.031). NGUON=ẩn danh liên hệ với odds NT7 cao hơn thấp hơn (OR=.46, [.23, .92], p=.029). Pseudo-R²=.040. Đây là hệ số đã kiểm soát covariates; nhóm ẩn danh chỉ có n=40.
- **Điểm rủi ro NT1/3/4 (OLS-HC3):** B4_1 liên hệ dương (B=.150, β=.200, CI95% [.049, .251], p=.0035); B4_3 liên hệ âm (B=−.085, β=−.124, [−.160, −.010], p=.0267). Kết quả độ nhạy NT3/4 có cùng chiều; xem chi tiết CSV. Diễn giải dè dặt vì NT1 tải yếu.
- Độ nhạy thay B4_1–6 bằng B4_F1 được xuất riêng; không gộp hai dạng predictor trong một mô hình.

## Mô hình 2 — động cơ và hành vi

- Hai tổng B6 được ước lượng bằng ordinal logit (0–3). Tỷ lệ zero: active 70.5%, passive 3.9%; chúng là kết quả bị chặn và có nhiều số 0 ở active, nên đây là mô hình thăm dò, không xem như count Poisson thông thường.
- **Active total:** B4_5 liên hệ dương (OR=1.31, CI95% [1.03, 1.66], p=.0257); NGUON ẩn danh cũng dương (OR=2.36, [1.09, 5.13], p=.0299). Pseudo-R²=.055.
- **Passive total:** B2_smartphone liên hệ dương (OR=3.04, [1.42, 6.54], p=.0043); có tương phản NAM và DOITUONG p<.05, cần thận trọng do mẫu nhóm. Pseudo-R²=.035.
- Logistic từng item B6 đã chạy đủ, có Holm/BH theo từng hệ số trên 7 item. B4_5 dự báo B6_7 trước hiệu chỉnh (OR=1.45, p=.0084) nhưng sau Holm p=.0587, chưa đạt .05. NGUON với B6_7 p=.022 trước hiệu chỉnh, Holm=.154. Mô hình B6_4 và B6_5 không hội tụ do separation/sparse cells; hệ số của hai item này không dùng để kết luận. Kết quả còn lại trong sheet CSV/XLSX kèm cột convergence.

## Mô hình 3 — nhu cầu định hướng

- **OLS-HC3 cho mean(DH4,DH5):** R²=.508, adjusted R²=.478, robust F=14.52, p<.001. Các liên hệ dương có ý nghĩa gồm DH1 (B=.246, β=.301, CI95% [.154,.337], p<.001), DH23 (B=.245, β=.266, [.150,.341], p<.001) và AH_F1 (B=.090, β=.110, [.015,.165], p=.018). `risk_134` cũng có liên hệ dương (B=.271, β=.250, [.155,.387], p<.001). Hệ số đầy đủ nằm trong `Bang_4_Regression_Detailed.csv`.
- Độ nhạy tách DH2/DH3 và thay risk_134 bằng risk_34 giữ độ phù hợp tương tự (R²=.515, adjusted R²=.485). Ordinal logit riêng DH4/DH5 hội tụ; pseudo-R² lần lượt .265 và .275.
- AH_F2, NT2, NT7, B1_GIO_log, B4_2/B4_5 và NGUON không có bằng chứng liên hệ riêng đủ mạnh ở ngưỡng .05 trong OLS chính. NGUON: B=.060, CI95% [−.153, .273], p=.582.

## Chẩn đoán và giới hạn

- VIF được xuất cho từng mô hình; VIF lớn nhất khoảng 8.9 ở dummy B3. Đây là mức cần theo dõi, dù không vượt ngưỡng 10 thường dùng; kiểm tra thêm ma trận tương quan/độ ổn định khi viết kết quả.
- Ordinal logit dùng proportional-odds. Brant test chưa có trong thư viện chạy; thay bằng logistic nhị phân tại từng ngưỡng và lưu khoảng biến thiên hệ số trong `Bang_4_Ordinal_Diagnostics.csv`. Đây là chẩn đoán mô tả, không phải kiểm định Brant chính thức. Các ngưỡng NT2/NT7 và B6 totals đều hội tụ; DH4 có 3/4 ngưỡng hội tụ, DH5 4/4. Diễn giải DH4 ordinal cần dè dặt.
- Cỡ mẫu NGUON ẩn danh nhỏ (n=40), B2_other n=26 và một số khoa đã gộp. Mô hình có nhiều biến phân loại so với n; p-value không hiệu chỉnh cho toàn bộ họ mô hình, nên ưu tiên effect/CI, tính nhất quán độ nhạy và thận trọng khi khẳng định.
- Dữ liệu cắt ngang, tự báo cáo; không thể suy ra hướng nhân quả. Không nên diễn giải các hệ số nhóm như tác động của thiết bị, nguồn hoặc động cơ.

## Gợi ý diễn giải Chương 2–3

Có thể viết rằng trong mẫu khảo sát, một số động cơ và nhận thức đồng biến với cách đánh giá thông tin hoặc nhu cầu hỗ trợ định hướng, sau khi điều chỉnh các biến nền. Nêu cụ thể hệ số cùng CI95%, đồng thời gọi kết quả là liên hệ. Với các kết quả B6_4/B6_5 không hội tụ, chỉ báo giới hạn ước lượng; không trích p-value để kết luận. Kết quả theo NGUON và category nhỏ nên trình bày như phân tích kiểm soát/độ nhạy.

## Tệp

- Bảng 4: `outputs/tables/Bang_4_Regression_Models.xlsx`
- CSV chi tiết: `Bang_4_Regression_Detailed.csv`, `Bang_4_Sensitivity_Detailed.csv`, `Bang_4_Ordinal_Diagnostics.csv`, `Bang_4_VIF.csv`, `Bang_4_B6_Count_Diagnostics.csv`, `Bang_4_Grouping_Rules.csv`
- Script: `src/05_survey_regression.py`
