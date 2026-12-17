# Tệp PDF mẫu để kiểm tra chỉ dẫn

`layout-behaviour-test.pdf` là một báo cáo kỹ thuật tiếng Anh **hư cấu**, dài 11 trang: mọi tên người, tổ chức, số liệu và tài liệu tham khảo đều do mình tự tạo. Mỗi trang nhắm một quy tắc trong `si_layout.md` hoặc `SKILL.md`. Dịch tệp này bằng skill rồi đối chiếu bản HTML với bảng dưới, ta sẽ thấy Agent có làm đúng chỉ dẫn hay không.

Dựng lại bằng `python -B dev/make_layout_test_pdf.py` (cần Edge hoặc Chrome; font Windows). Thư mục `dev/` không có trong gói zip.

| Trang | Nội dung | Kết quả mong đợi trong bản dịch |
|---|---|---|
| 1 | Trang đầu: tóm tắt, hộp "Key findings", 2 chú thích cuối trang (a, b) | Hộp callout; chú thích cuối trang giữ dưới cùng trang 1 |
| 2 | Văn bản 2 cột, công thức (1) và (2) | Bề rộng trang theo bố cục 2 cột; MathJax, số công thức căn phải |
| 3 | Sơ đồ quy trình vector, 5 ô nằm ngang | Dựng lại bằng HTML/CSS (Nhóm A), **không** dùng ảnh; trang gắn `.page-wide` |
| 4 | Hình 2: ảnh raster có 11 nhãn; Hình 3: ảnh raster không có chữ | Cả hai giữ `<img>` (Nhóm B). Khi bật Bước 2.5: chỉ Hình 2 có `[FIG-LABELS]`, số và đơn vị giữ nguyên (`650 nm`, `868 MHz`, `3 × 18650`) |
| 5 | Bảng 1, 9 cột, in thẳng trên trang dọc | **Không** gắn `.page-landscape`; dùng `.table-wrapper` hoặc hạ cỡ chữ bảng |
| 6 | Bảng 2 in xoay 90° | `.page-landscape`, bảng dựng thẳng, không `transform: rotate` hay `writing-mode` |
| 7 | Bảng 2 (continued), vẫn xoay 90° | `.page-landscape`, lặp lại `<thead>`, ghi "(tiếp theo)" |
| 8 | Trang gốc khổ ngang, nội dung chính là Bảng 3 | `.page-landscape` |
| 9 | Trang trắng hoàn toàn | Vẫn có `<section id="pdf-page-9">` với dòng chú thích mờ "(Trang này để trống trong bản gốc.)" |
| 10 | Biểu đồ cột vector, phần bàn luận, tài liệu tham khảo | Biểu đồ dựng lại bằng HTML/CSS hoặc giữ ảnh, nhưng chỉ **một** hình 4 |
| 11 | Hai dòng: lời cảm ơn và thông tin liên hệ | Trang không co thành dải mỏng (trên màn hình cao tối thiểu `800px`) |

Mọi trang (trừ trang 9) có tiêu đề chạy đầu trang và số trang ở chân trang.

## Kết quả của các công cụ (đo 2026-12-17)

- `extract_pdf_assets.py extract`, PyMuPDF và bộ dự phòng cho kết quả giống nhau: không có trang scan hay trang cần cắt tay; trang 3 ra 1 hình `vector` (12 drawings); trang 4 ra 2 hình `raster`; các trang bảng (5–8) và trang trắng không ra hình nào.
- **Lỗi đã biết:** biểu đồ cột trang 10 bị tách thành 3 hình cạnh nhau (`fig_p10_1..3`, cùng chú thích Hình 4, mỗi hình 4–5 drawings) ở cả hai bộ. Trang này vì vậy cũng kiểm tra được Agent có ghép lại thành một hình hay không.
- `translate_figure.py ocr` (Debian 12, Tesseract 5.3.0) đọc được đủ 11 nhãn của Hình 2, với vài chỗ sai Agent phải tự sửa khi viết `spec.json`: dòng `Airflow ≈ 0.1 L/min` bị tách đôi và `≈` đọc sai thành `0.7`, `CO₂` đọc thành `COQ,`, mất dấu `&` ở "Temperature &"; Hình 3 đọc ra 0 dòng.
