# Nhật ký làm sạch dữ liệu khảo sát

## Nguồn chuẩn và đối chiếu

- Nguồn chuẩn cho pipeline: `data/raw/survey/DATASET_CSV.csv` (511 dòng × 59 biến).
- Đối chiếu với sheet `Dataset` trong `KET_QUA_KHAO_SAT_THREADS.xlsx` sau khi bỏ cột `STT`: cùng thứ tự cột, kích thước và giá trị trên toàn bộ 511 × 59 ô sau chuẩn hóa kiểu số. Khác biệt kiểu số nguyên/số thực không làm thay đổi giá trị.
- SHA-256 CSV: `e855fbf384e3a68b912c317b5f262953f212746f3964acf3a9032a2ad2445c5a`
- SHA-256 Excel: `b54c44be5101bc20f3e3ceb9247d5c95f6563f10ae7c491a933f5e899f1494b6`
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

- Số dòng/biến đầu vào: 511 × 59.
- Số giá trị thiếu: 0.
- Số dòng trùng hoàn toàn: 0.
- Số ID trùng: 0.
- B6_TONG đối chiếu với tổng B6_1–B6_7: 0 dòng không khớp.

Chạy lại bằng: `python src/01_preprocess_survey.py`.
