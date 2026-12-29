"""Build the Vietnamese scientific report for Chapter 2 from repository outputs."""
from __future__ import annotations

from pathlib import Path
from datetime import date
import pandas as pd
from docx import Document
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.section import WD_SECTION
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/reports/Bao_Cao_Xu_Ly_Va_Phan_Tich_Du_Lieu_Chuong_2_NCKH_2026.docx"
TABLES = ROOT / "outputs/tables"
REPORTS = ROOT / "outputs/reports"


def read_csv(name: str) -> pd.DataFrame:
    return pd.read_csv(TABLES / name, encoding="utf-8-sig")


def read_xlsx(name: str, sheet: str) -> pd.DataFrame:
    return pd.read_excel(TABLES / name, sheet_name=sheet)


def fmt(v) -> str:
    if pd.isna(v): return "—"
    if isinstance(v, (float,)):
        if abs(v) < .001 and v != 0: return f"{v:.2e}"
        return f"{v:.3f}"
    return str(v)


def set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr(); shd = OxmlElement("w:shd"); shd.set(qn("w:fill"), fill); tc_pr.append(shd)


def set_repeat_table_header(row) -> None:
    tr_pr = row._tr.get_or_add_trPr(); el = OxmlElement("w:tblHeader"); el.set(qn("w:val"), "true"); tr_pr.append(el)


def set_cell_margins(cell, top=60, start=70, bottom=60, end=70) -> None:
    tc = cell._tc; tc_pr = tc.get_or_add_tcPr(); mar = OxmlElement("w:tcMar")
    for m, val in (("top", top), ("start", start), ("bottom", bottom), ("end", end)):
        node = OxmlElement(f"w:{m}"); node.set(qn("w:w"), str(val)); node.set(qn("w:type"), "dxa"); mar.append(node)
    tc_pr.append(mar)


def add_table(doc: Document, df: pd.DataFrame, title: str, source: str, max_rows: int = 45, font_size=8.5) -> None:
    doc.add_paragraph(title, style="Caption")
    if df.empty:
        doc.add_paragraph("Không có dòng dữ liệu."); return
    if len(df) > max_rows:
        df = df.head(max_rows).copy()
        note = f"(hiển thị {max_rows}/{len(df)} dòng đầu; toàn bộ dữ liệu nằm trong tệp nguồn)"
    else: note = ""
    cols = list(df.columns)
    table = doc.add_table(rows=1, cols=len(cols)); table.alignment = WD_TABLE_ALIGNMENT.CENTER; table.style = "Table Grid"
    set_repeat_table_header(table.rows[0])
    for j, col in enumerate(cols):
        c = table.rows[0].cells[j]; c.text = str(col); set_cell_shading(c, "D9EAF2")
    for _, row in df.iterrows():
        cells = table.add_row().cells
        for j, col in enumerate(cols): cells[j].text = fmt(row[col])
    for ri, row in enumerate(table.rows):
        for cell in row.cells:
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER; set_cell_margins(cell)
            for p in cell.paragraphs:
                p.paragraph_format.space_after = Pt(0)
                for run in p.runs:
                    run.font.name = "Times New Roman"; run._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")
                    run.font.size = Pt(font_size); run.bold = ri == 0
    p = doc.add_paragraph(f"Nguồn: {source}. {note}"); p.paragraph_format.space_after = Pt(6)
    for r in p.runs: r.italic = True; r.font.size = Pt(9)


def add_page_number(paragraph) -> None:
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar"); begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText"); instr.set(qn("xml:space"), "preserve"); instr.text = " PAGE "
    end = OxmlElement("w:fldChar"); end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instr, end])


