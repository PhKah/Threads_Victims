# Kết quả Bước 3–5: dữ liệu khảo sát N = 511

## Phương pháp

EFA dùng ma trận tương quan Pearson cho item Likert 1–5, trích Principal Axis Factoring (PAF), xoay Promax. Số nhân tố dựa trên parallel analysis (1.000 phép hoán vị, ngưỡng phân vị 95%), đối chiếu eigenvalue > 1, scree plot và tải chéo. Đây là phân tích thăm dò trên tương quan Pearson; item Likert có tính thứ bậc nên cần diễn giải thận trọng. Không chạy CFA.

## Bước 3 — độ tin cậy và cấu trúc nhân tố

KMO tổng thể/Bartlett đều ủng hộ kiểm tra nhân tố: NT KMO=.669, Bartlett χ²(21)=799.87, p<.001; AH .661, χ²(21)=793.89, p<.001; ĐH .771, χ²(10)=1098.18, p<.001; B4 .787, χ²(15)=736.57, p<.001. MSA từng item có trong sheet `KMO_Bartlett` của Bảng 2.

- **NT: 2 nhân tố theo parallel analysis** (eigenvalue > 1 cũng là 2; phương sai chung xấp xỉ 41.1%). NT1–NT5 tải chính lên NT_F1 nhưng NT1=.330, NT2=.451, NT5=.321 khá yếu; NT3=.926, NT4=.874 cao. NT6=.701 và NT7=.492 tải lên NT_F2. NT5 có tải phụ gần ngưỡng (.281); NT6/NT7 tương quan r=.308, Spearman–Brown=.471. Do nội dung pha trộn rủi ro, kiểm chứng, thuật toán và heuristic, không nên diễn giải hai điểm NT_F1/NT_F2 thành thang ổn định. Giữ NT2 và NT7 riêng; điểm rủi ro NT1/3/4 chỉ dùng thận trọng (α=.696, ω=.767; NT1 có tải yếu).
- **AH: 2 nhân tố theo parallel analysis** (eigenvalue > 1 cho 3, nhưng eigenvalue thứ ba 1.015 thấp hơn ngưỡng PA95; phương sai chung xấp xỉ 42.9%). AH_F1 gồm AH1–AH3, tải .479–.847; α=.731, ω=.752. AH_F2 gồm AH4–AH7, tải .365–.800; α=.660, ω=.673. AH5 có communality thấp (.140), nên diễn giải chiều lợi ích/chức năng thận trọng.
- **ĐH: 1 nhân tố theo PA và eigenvalue > 1** (phương sai chung xấp xỉ 51.5%). Tải DH1–DH5 .660–.780; α=.838, ω=.841. Dù bằng chứng thống kê ủng hộ một nhân tố, nhóm item gồm ba ý nghĩa khác nhau (niềm tin nguồn chính thức, tự đánh giá hiểu quy định, nhu cầu hỗ trợ). Không mặc định dùng DH_F1 cho mọi câu hỏi. Hai cặp DH2/3 và DH4/5 có r=.696/SB=.821 và r=.710/SB=.830.
- **B4: 1 nhân tố theo PA và eigenvalue > 1** (phương sai chung xấp xỉ 37.0%); tải .544–.694, α=.775, ω=.778. Sáu động cơ vẫn khác nghĩa; ưu tiên giữ item riêng theo câu hỏi nghiên cứu, dùng B4_F1 như phân tích tổng hợp/độ nhạy.

Omega là omega total ước lượng từ PAF một nhân tố; đọc cùng bằng chứng đơn hướng. Nhóm hai item được báo Pearson r và Spearman–Brown; không tính độ tin cậy cho item đơn.

Điểm nhân tố dùng **regression factor scores** từ mô hình oblique PAF/Promax sau khi chuẩn hóa z các item; giữ điểm liên tục. Cách này dùng thông tin tải và tương quan giữa nhân tố, phù hợp hơn mean score khi số item mỗi nhân tố khác nhau và cấu trúc còn thăm dò. Tệp có 511 dòng, không thiếu điểm; đây chưa phải thang đo đã xác nhận.

## Bước 4 — thống kê mô tả

Bảng 1 có phân phối A1–A4 và B1–B7; các biến Likert/B1 có mean, SD, median, Q1, Q3, IQR. B5 và B6 có số người chọn, % trên N=511 và % tổng lượt chọn trong từng khối. Tổng lượt chọn: B5=3.296, B6=1.140; B6 tối đa 3 lựa chọn theo thiết kế.

B7: phương án 1: 187 (36.6%); phương án 5: 143 (28.0%); phương án 3: 83 (16.2%); phương án 4: 54 (10.6%); phương án 2: 44 (8.6%). Nhãn đầy đủ nằm trong sheet Bảng 1.

## Bước 5 — so sánh nhóm

Đã chạy 259 phép kiểm định theo GT, NAM, TRUONG, DOITUONG, NGUON, B2, B3, trên B1, từng mục B4, điểm EFA, các mục B5/B6 và B7. Dùng Mann–Whitney/Kruskal–Wallis cho kết quả số; Chi-square, Fisher hoặc Monte Carlo cố định biên cho bảng thưa. Effect size gồm rank-biserial r, epsilon-squared thứ hạng hoặc Cramér’s V, kèm CI95%. Bảng 3 lưu p gốc, Holm/BH theo từng biến phân nhóm và hiệu chỉnh trên toàn bộ 259 phép thử.

