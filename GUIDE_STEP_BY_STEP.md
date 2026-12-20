# Hướng Dẫn Step-by-Step V2: Crawl Threads & Phân Tích Dữ Liệu Khớp Đề Tài NCKH 2026-2027 (HUST)

Tài liệu này hướng dẫn từng bước vận hành công cụ **V2** — được thiết kế đồng bộ với bản thảo **`NCKH 2026-2027`** của nhóm (đã thu **511 phiếu khảo sát hợp lệ**, đang hoàn thiện **Mục 1.4.2.2**, **Chương 2 — Thực trạng & Mục 2.4**, và **Chương 3 — Giải pháp & Mô hình**).

---

## Phần 1: Các Lệnh Thu Thập Dữ Liệu Đầy Đủ (Dual-Engine V2)

### 1. Chạy trọn gói V3 (Nền tảng VN + Tìm kiếm đa tầng Keyword/Tag + Mở rộng Profile HUST + Snowball + Web Dork + Kira AI)
```powershell
.\.venv\Scripts\threads-hust.exe pipeline --country VN --feed-pages 14 --profile-expand 15 --profile-pages 3 --snowball-top 8 --enrich-replies 25 --since-days 180 --recent-days 30 --sort-by trending --provider auto --with-synthesis
```
- **Vượt trần 20 bài của Search ẩn danh:** Tự động quét thêm bề mặt `#tag` (`search_mode="tag"`), lọc tài khoản HUST thật qua `crawl-users` + mở rộng phân trang hồ sơ (`--profile-expand`, `--profile-pages`), snowball ưu tiên bài HUST, và tìm bài cũ qua DuckDuckGo `site:threads.com`.
- `--since-days 30` (hoặc `180` cho 6 tháng): luôn tách riêng sheet `Trending_Now_Recent` cho `<= 30` ngày gần nhất.
- `--incremental`: Dùng khi chạy định kỳ hàng ngày (bỏ qua các bài đã lưu trong `cache/crawl_state.sqlite`).

### 2. Đo tốc độ tăng trưởng thực ($\Delta$ Trending Acceleration) theo thời gian
Sau khi chạy `pipeline` lần 1, chờ 3–6 tiếng (hoặc sáng/tối) rồi chạy:
```powershell
.\.venv\Scripts\threads-hust.exe refresh-snapshots --limit 40 --since-days 30
```
Hệ thống sẽ truy vấn lại từng bài trong `cache/crawl_state.sqlite` và tự động tính `delta_likes`, `delta_replies`, `delta_reposts`, `delta_virality_per_hour`!

### 3. Tìm hệ sinh thái tài khoản HUST & Crawl Hashtag có số lượng
```powershell
.\.venv\Scripts\threads-hust.exe crawl-users --queries "Bách khoa Hà Nội" "HUST" "hust confession"
.\.venv\Scripts\threads-hust.exe crawl-tag --tags bachkhoa hust bachkhoahanoi
.\.venv\Scripts\threads-hust.exe crawl-profile --users hust.confession --include-reposts --include-replies
```

### 4. Thu thập trực tiếp bảng "Trending Now" khi đã đăng nhập (Playwright)
```powershell
.\.venv\Scripts\playwright.exe install chromium
.\.venv\Scripts\threads-hust.exe crawl-playwright --headful --login-wait 60 --scrolls 6 --since-days 30
```

---

## Phần 1B: Quy Trình V5.0 Apex — Thu Thập Song Song, Khử Trùng 4 Tầng & Kiểm Định Trực Tiếp

```powershell
# 1. Crawl sâu 6 tháng song song (--workers 6) + khử trùng 4 tầng + giới hạn bài/tác giả
.\.venv\Scripts\threads-hust.exe crawl-6months --since-days 180 --recent-days 30 --feed-pages 16 --profile-expand 28 --profile-pages 6 --snowball-top 14 --enrich-replies 50 --enrich-views 250 --merge-state-db --refresh-top-snapshots 30 --workers 6 --max-per-author 15 --use-bing --out data/raw/nckh_v5_6months_raw.jsonl

# 2. Dọn trùng & nén SQLite State DB + khử trùng & lọc nhiễu file JSONL
.\.venv\Scripts\threads-hust.exe dedup --clean-state-db --state-db cache/crawl_state.sqlite
.\.venv\Scripts\threads-hust.exe dedup --input data/raw/nckh_v4_6months_raw.jsonl --drop-noise --out data/raw/nckh_v5_6months_deduped.jsonl

# 3. Xem thống kê phủ 6 tháng trong state DB
.\.venv\Scripts\threads-hust.exe db-stats --since-days 180

# 4. Chia shard phân tầng 6 tháng để kiểm định chuyên gia trực tiếp
.\.venv\Scripts\threads-hust.exe audit-prepare --input data/raw/nckh_v5_6months_deduped.jsonl --out-dir data/audit_shards/v5_6months --target-count 540 --shard-size 45

# 5. Hợp nhất kết quả kiểm định + xuất Excel 11 sheet + Markdown + Evidence Pack + Interactive HTML Dashboard
.\.venv\Scripts\threads-hust.exe audit-finalize --input data/raw/nckh_v5_6months_deduped.jsonl --verdicts data/audit_verdicts/v4_6months --auditor-id antigravity-expert-auditor --synthesis-file data/reports/nckh_v5_6months_expert_synthesis.md --compare-cache cache/ai_cache.sqlite --strict --out-jsonl data/filtered/nckh_v5_6months_agent_verified.jsonl --out-xlsx data/reports/nckh_v5_6months_agent_verified.xlsx --out-md data/reports/nckh_v5_6months_agent_verified.md --out-evidence data/reports/nckh_v5_6months_agent_verified_evidence.md --out-html data/reports/nckh_v5_6months_agent_verified_dashboard.html --out-qa data/reports/nckh_v5_6months_audit_qa.json
```