def setup(doc: Document) -> None:
    sec = doc.sections[0]; sec.top_margin = Inches(.65); sec.bottom_margin = Inches(.65); sec.left_margin = Inches(.72); sec.right_margin = Inches(.72)
    styles = doc.styles
    for name in ["Normal", "Body Text"]:
        st = styles[name]; st.font.name = "Times New Roman"; st._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman"); st.font.size = Pt(12)
        st.paragraph_format.line_spacing = 1.25; st.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY; st.paragraph_format.space_after = Pt(5)
    for name, size, color in [("Title", 19, "17365D"), ("Heading 1", 15, "17365D"), ("Heading 2", 13, "1F4E79"), ("Heading 3", 12, "1F4E79")]:
        st=styles[name]; st.font.name="Times New Roman"; st._element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman"); st.font.size=Pt(size); st.font.bold=True; st.font.color.rgb=RGBColor.from_string(color)
    for s in doc.sections:
        h=s.header.paragraphs[0]; h.text="NCKH 2026–2027 | Báo cáo xử lý và phân tích dữ liệu Chương 2"; h.alignment=WD_ALIGN_PARAGRAPH.RIGHT
        for r in h.runs: r.font.name="Times New Roman"; r.font.size=Pt(9); r.font.color.rgb=RGBColor(100,100,100)
        add_page_number(s.footer.paragraphs[0])


