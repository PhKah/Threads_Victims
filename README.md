# NCKH 2026 — Định hướng nhận thức cho sinh viên ĐHBKHN trước thông tin "được xu hướng" trên Threads

## Giới thiệu dự án

- **Tên đề tài:** *Thực trạng và giải pháp định hướng nhận thức cho sinh viên Đại học Bách khoa Hà Nội trước thông tin "được xu hướng" trên mạng xã hội Threads*.
- **Đơn vị & thời gian triển khai:** Đại học Bách khoa Hà Nội — Học kỳ I năm học 2026–2027 (2026.1).
- **Phương pháp tiếp cận:** Nghiên cứu hỗn hợp hội tụ (*Convergent Mixed-Methods*), kết hợp dữ liệu khảo sát định lượng tự báo cáo của sinh viên với dữ liệu thu thập thực địa (crawl) trên nền tảng Threads.
- **Khung lý thuyết chính:** Lý thuyết Sử dụng và Sự hài lòng (*Uses and Gratifications – U&G*), Mô hình Khả năng Xử lý Chi tiết (*Elaboration Likelihood Model – ELM*) và cơ chế phân phối của hệ thống gợi ý *Threads Feed AI*.
- **Đầu ra kỳ vọng:** Hệ thống bảng biểu, biểu đồ và kiểm định cho Chương II – Chương III công trình NCKH, đồng thời làm cơ sở phát triển 4 bài báo khoa học.

Chi tiết đặc tả đề tài xem tại [`docs/research_spec.md`](docs/research_spec.md).

---

## Cấu trúc thư mục

```text
Threads_Victims/
├── README.md                     # Tổng quan dự án và cấu trúc thư mục
├── docs/                         # Đặc tả đề tài, kế hoạch và hướng dẫn xử lý dữ liệu
│   ├── research_spec.md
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
├── src/                          # Mã nguồn hệ thống thu thập, xử lý, kiểm định và phân tích
│   └── threads_hust/             # Threads HUST Crawler V5.0 Apex (crawl, dedup, audit, LLM coding, reports)
├── tests/                        # Kiểm thử pipeline tự động (pytest)
│   └── test_pipeline.py
├── GUIDE_STEP_BY_STEP.md         # Hướng dẫn chi tiết vận hành hệ thống crawl từng bước
├── pyproject.toml                # Cấu hình đóng gói & phụ thuộc Python
├── requirements.txt              # Danh sách thư viện cần thiết
├── .env.example                  # Mẫu biến môi trường (API keys, proxy)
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

---

## Hệ thống thu thập dữ liệu: Threads HUST Crawler V5.0 Apex

Bộ công cụ thu thập dữ liệu đa tầng trên **Threads (`threads.com`)**, thiết kế khớp 1-1 với khung lý thuyết (**ELM, HSM, Bandwagon/Social Proof, FOMO, Filter Bubble, Giải mã kép**) và bảng mã **15 nhóm nội dung `B5.1`–`B5.15`** trong tài liệu **NCKH 2026–2027** của nhóm nghiên cứu Đại học Bách khoa Hà Nội.

### Điểm nổi bật

1. **Động cơ Crawl Song song Đa luồng (`--workers 6`) & Phục hồi `curl_cffi` HTTP/3:**
   - Song song hóa toàn bộ tìm kiếm từ khóa/tag (`crawl_search_batch`), dò tài khoản (`crawl_search_users_batch`), crawl profile (`crawl_profiles_batch`), snowball (`crawl_related_batch`), web dork (`discover_post_codes_from_web`) và `fetch_posts_details_batch`.
   - Khắc phục lỗi sập vĩnh viễn `curl_cffi` khi gặp timeout đơn lẻ; tự động tạo lại session TLS Chrome theo từng thread.
2. **Hệ thống Khử Trùng Lặp 4 Tầng (`threads-hust dedup`):**
   - Khử trùng theo `post_id` & `code` → dấu vân tay nội dung (`content_fingerprint` chuẩn hóa Unicode NFC, loại URL, `#hashtag`, `@mention`, số điện thoại Zalo, tiền tố câu view, bộ đếm ngày/phần) → chỉ mục shingle đảo ngược phát hiện gần-trùng (`same_author >= 0.50`, `cross_author >= 0.72` / containment) → hợp nhất metadata (`max` metrics, gộp `replies_sample`, lưu `duplicate_cluster_size` & `merged_codes`).
   - Nén & gộp trùng `cache/crawl_state.sqlite` bằng `compact_and_deduplicate()` và chống trùng lặp chéo mục trên báo cáo Markdown/Evidence.
3. **Lọc Nhiễu Chính Xác Cao & An Toàn Unicode/Excel:**
   - Loại bỏ bẫy từ khóa `"Hà Nội"` thương mại (shop hoa, thủy cung, thanh lý điện thoại), ĐHBK Đà Nẵng (`DUT`, Hòa Khánh, Thanh Vinh) và `"Cao đẳng Bách khoa"`.
   - Thoát hiểm ký tự phân dòng `\u2028`/`\u2029` trong JSONL và ký tự điều khiển XML bất hợp pháp trong Excel `openpyxl`.
4. **Quy trình Kiểm định Trực tiếp (`audit-prepare` & `audit-finalize`) & Báo cáo:**
   - Xuất bộ báo cáo sạch: **Excel 11 sheet có định dạng**, **Markdown phân tích Mean/Median/IQR**, **Gói Tư liệu Phỏng vấn sâu**, và **Interactive HTML5 Dashboard** độc lập.

Xem hướng dẫn cài đặt và vận hành chi tiết từng bước tại [`GUIDE_STEP_BY_STEP.md`](GUIDE_STEP_BY_STEP.md).