---

## Phần 2: Kết Nối Kira AI (Chính), Gemini hoặc NVIDIA NIM Để Mã Hóa Khớp Bảng Hỏi `B5.1`–`B5.15`

### Bước 1: Điền API Key vào `.env`
```powershell
copy .env.example .env
```
- **Kira AI (Chủ đạo — ưu tiên hàng đầu trong `--provider auto`):** điền `KIRA_API_KEY=kira_...`, `KIRA_BASE_URL=https://kiraai.vn/api/v1`, `KIRA_MODEL=deepseek-v4.1-flash-1017-free`
- **Google Gemini** (`https://aistudio.google.com/apikey`): điền `GEMINI_API_KEY=...`
- **NVIDIA NIM** (`https://build.nvidia.com/`): điền `NVIDIA_API_KEY=nvapi-...`

### Bước 2: Kiểm tra danh sách model sống
```powershell
.\.venv\Scripts\threads-hust.exe list-models --provider kira
.\.venv\Scripts\threads-hust.exe list-models --provider nim
.\.venv\Scripts\threads-hust.exe list-models --provider gemini
```

### Bước 3: Chạy mã hóa & sinh gói tư liệu NCKH 2026-2027
```powershell
# Tự động ưu tiên Kira AI, lỗi tạm thời tự xoay sang Gemini -> NVIDIA NIM
.\.venv\Scripts\threads-hust.exe analyze --input data/raw/pipeline_raw_YYYYMMDD_HHMMSS.jsonl --provider auto --max-items 250 --with-synthesis

# Chạy thuần 100% bằng Kira AI (model Free DeepSeek V4.1 Flash 1017)
.\.venv\Scripts\threads-hust.exe analyze --input data/raw/pipeline_raw_YYYYMMDD_HHMMSS.jsonl --provider kira --model deepseek-v4.1-flash-1017-free --max-items 250 --with-synthesis
```

---

## Phần 3: Đưa Kết Quả Vào Đúng Các Mục Đang Hoàn Thiện Của `NCKH 2026-2027`

Sau khi chạy xong, bạn sẽ nhận được **3 đầu ra cốt lõi**:

1. **File Excel 7 Sheet (`data/reports/nckh_*.xlsx`)**:
   - **`B5_Content_Distribution`**: Phân bố 15 nhóm `B5.1`–`B5.15` thực tế trên Threads → **đối chiếu 1-1** với kết quả câu **B5** từ **511 phiếu khảo sát sinh viên HUST** ở Chương 2!
   - **`Trending_Now_Recent`**: Chỉ gồm các bài trong 30 ngày gần nhất xếp theo `trending_score` → phục vụ **Mục 2.4 ("Đánh giá xu hướng thông tin trên Threads hiện nay và thời gian tới")**.
   - **`Slang_DoubleDecoding_Risk`**: Các bài chứa từ lóng tiêu cực, lối nói mỉa mai/giễu nhại (`double_decoding_slang`) và điểm rủi ro cao → phục vụ câu **B7** và **Mục 1.4.2.2**.
   - **`Summary_Stats`**: Có sẵn thống kê so sánh tương tác trung bình giữa `carousel`, `image`, `video` và `text` để kiểm chứng trực tiếp luận điểm *Visual-Textual Hybridity* trong Mục 1.2.2.4!
2. **Gói Tư Liệu Thực Chứng (`data/reports/nckh_evidence_pack_*.md`)**:
   - Liệt kê sẵn các ca minh họa cho 2 chỗ **`<HÌNH ẢNH CÁC TỪ LÓNG MINH HOẠ TRÊN THÀNH PHỐ SỢI CHỈ>`** & **`<HÌNH ẢNH CÁC THÔNG ĐIỆP KÉP MINH HOẠ TRÊN THÀNH PHỐ SỢI CHỈ>`** trong Mục 1.4.2.2.
   - Kèm **Bộ Tình Huống Phỏng Vấn Sâu (In-depth Interview Cases)** để nhóm phỏng vấn thêm 8–12 sinh viên HUST đối chiếu định tính bổ sung cho 511 phiếu khảo sát!
3. **Báo cáo Tổng hợp Học thuật (`data/reports/nckh_*.md`)**:
   - Có sẵn các luận điểm tổng hợp gắn với khung **ELM/HSM**, **Quy chế CTSV 2727/QĐ-ĐHBK**, và **Luật An ninh mạng 116/2025/QH15** cho Chương 3.