def main() -> None:
    quality=read_csv("Bang_1_Survey_Categorical.csv") if (TABLES/"Bang_1_Survey_Categorical.csv").exists() else pd.read_csv(ROOT/"data/metadata/survey_quality_checks.csv",encoding="utf-8-sig")
    b1cat=read_xlsx("Bang_1_Survey_Sample.xlsx","Nhân khẩu học và hành vi")
    b1num=read_xlsx("Bang_1_Survey_Sample.xlsx","Thống kê Likert và tổng")
    b1multi=read_xlsx("Bang_1_Survey_Sample.xlsx","Câu hỏi chọn nhiều")
    b2k=read_xlsx("Bang_2_Reliability_EFA.xlsx","KMO và Bartlett")
    b2r=read_xlsx("Bang_2_Reliability_EFA.xlsx","Độ tin cậy").drop_duplicates("Nhóm thang đo dự kiến")
    b2l=read_xlsx("Bang_2_Reliability_EFA.xlsx","Ma trận tải Promax")
    b3=read_xlsx("Bang_3_Group_Comparison.xlsx","Kiểm định nhóm")
    b4=pd.read_csv(TABLES/"Bang_4_Regression_Detailed.csv",encoding="utf-8-sig")
    b4s=pd.read_csv(TABLES/"Bang_4_Sensitivity_Detailed.csv",encoding="utf-8-sig")
    b4po=pd.read_csv(TABLES/"Bang_4_Ordinal_Diagnostics.csv",encoding="utf-8-sig")
    b4v=pd.read_csv(TABLES/"Bang_4_VIF.csv",encoding="utf-8-sig")
    b4g=pd.read_csv(TABLES/"Bang_4_Grouping_Rules.csv",encoding="utf-8-sig")
    b1dist=pd.read_csv(ROOT/"data/metadata/survey_b1_distribution.csv",encoding="utf-8-sig")

    doc=Document(); setup(doc)
    p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.add_run("ĐẠI HỌC BÁCH KHOA HÀ NỘI\nBÁO CÁO NGHIÊN CỨU KHOA HỌC 2026–2027").bold=True
    doc.add_paragraph("\n")
    p=doc.add_paragraph(style="Title"); p.alignment=WD_ALIGN_PARAGRAPH.CENTER
    p.add_run("THỰC TRẠNG VÀ GIẢI PHÁP ĐỊNH HƯỚNG NHẬN THỨC CHO SINH VIÊN ĐẠI HỌC BÁCH KHOA HÀ NỘI TRƯỚC THÔNG TIN ‘ĐƯỢC XU HƯỚNG’ TRÊN MẠNG XÃ HỘI THREADS")
    p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; r=p.add_run("Báo cáo Quy trình Xử lý, Kiểm định và Phân tích Dữ liệu phục vụ Chương 2 (Convergent Mixed-Methods)"); r.italic=True; r.font.size=Pt(14)
    doc.add_paragraph("\n\n")
    for text in [f"Ngày xuất: {date.today().strftime('%d/%m/%Y')}","Mẫu khảo sát: N = 511","Dữ liệu thực địa Threads theo kế hoạch: N = 244"]:
        p=doc.add_paragraph(text); p.alignment=WD_ALIGN_PARAGRAPH.CENTER
    doc.add_page_break(); doc.add_heading("Mục lục tóm tắt và trạng thái",0)
    status=pd.DataFrame([
        ["GĐ1 — Tiền xử lý khảo sát", "Hoàn tất; 511×59, chuẩn hóa và log B1"],
        ["GĐ2 — Độ tin cậy và EFA", "Hoàn tất; Bảng 2 và điểm nhân tố"],
        ["GĐ3 — Mô tả, so sánh, hồi quy khảo sát", "Hoàn tất; Bảng 1, 3, 4"],
        ["GĐ4 — Crawl, Kappa, khuếch đại, rủi ro", "Thiết kế phương pháp & kế hoạch triển khai — chưa ước lượng trong repo"],
        ["GĐ5 — Đối chiếu tam giác và hình tổng hợp", "Thiết kế phương pháp & kế hoạch triển khai — chưa ước lượng trong repo"],
    ],columns=["Giai đoạn","Trạng thái"])
    add_table(doc,status,"Bảng 1. Tóm tắt trạng thái thực hiện","Tổng hợp từ outputs/reports và outputs/tables")
    doc.add_paragraph("Báo cáo trình bày theo thứ tự thiết kế, tiền xử lý, kiểm định thang đo, mô tả, so sánh nhóm, hồi quy và kế hoạch tích hợp dữ liệu thực địa. Các phân tích cắt ngang chỉ được diễn giải là mối liên hệ/đồng biến.")

    doc.add_heading("Chương 1 / Mục 1. Tổng quan thiết kế nghiên cứu hỗn hợp hội tụ",1)
    branches=pd.DataFrame([["Khảo sát tự báo cáo","511 sinh viên HUST","Đã xử lý: mô tả, EFA, so sánh nhóm, hồi quy"],
                           ["Thực địa Threads","244 bài theo bộ dữ liệu/đề cương được nêu","Kế hoạch phân tích; Kappa và kiểm định chưa ước lượng"]],columns=["Nhánh","Quy mô","Trạng thái"])
    add_table(doc,branches,"Bảng 2. Hai nhánh dữ liệu trong thiết kế hỗn hợp hội tụ","Đặc tả đề tài và trạng thái repo")
    doc.add_paragraph("Lộ trình gồm năm giai đoạn: (1) tiền xử lý và chuẩn hóa; (2) độ tin cậy và EFA; (3) phân tích khảo sát; (4) kiểm định dữ liệu Threads và độ tin cậy nhãn; (5) đối chiếu tam giác, trực quan hóa và QA.")
    decisions=pd.DataFrame([
        ["Kế hoạch ban đầu", "Kiểm tra NT/AH theo khối; có cân nhắc CFA trong tài liệu kế hoạch"],
        ["Quyết định sau kiểm tra", "Không chạy CFA; dùng PA + PAF/Promax. NT2, NT7 và DH1 được giữ riêng khi câu hỏi nghiên cứu cần đúng nội hàm; không ép gộp item đơn/cặp"],
        ["Kiểm soát thiết bị", "B2 được mã hóa nhị phân B2_smartphone (485 smartphone; 26 thiết bị khác) cho hồi quy"],
        ["Nhóm nhỏ", "NAM=4 và >4 năm gộp thành 4+; TRUONG mức n<15 gộp thành Other; DOITUONG/B3 giữ nguyên"],
    ],columns=["Khía cạnh","Quyết định đã áp dụng"])
    add_table(doc,decisions,"Bảng 3. Kế hoạch và quyết định phương pháp","Tài liệu kế hoạch và script phân tích trong repo")

    doc.add_heading("Mục 2. Giai đoạn 1 — Tiền xử lý và chuẩn hóa dữ liệu",1)
    doc.add_heading("2.1. Nhánh khảo sát (N = 511)",2)
    doc.add_paragraph("Nguồn chuẩn là DATASET_CSV.csv. Sheet Dataset của Excel khớp thứ tự cột và giá trị sau khi bỏ STT và chuẩn hóa kiểu số; đầu vào có 511 dòng × 59 biến. Kiểm tra ghi nhận 0 giá trị thiếu, 0 dòng trùng, 0 ID trùng, 0 mã ngoài miền; B6_TONG khớp tổng B6_1–B6_7 trên 511 dòng.")
    doc.add_paragraph("Tài liệu nghiên cứu báo 888 phiếu ban đầu, loại 377 theo năm tiêu chí: thời gian dưới 60 giây; dùng Threads bằng 0 giờ/ngày; dùng trên 16 giờ/ngày; straight-lining Likert; trùng MSSV. Repo không lưu raw 888 phiếu, thời gian hoàn thành, MSSV hay nhật ký quyết định từng phiếu, nên không thể tái lập độc lập các lần loại.")
    doc.add_paragraph("Codebook ghi B1_GIO đã được sửa 15 → 1,5. Quyết định này được ghi nhận theo codebook; dữ liệu hiện có không cho phép xác minh độc lập lịch sử chỉnh sửa. Tạo B1_GIO_log = ln(1+B1_GIO), không ghi đè raw.")
    add_table(doc,b1dist,"Bảng 4. Phân phối thời lượng trước và sau biến đổi log","data/metadata/survey_b1_distribution.csv")
    qc=pd.read_csv(ROOT/"data/metadata/survey_quality_checks.csv",encoding="utf-8-sig")
    add_table(doc,qc.head(20),"Bảng 5. Trích kiểm tra chất lượng dữ liệu khảo sát","data/metadata/survey_quality_checks.csv; toàn bộ 59 biến nằm trong tệp nguồn",max_rows=20,font_size=7.5)
    doc.add_heading("2.2. Nhánh thực địa Threads (N = 244)",2)
    doc.add_paragraph("Thiết kế trong tài liệu mô tả hợp nhất đợt 1 (n=72) và đợt 2 (n=181), loại 9 bản ghi trùng post_id để còn 244. Phân tầng dự kiến theo ai_hust_scope: direct_hust=39; hanoi_student_general=87; vietnam_viral_trend=62; noise_unrelated=56. Các con số này được trình bày như thông tin quy mô/cấu trúc của bộ dữ liệu theo kế hoạch, không phải kết quả kiểm định. Repo hiện chưa có script phân tích hoàn chỉnh cho nhánh này.")

    doc.add_heading("Mục 3. Giai đoạn 2 — Kiểm định độ tin cậy và EFA",1)
    doc.add_paragraph("Quy trình dùng KMO/MSA và Bartlett; parallel analysis 1.000 hoán vị với ngưỡng 95%; PAF + Promax; kiểm tra eigenvalue >1, scree, communalities và tải chéo. Alpha/Omega được báo cho nhóm từ 3 item; nhóm 2 item có Pearson r và Spearman–Brown; item đơn không tính độ tin cậy. Điểm nhân tố xuất theo regression factor scores trên nghiệm oblique, do số item mỗi nhân tố khác nhau và cấu trúc còn thăm dò.")
    add_table(doc,b2k,"Bảng 6. KMO/MSA và Bartlett theo khối","outputs/tables/Bang_2_Reliability_EFA.xlsx")
    add_table(doc,b2r,"Bảng 7. Độ tin cậy các nhóm item dự kiến","outputs/tables/Bang_2_Reliability_EFA.xlsx")
    b2l_view=b2l[["Khối câu hỏi","Mục hỏi","Nhân tố tải chính","Tải nhân tố chính","Phương sai chung (communality)","Tải chéo (ngưỡng .30)"]]
    add_table(doc,b2l_view,"Bảng 8. Ma trận tải nhân tố Promax","outputs/tables/Bang_2_Reliability_EFA.xlsx",max_rows=30,font_size=8)
    doc.add_paragraph("PA giữ 2 nhân tố NT, 2 AH, 1 ĐH và 1 B4. NT1/NT2/NT5 tải yếu; NT5 có tải phụ gần ngưỡng. AH5 có communality thấp. ĐH cho một nhân tố thống kê nhưng chứa nội dung đa nghĩa. B4 cho một nhân tố thống kê song sáu động cơ vẫn được giữ riêng về nội dung.")
    for name in ["PA_Scree_NT.png","PA_Scree_AH.png","PA_Scree_ĐH.png","PA_Scree_B4.png"]:
        path=ROOT/"outputs/figures"/name
        if path.exists():
            p=doc.add_paragraph(); p.alignment=WD_ALIGN_PARAGRAPH.CENTER; p.add_run().add_picture(str(path),width=Inches(5.5))
            cap=doc.add_paragraph(f"Hình. Scree và parallel analysis — {name.removeprefix('PA_Scree_').removesuffix('.png')}"); cap.alignment=WD_ALIGN_PARAGRAPH.CENTER

    doc.add_heading("Mục 4. Giai đoạn 3 — Phân tích định lượng khảo sát (N = 511)",1)
    doc.add_heading("4.1. Thống kê mô tả (Bảng 1)",2)
    add_table(doc,b1cat,"Bảng 9. Tần suất nhân khẩu học, B2, B3 và B7","outputs/tables/Bang_1_Survey_Sample.xlsx",max_rows=38,font_size=8)
    add_table(doc,b1num,"Bảng 10. Thống kê Likert, B1 và tổng lượt chọn","outputs/tables/Bang_1_Survey_Sample.xlsx",max_rows=30,font_size=8)
    add_table(doc,b1multi,"Bảng 11. Tỷ lệ chọn các mục B5/B6","outputs/tables/Bang_1_Survey_Sample.xlsx; mẫu số N=511 và tổng lượt chọn theo khối",max_rows=25,font_size=8)
    doc.add_heading("4.2. So sánh nhóm (Bảng 3)",2)
    sig=b3[(b3["p Holm toàn bộ"]<.05)].copy() if "p Holm toàn bộ" in b3 else pd.DataFrame()
    doc.add_paragraph("Có 259 kiểm định; dùng Mann–Whitney/Kruskal–Wallis hoặc Chi-square/Fisher/Monte Carlo cho bảng thưa, effect size và CI95%; p được hiệu chỉnh Holm/BH. Kết quả nổi bật sau Holm toàn cục là B2 × B5_6 (χ²=24,97; p Monte Carlo=.0001; p Holm=.0259; V Cramér=.221; CI95% [.123,.300]). Kết quả thăm dò vì nhóm ngoài smartphone n=26, trong đó tablet n=4 và desktop n=3. Theo NGUON, chưa có bằng chứng vững sau hiệu chỉnh (Holm trong họ NGUON nhỏ nhất khoảng .258).")
    if not sig.empty:
        sig=sig[[c for c in ["Biến phân nhóm","Biến kết quả","Kiểm định","Tổng cỡ mẫu","Thống kê kiểm định","p chưa hiệu chỉnh","p Holm toàn bộ","Kích thước ảnh hưởng","CI 95% dưới (ảnh hưởng)","CI 95% trên (ảnh hưởng)"] if c in sig]]
        add_table(doc,sig,"Bảng 12. Kiểm định nhóm còn ý nghĩa sau Holm toàn cục","outputs/tables/Bang_3_Group_Comparison.xlsx",max_rows=25)
    doc.add_heading("4.3. Hồi quy và chẩn đoán (Bảng 4)",2)
    add_table(doc,b4g,"Bảng 13. Quy tắc gộp biến kiểm soát","outputs/tables/Bang_4_Grouping_Rules.csv")
    # Display concise significant model terms directly from requested CSV source.
    sig4=b4[(b4["p-value"]<.05) & (~b4["Biến giải thích / hệ số"].astype(str).str.contains("Intercept",case=False,na=False))]
    cols4=[c for c in ["model","Biến kết quả","Biến giải thích / hệ số","Hệ số B","Hệ số log-odds","Tỷ số odds (OR)","CI 95% dưới","CI 95% trên","CI 95% dưới của OR","CI 95% trên của OR","Hệ số beta chuẩn hóa","p-value"] if c in sig4]
    sig4=sig4[cols4]
    add_table(doc,sig4,"Bảng 14. Hệ số có p<.05 trong mô hình chính","outputs/tables/Bang_4_Regression_Detailed.csv",max_rows=45,font_size=7.5)
    sigs=b4s[(b4s["p-value"]<.05) & (~b4s["Biến giải thích / hệ số"].astype(str).str.contains("Intercept",case=False,na=False))]
    cols_s=[c for c in ["model","Biến kết quả","Biến giải thích / hệ số","Hệ số B","Hệ số log-odds","Tỷ số odds (OR)","CI 95% dưới","CI 95% trên","CI 95% dưới của OR","CI 95% trên của OR","Hệ số beta chuẩn hóa","p-value"] if c in sigs]
    sigs=sigs[cols_s]
    add_table(doc,sigs,"Bảng 15. Hệ số p<.05 trong phân tích độ nhạy","outputs/tables/Bang_4_Sensitivity_Detailed.csv",max_rows=35,font_size=7.5)
    po_cols=[c for c in ["model","Biến kết quả","Biến giải thích / hệ số","Khoảng biến thiên hệ số ngưỡng","Số mô hình ngưỡng hội tụ","Tổng mô hình ngưỡng"] if c in b4po]
    add_table(doc,b4po[po_cols],"Bảng 16. Chẩn đoán proportional-odds theo ngưỡng","outputs/tables/Bang_4_Ordinal_Diagnostics.csv",max_rows=25,font_size=7.5)
    add_table(doc,b4v.sort_values("VIF",ascending=False).head(20),"Bảng 17. 20 VIF lớn nhất","outputs/tables/Bang_4_VIF.csv; VIF lớn nhất xấp xỉ 8,9 ở dummy B3")
    doc.add_paragraph("Mô hình 1 dùng ordinal logit cho NT2/NT7 và OLS-HC3 cho điểm rủi ro NT1/3/4, độ nhạy NT3/4. Mô hình 2 dùng ordinal logit cho tổng B6 chủ động/thụ động và logistic theo từng mục; B6_4/B6_5 không hội tụ. Mô hình 3 dùng OLS-HC3 cho mean(DH4,DH5), độ nhạy tách DH2/DH3 và NT3/4, cùng ordinal logit riêng DH4/DH5. Mọi mô hình được diễn giải là mối liên hệ/đồng biến.")

    doc.add_heading("Mục 5. Giai đoạn 4 — Kế hoạch Threads và đối chiếu tam giác",1)
    doc.add_paragraph("Trạng thái chung: Thiết kế phương pháp & kế hoạch triển khai — chưa ước lượng trong repo. Vì vậy các nội dung dưới đây là quy trình dự kiến, không phải số liệu kết quả kiểm định.")
    doc.add_heading("5.1. Độ tin cậy nhãn AI",2)
    doc.add_paragraph("Rút mẫu phân tầng 40 bài (40/244 ≈ 16,4%), 2 người mã hóa độc lập ai_b5_category, ai_sentiment và ai_awareness_risk_level. Dự kiến tính Cohen’s Kappa và Krippendorff’s Alpha, tham chiếu κ≥0,75; chưa có mã hóa đôi/Kappa được lưu trong repo.")
    doc.add_heading("5.2. Khuếch đại thuật toán — Bảng 5 dự kiến",2)
    doc.add_paragraph("Theo kế hoạch, so sánh weighted_virality_score, velocity_per_hour và controversy_ratio theo media_type, ai_elm_route và ai_sentiment. Chưa ước lượng trong repo.")
    doc.add_heading("5.3. Giải mã kép từ lóng và rủi ro — Hình 2 dự kiến",2)
    doc.add_paragraph("Kế hoạch nêu nhóm ai_double_decoding_slang có n=59 và không có n=185; dự kiến so sánh rủi ro và ước lượng ordinal logistic cho ai_awareness_risk_level. Chưa ước lượng trong repo.")
    doc.add_heading("5.4. Đối chiếu khảo sát × thực địa — Hình 1 dự kiến",2)
    doc.add_paragraph("Dự kiến đối chiếu tỷ lệ 15 chủ đề B5 của khảo sát N=511 với ai_b5_category của 244 bài, tính Spearman và khai thác 39 bài direct_hust. Chưa có kết quả tam giác/ước lượng tương quan trong repo.")

    doc.add_heading("Mục 6. Hạn chế, QA và hàm ý viết Chương 2–3",1)
    limits=["Khảo sát cắt ngang, tự báo cáo: chỉ mô tả mối liên hệ, không suy luận nhân quả.",
            "Không có raw 888 phiếu và thông tin theo dòng để tái lập độc lập quá trình loại 377 phiếu.",
            "B1_GIO 15→1,5 được ghi theo codebook, không có lịch sử chỉnh sửa để xác minh độc lập.",
            "NGUON ẩn danh n=40; B2 thiết bị khác n=26; một số mức TRUONG/NAM nhỏ đã gộp.",
            "VIF cao nhất khoảng 8,9 ở dummy B3; cần thận trọng với sai số và độ ổn định hệ số.",
            "Proportional-odds được rà bằng logistic tại ngưỡng, không có Brant test chính thức; DH4 có một ngưỡng không hội tụ.",
            "Không chạy CFA; nhánh Crawl, Kappa và triangulation chưa ước lượng trong repo."]
    for x in limits: doc.add_paragraph(x,style="List Bullet")
    files=pd.DataFrame([["Dữ liệu chuẩn hóa", "data/interim/survey_standardized.csv; data/processed/survey_with_factors.csv"],
                        ["Bảng 1–4", "outputs/tables/Bang_1* đến Bang_4*"],
                        ["Hình EFA", "outputs/figures/PA_Scree_*.png"],
                        ["Script tái lập", "src/01_preprocess_survey.py đến src/05_survey_regression.py; src/06_localize_tables_vi.py"],
                        ["Báo cáo kết quả", "outputs/reports/GD3_Survey_Results_and_Model_Proposals.md; GD4_Regression_Summary.md"],
                        ["Kế hoạch nghiên cứu", "docs/Ke_Hoach_Xu_Ly_Va_Phan_Tich_Du_Lieu_Threads_2026.pdf; docs/research_spec.md"]],columns=["Nhóm tệp","Đường dẫn/ghi chú"])
    add_table(doc,files,"Bảng 18. Danh mục nguồn và script tái lập","Repo nghiên cứu")
    doc.add_paragraph("Ghi chú nguồn: tệp kế hoạch .pptx được nhắc trong yêu cầu không có trong repo; báo cáo dùng PDF kế hoạch hiện có và các đầu ra phân tích trực tiếp trong repo.")
    OUT.parent.mkdir(parents=True,exist_ok=True); doc.save(OUT)
    print(OUT)

if __name__ == "__main__": main()