Sau Holm toàn cục, còn một khác biệt: **B2 × B5_6** (nội dung giải trí/meme), χ²=24.97, Monte Carlo p=.0001, p_Holm=.0259, Cramér’s V=.221, CI95% [.123,.300]. Cần xem đây là tín hiệu thăm dò: ngoài smartphone (n=485), laptop n=19, tablet n=4, desktop n=3.

Theo `NGUON` (471 phiếu qua file điểm danh, 40 ẩn danh), p chưa hiệu chỉnh nhỏ nhất là B1_GIO p=.007 và B5_10 p=.011; không kết quả nào còn ý nghĩa sau Holm trong họ NGUON (p_Holm nhỏ nhất=.258; BH nhỏ nhất=.129). Mẫu ẩn danh nhỏ; dữ liệu chưa cho bằng chứng vững về khác biệt nguồn. Nên giữ NGUON như biến kiểm soát/độ nhạy khi lập mô hình.

## Đề xuất 3 mô hình để duyệt — chưa chạy hồi quy

Mọi kết quả chỉ diễn giải là **mối liên hệ**, không phải nhân quả. Không đưa điểm tổng hợp và item cấu thành đồng thời vào cùng mô hình.

### Mô hình 1 — sử dụng Threads và đánh giá thông tin

- **Biến phụ thuộc, phân tích riêng:** NT2 (chủ động kiểm chứng); NT7 (tin theo tương tác/số đông); điểm rủi ro trung bình NT1/NT3/NT4 như kết quả phụ thăm dò. Với điểm rủi ro, chạy độ nhạy chỉ NT3/NT4 vì NT1 tải .330.
- **Biến giải thích chính:** B1_GIO_log và B4_1–B4_6 riêng từng động cơ. Mô hình độ nhạy có thể thay sáu mục B4 bằng B4_F1, không dùng đồng thời.
- **Kiểm soát:** GT, NAM, TRUONG, DOITUONG, B2, B3, NGUON. Gộp category nhỏ chỉ khi có căn cứ và ghi trước khi chạy; báo n từng mức.
- **Ước lượng:** ordinal logistic cho từng item Likert; kiểm tra proportional odds, đa cộng tuyến; báo OR, CI95%, p.

### Mô hình 2 — động cơ cập nhật xu hướng và hành vi tương tác

- **Biến phụ thuộc:** tổng hành vi chủ động B6_5+B6_6+B6_7 và tổng hành vi tiếp nhận/thụ động B6_1+B6_2+B6_3 (mỗi tổng 0–3); có thể phân tích logistic từng item để diễn giải hành vi cụ thể. Do B6 giới hạn tối đa 3 lượt chọn trên 7 mục, hai tổng có tính cạnh tranh.
- **Biến giải thích chính:** B4_2 (cập nhật tin), B4_5 (kết nối/bắt trend), AH7 (FOMO), B1_GIO_log.
- **Kiểm soát:** GT, NAM, TRUONG, DOITUONG, B2, B3, NGUON. Không thêm B4_F1 cùng các mục B4 riêng.
- **Ước lượng:** mô hình count/ordinal phù hợp kết quả 0–3; kiểm tra số 0 và quá phân tán, dùng SE vững. Nếu chạy logistic từng item, hiệu chỉnh đa kiểm định trong họ B6.

### Mô hình 3 — yếu tố liên hệ với nhu cầu định hướng

- **Biến phụ thuộc:** mean DH4 và DH5 (r=.710, SB=.830); chạy độ nhạy ordinal riêng từng item.
- **Biến giải thích chính:** DH1 riêng; DH2 và DH3 riêng hoặc thành cặp (r=.696, SB=.821); AH_F1 (AH1–3); AH_F2 (AH4–7, thận trọng do AH5 tải thấp); NT2, NT7 và điểm rủi ro NT1/3/4 (độ nhạy NT3/4). Có thể thêm B1_GIO_log và B4_2/B4_5 theo khung lý thuyết.
- **Kiểm soát:** GT, NAM, TRUONG, DOITUONG, B2, B3, NGUON. Không dùng DH_F1 làm biến giải thích vì nó chứa chính DH4/5 là kết quả.
- **Ước lượng:** hồi quy tuyến tính với SE vững cho mean DH4/5 nếu chẩn đoán phù hợp; ordinal logistic cho từng item độ nhạy.

## Tệp đầu ra

- Bảng 1: `outputs/tables/Bang_1_Survey_Sample.xlsx` và CSV chi tiết.
- Bảng 2: `outputs/tables/Bang_2_Reliability_EFA.xlsx`, CSV chi tiết; PA/scree ở `outputs/figures/`.
- Điểm nhân tố: `data/processed/survey_with_factors.csv`.
- Bảng 3: `outputs/tables/Bang_3_Group_Comparison.xlsx` và `Bang_3_Group_Descriptives.csv`.
- Script tái lập: `src/02_survey_efa_reliability.py`, `src/03_survey_descriptive.py`, `src/04_survey_group_comparison.py`.
