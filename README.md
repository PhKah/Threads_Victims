# NCKH 2026 — Định hướng nhận thức cho sinh viên ĐHBKHN trước thông tin "được xu hướng" trên Threads

## Giới thiệu dự án

- **Tên đề tài:** *Thực trạng và giải pháp định hướng nhận thức cho sinh viên Đại học Bách khoa Hà Nội trước thông tin "được xu hướng" trên mạng xã hội Threads*.
- **Đơn vị & thời gian triển khai:** Đại học Bách khoa Hà Nội — Học kỳ I năm học 2026–2027 (2026.1).
- **Phương pháp tiếp cận:** Nghiên cứu hỗn hợp hội tụ (*Convergent Mixed-Methods*), kết hợp dữ liệu khảo sát định lượng tự báo cáo của sinh viên với dữ liệu thu thập thực địa (crawl) trên nền tảng Threads.
- **Khung lý thuyết chính:** Lý thuyết Sử dụng và Sự hài lòng (*Uses and Gratifications – U&G*), Mô hình Khả năng Xử lý Chi tiết (*Elaboration Likelihood Model – ELM*) và cơ chế phân phối của hệ thống gợi ý *Threads Feed AI*.
- **Đầu ra kỳ vọng:** Hệ thống bảng biểu, biểu đồ và kiểm định cho Chương II – Chương III công trình NCKH, đồng thời làm cơ sở phát triển 4 bài báo khoa học.

Chi tiết đặc tả đề tài xem tại [`specs/research_spec.md`](specs/research_spec.md).

---

## Cấu trúc thư mục

```text
Threads_Victims/
├── README.md                     # Tổng quan dự án và cấu trúc thư mục
├── specs/                        # Đặc tả đề tài và tài liệu thiết kế nghiên cứu
│   └── research_spec.md
├── docs/                         # Tài liệu kế hoạch và hướng dẫn xử lý dữ liệu (PDF)
│   ├── Ke_Hoach_Xu_Ly_Va_Phan_Tich_Du_Lieu_Threads_2026.pdf
│   └── MÔ TẢ VIỆC TIỀN XỬ LÝ DỮ LIỆU NCKH 2026.pdf
├── data/
│   ├── raw/                      # Dữ liệu gốc (chỉ đọc, tuyệt đối không chỉnh sửa tay)
│   │   ├── survey/               # Dữ liệu khảo sát sinh viên ĐHBKHN (N = 511, lọc từ 888 phiếu)
│   │   │   ├── KET_QUA_KHAO_SAT_THREADS.xlsx
│   │   │   └── DATASET_CSV.csv
│   │   └── crawl/                # Dữ liệu thực địa crawl từ Threads (đã gán nhãn AI)
│   │       ├── v2/               # Bộ crawl v2 (72 + 181 bài → 244 bài độc lập sau khử trùng)
│   │       └── v6/               # Bộ crawl v6 (Arm 1: HUST & Arm 2: Community + bình luận)
│   ├── interim/                  # Dữ liệu trung gian sinh từ script tiền xử lý
│   │   └── icr_audit/            # Mẫu thẩm định độ tin cậy gán nhãn người–AI (Kappa)
│   ├── processed/                # Dữ liệu chuẩn hóa cuối cùng phục vụ mô hình và đối chiếu
│   └── metadata/                 # Codebook, mô tả lược đồ biến và nhật ký làm sạch dữ liệu
├── src/                          # Mã nguồn xử lý, kiểm định thống kê và vẽ biểu đồ
└── outputs/                      # Sản phẩm đầu ra phục vụ viết báo cáo và bài báo
    ├── tables/                   # Các bảng số liệu kiểm định
    ├── figures/                  # Biểu đồ trực quan hóa
    └── reports/                  # Kết quả kiểm định gốc và báo cáo đánh giá độ tin cậy
```

---

## Nguyên tắc quản lý dữ liệu

1. **Bảo toàn dữ liệu gốc:** Mọi tập tin trong `data/raw/` chỉ được đọc; không chỉnh sửa thủ công trực tiếp.
2. **Tách biệt phiên bản dữ liệu:** Dữ liệu crawl `v2` và `v6` được lưu riêng trong `data/raw/crawl/` để tránh nhầm lẫn khi đối chiếu và tái lập kết quả.
3. **Khả năng tái lập (Reproducibility):** Mọi dữ liệu trong `data/interim/`, `data/processed/` và kết quả trong `outputs/` đều được tạo ra từ mã nguồn lưu trong `src/`.
