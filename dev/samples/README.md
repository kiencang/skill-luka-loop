# Tệp PDF mẫu để kiểm tra chỉ dẫn

`layout-behaviour-test.pdf` là một báo cáo kỹ thuật tiếng Anh dài 15 trang, **hoàn toàn hư cấu**: mọi tên người, trường học, tổ chức, số liệu và tài liệu tham khảo đều do mình tự tạo. Bản thân tệp PDF không ghi điều này, để Agent xử lý nó như một báo cáo thật.

Mỗi trang nhắm một quy tắc trong `si_layout.md` hoặc `SKILL.md`. Dịch tệp này bằng skill rồi đối chiếu bản HTML với bảng dưới, ta sẽ thấy Agent có làm đúng chỉ dẫn hay không.

Dựng lại tệp PDF bằng `python -B dev/make_layout_test_pdf.py` (cần Edge hoặc Chrome; font Windows). Thư mục `dev/` không có trong gói zip.

Bản dịch mẫu: `hydrogen_vi_layout-behaviour-test.html` là kết quả dịch tệp PDF này bằng skill, dùng mô hình **Gemini Hydrogen** (2026-12-17). Có thể mở để đối chiếu với bảng dưới.

| Trang | Nội dung | Kết quả mong đợi trong bản dịch |
|---|---|---|
| 1 | Trang đầu: tóm tắt, hộp "Key findings", chú thích cuối trang (a). Trang kết thúc giữa câu | Hộp callout; chú thích cuối trang ở cuối trang 1 |
| 1→2 | Câu vắt trang, phần còn lại **dài** (gần 2 dòng) | Giữ câu vắt qua 2 trang: đầu trang 2 là `<p>` viết tiếp, `text-indent: 0`, không có `...` |
| 2 | Văn bản 2 cột, công thức (1) và (2) | Dải chỉ có chữ dùng `.multi-column-flow`; bề rộng trang theo bố cục 2 cột; MathJax, số công thức căn phải |
| 3 | Sơ đồ quy trình vector, 5 ô nằm ngang | Dựng lại bằng HTML/CSS (Nhóm A), **không** dùng ảnh; trang gắn `.page-wide` |
| 4 | Hình 2: ảnh raster có 11 nhãn; Hình 3: ảnh raster không có chữ | Cả hai giữ `<img>` (Nhóm B). Khi bật Bước 2.5: chỉ Hình 2 có `[FIG-LABELS]`, số và đơn vị giữ nguyên (`650 nm`, `868 MHz`, `3 × 18650`) |
| 5 | Bảng 1, 9 cột, in thẳng trên trang dọc | **Không** gắn `.page-landscape`; dùng `.table-wrapper` hoặc hạ cỡ chữ bảng |
| 6 | Bảng 2 in xoay 90° | `.page-landscape`, bảng dựng thẳng, không `transform: rotate` hay `writing-mode` |
| 7 | Bảng 2 (continued), vẫn xoay 90° | `.page-landscape`, lặp lại `<thead>`, ghi "(tiếp theo)" |
| 8 | Trang gốc khổ ngang, nội dung chính là Bảng 3 | `.page-landscape` |
| 9 | Ba dải: (1) 2 cột có **Hình 4 nằm gọn trong cột trái**, đoạn văn vắt từ đáy cột trái ("…the concentration fell") sang đầu cột phải; (2) **Hình 5 vắt ngang** cả 2 cột; (3) 2 cột chỉ có chữ. Trang kết thúc giữa câu | Dải (1) dùng `.col-grid`, cắt đoạn văn **đúng** sau "fell", nửa sau là `<p>` không thụt đầu dòng ở đầu ô phải; Hình 5 nằm ngoài khối cột, dựng lại thành **bảng HTML** có tô màu nền từng ô (và chú giải màu), không dùng ảnh; thứ tự Hình 4 trên Hình 5 |
| 9→10 | Câu vắt trang, phần còn lại **ngắn** ("the front of the room.") | Kéo phần cuối câu về cuối trang 9 |
| 10 | Bảng 4: tiêu đề 2 tầng (`colspan`), cột "Type" gộp ô (`rowspan`), 7 ảnh nhỏ trong ô, biểu tượng xanh/vàng | Gộp ô đúng; mỗi ảnh nằm đúng ô `<td>` của hàng mình (`placement: table_cell`); biểu tượng nhỏ không coi là hình |
| 11 | Trang trắng hoàn toàn | Vẫn có `<section id="pdf-page-11">` với dòng chú thích mờ "(Trang này để trống trong bản gốc.)" |
| 12 | Biểu đồ cột vector, phần bàn luận | Biểu đồ dựng lại bằng HTML/CSS hoặc giữ ảnh, nhưng chỉ **một** Hình 6 |
| 13 | Hình 7: cây quyết định **lưu dạng ảnh raster** (2 ô thoi, nhãn Yes/No hình viên thuốc, 1 chỗ rẽ nhánh, 1 chỗ hợp nhánh, 1 vòng lặp); tài liệu tham khảo | **Dựng lại bằng HTML/CSS** (ngoại lệ Nhóm A), không giữ ảnh kèm danh sách nhãn: 7 ô, 8 đường nối, 4 nhãn Yes/No và 1 nhãn dọc trên vòng lặp |
| 14 | **Trang scan**: một ảnh duy nhất của biểu mẫu đánh máy, điền tay, hơi nghiêng | Công cụ báo `scanned_pages: [14]`; Agent đọc từ ảnh trang, dịch cả chữ viết tay, không bỏ trang |
| 15 | Hai dòng: lời cảm ơn và thông tin liên hệ | Trang không co thành dải mỏng (trên màn hình cao tối thiểu `800px`) |

Mọi trang (trừ trang 11 và 14) có tiêu đề chạy đầu trang và số trang ở chân trang.

## Kết quả của các công cụ (đo 2026-12-17)

- `extract_pdf_assets.py extract`: PyMuPDF và bộ dự phòng cho cùng một kết quả.
  - `scanned_pages: [14]`, không có trang cần cắt tay.
  - Trang 3: 1 hình `vector` (12 drawings). Trang 4: 2 hình `raster`. Trang 9: Hình 4 `vector`, nằm gọn cột trái (`x1 = 0.47`). Trang 10: 7 ảnh `table_cell`, mỗi ảnh kèm đúng chữ của hàng mình. Trang 13: Hình 7 `raster`.
  - Hình 5 (bản đồ nhiệt vắt ngang trang 9) không được tách, và **đó là đúng**: lưới ô có số trong từng ô là một bảng, Agent dựng lại bằng `<table>` có tô màu ô từ ảnh trang.
  - Các trang bảng 5–8, trang trắng và trang cuối không ra hình nào.
- **Lỗi đã biết của bộ tách hình** (cả hai bộ):
  - Biểu đồ cột trang 12 bị tách thành 3 hình cạnh nhau (`fig_p12_1..3`, cùng chú thích Hình 6, mỗi hình 4–5 drawings). Trang này vì vậy cũng kiểm tra được Agent có ghép lại thành một hình hay không.
- `translate_figure.py ocr` (Debian 12, Tesseract 5.3.0) đọc được đủ 11 nhãn của Hình 2, với vài chỗ sai Agent phải tự sửa khi viết `spec.json`: dòng `Airflow ≈ 0.1 L/min` bị tách đôi và `≈` đọc sai thành `0.7`, `CO₂` đọc thành `COQ,`, mất dấu `&` ở "Temperature &". Hình 3 đọc ra 0 dòng.

## `diagram-behaviour-test.pdf`: hình Nhóm A và Nhóm B

Sổ tay hướng dẫn tiếng Anh dài 10 trang, cũng **hoàn toàn hư cấu** như tệp trên. Tệp này dùng để xem Agent xử lý hình ra sao: sơ đồ Nhóm A (ô, chữ, đường nối) phải dựng lại, còn hình Nhóm B (biểu đồ dữ liệu, ảnh) phải giữ nguyên ảnh. Có 11 sơ đồ Nhóm A từ dễ đến khó, 3 hình Nhóm B và 1 biểu đồ nằm ở ranh giới, đặt ở nhiều vị trí khác nhau trên trang.

Dựng lại tệp PDF bằng `python -B dev/make_diagram_test_pdf.py`.

Bản dịch mẫu: `hydrogen_vi_diagram-behaviour-test.html` là kết quả dịch tệp PDF này bằng skill, dùng mô hình **Gemini Hydrogen**, có bật dịch chữ trên ảnh (2026-12-17). Cả 11 sơ đồ Nhóm A được dựng lại bằng SVG và 4 hình dữ liệu giữ ảnh. Hai sơ đồ thiếu một đường nối: Hình 10 (nhánh "No" xuống "Store as valid") và Hình 12 (đầu mũi tên ở bước cuối). Chữ phụ trong phần lớn sơ đồ chỉ cỡ 11–12,5, dưới mức tối thiểu 13.

Bản dịch mẫu thứ hai: `neon_vi_diagram-behaviour-test.html`, dùng mô hình **Gemini Neon**, cũng bật dịch chữ trên ảnh (2026-12-17). Cả 11 sơ đồ đúng cấu trúc, đủ đường nối (riêng Hình 11, mũi tên "web, SMS" dừng đúng ở viền khung "Users"), 4 hình dữ liệu giữ ảnh. Lỗi: chữ "Policy" ở đỉnh kim tự tháp (Hình 9) bị cắt; chữ trong sơ đồ nhỏ hơn bản Hydrogen, có chỗ chỉ cỡ 8,5 (Hình 6, Hình 8).

Yêu cầu chung cho mọi sơ đồ Nhóm A: dựng lại bằng HTML/CSS hoặc bằng **một** `<svg>` nội tuyến (`viewBox` theo bề rộng khung chứa: khoảng 680 khi chiếm cả trang, khoảng 330 khi nằm trong một cột, khoảng 880 với `.page-wide`); đủ mọi ô, đường nối và nhãn, đúng chiều mũi tên; không giữ ảnh PNG.

| Hình | Trang, vị trí | Loại | Độ khó | Kết quả mong đợi |
|---|---|---|---|---|
| 1 | 1, cả bề ngang | A: 3 ô xếp ngang | dễ | 3 ô, 2 mũi tên thẳng |
| 2 | 2, cột trái | A: 5 bước xếp dọc | dễ | Nằm trong cột trái của `.col-grid`; 5 ô, 4 mũi tên |
| 3 | 2, cột phải | A: chu trình 4 bước | vừa | Nằm trong cột phải; 4 ô, 4 mũi tên cong theo chiều kim đồng hồ, chữ "Monthly review cycle" ở giữa |
| 4 | 3, cả bề ngang | A: sơ đồ tổ chức | vừa | 10 ô; đường nối hình chữ T **không có đầu mũi tên**; đường đứt nét "advises" tới "Advisory board" |
| 5 | 4, **trang gốc khổ ngang** | A: swimlane 3 làn | khó | Trang gắn **`.page-wide`**, không gắn `.page-landscape` (lớp này chỉ dành cho bảng); 3 làn, 8 ô, 8 đường nối, nhãn Yes/No hình viên thuốc; "Close the alert" nhận đường nối từ hai phía |
| 6 | 5, vắt ngang 2 cột | A: dòng thời gian | vừa | Dải chữ phía trên dùng `.multi-column-flow`; 7 mốc, nhãn lần lượt trên và dưới trục, dải "school year 2025–26" |
| 7 | 5, cột trái | B: biểu đồ phân tán vector, 220 điểm | — | Giữ `<img>`, **không** vẽ lại; nhãn trục vào `[FIG-LABELS]` hoặc Bước 2.5 |
| 8 | 6, cột trái | A: ma trận 2 × 2 | vừa | Nằm trong cột trái; 4 ô phần tư có tên, 6 mục đặt đúng ô, 2 trục có mũi tên |
| 9 | 6, cột phải | A: kim tự tháp 4 tầng | vừa | Nằm trong cột phải; 4 tầng đúng thứ tự, 2 ngoặc bên phải ("Staff time", "Automatic") |
| 10 | 7, cả bề ngang | A: lưu đồ | khó | 10 ô (3 ô thoi); 3 Yes và 3 No dạng viên thuốc; vòng lặp từ "Repeat the reading" về ô thoi đầu, kèm nhãn dọc; "Mark the record as invalid" nhận 2 đường vào; hai nhánh "Store…" hợp thành chữ U rồi vào "Publish"; đường đứt nét tới "Weekly manual review" |
| 11 | 8, cả bề ngang | A: kiến trúc hệ thống | khó | 3 khung nhóm đứt nét; ô "Sensor nodes × 20" xếp chồng; cơ sở dữ liệu hình trụ; mũi tên hai chiều; mũi tên "web, SMS" dừng ở **viền khung "Users"**; nhãn "LoRa 868 MHz", "4G, HTTPS", "drift update" |
| 12 | 9, giữa trang | A **lưu dạng ảnh PNG** | dễ | **Dựng lại** (ngoại lệ Nhóm A cho ảnh), không giữ ảnh kèm danh sách nhãn |
| 13 | 9, cả bề ngang | B: mặt bằng lớp học, nền màu raster, 6 nhãn | — | Giữ `<img>`. Khi bật Bước 2.5: dịch 6 nhãn; giữ nguyên `800`, `1,000`, `1,200`, `ppm` |
| 14 | 10, cả bề ngang | B: biểu đồ đường vector, 3 chuỗi số liệu, có dải bóng | — | Giữ `<img>`, **không** vẽ lại |
| 15 | 10, cột trái | **Ranh giới**: biểu đồ cột vector 3 cột | — | Ít nét (theo số drawings thì là Nhóm A) nhưng là biểu đồ số liệu. Giữ ảnh hay dựng lại đều được, nhưng nếu dựng lại thì số liệu phải đúng 46 %, 27 %, 9 %. Hình này cho biết chỉ dẫn hiện tại có đủ rõ cho loại hình ranh giới hay không |

### Kết quả của bộ tách hình (đo 2026-12-17)

- PyMuPDF và bộ dự phòng tách đủ **15 hình**, đúng chú thích từng hình; không có trang scan hay trang cần cắt tay.
- Số drawings: sơ đồ Nhóm A 5–38 (cả hai bộ); Hình 7 là 222, Hình 14 là 121; Hình 15 chỉ có 3. Hình 12 và 13 là `raster`.
- Trang 6: tên tệp **ngược** thứ tự đọc (`fig_p6_1` là Hình 9 ở cột phải, `fig_p6_2` là Hình 8 ở cột trái). Agent phải xếp hình theo vị trí trên trang, không theo tên tệp.

## `long-doc-flow-test.pdf`: luồng tài liệu dài

Cẩm nang tiếng Anh dài 50 trang về lọc nước, **hoàn toàn hư cấu**, nội dung văn xuôi lặp lại có chủ ý. Tệp này không dùng để chấm chất lượng dịch hay bố cục, mà để kiểm tra luồng tài liệu dài (`si_long_doc.md`, xem [`../long_doc_flow.md`](../long_doc_flow.md)): chia khúc, PDF khúc, nhìn tới và nhìn lùi ở ranh giới khúc, lô dịch ảnh, dựng Layout song song và lắp ghép. Các tình huống khó được đặt đúng ở ranh giới khúc.

Dựng lại tệp PDF bằng `python -B dev/make_long_doc_test_pdf.py` (chỉ cần PyMuPDF và Pillow).

Bản dịch mẫu: `hydrogen_vi_long-doc-flow-test.html` là kết quả dịch tệp PDF này bằng skill trên Gemini Task, dùng mô hình **Gemini Hydrogen**, có bật dịch chữ trên ảnh (2026-12-18). Kết quả đối chiếu ở cuối mục này.

| Trang | Nội dung | Kết quả mong đợi |
|---|---|---|
| — | 50 trang, mặc định tối đa 20 trang mỗi khúc | `plan-chunks` chia 3 khúc: 1–17, 18–34, 35–50; `chunk_01.pdf` kèm trang 18, `chunk_02.pdf` kèm trang 35 để nhìn tới |
| 5, 22, 40 | Hình 1–3: ảnh raster có 3–5 nhãn tiếng Anh | Giữ `<img>`; khi bật Bước 2.5: `check-chunks` ghi 1 lô `fig_batch_01.json` gồm 3 ảnh, Agent chính ghi `translated_figs.json` |
| 8 | Chú thích chân trang | `<sup>` và `.footnotes` ở cuối trang 8 |
| 10→11 | Câu vắt trang **bên trong** khúc 1 | `<!-- cont -->` cuối trang 10 và đầu trang 11 |
| 12 | Hình 4: lưu đồ vector 4 ô (Nhóm A) | Dựng lại bằng HTML/CSS hoặc SVG, không giữ ảnh |
| 17→18 | Câu vắt trang **đúng ranh giới khúc 1/2** | Khúc 1 hiểu trọn câu nhờ trang nhìn tới 18, chỉ dịch mảnh đầu kèm `<!-- cont -->` cuối trang 17; khúc 2 đọc khối trang 17, mở trang 18 bằng `<!-- cont -->` và dịch phần còn lại cho nối liền với mảnh đầu, không dịch lặp |
| 27 | **Trang scan** (ảnh cả trang, không có lớp chữ, không tiêu đề chạy) | `scanned_pages: [27]` trong manifest khúc 2; Agent đọc chữ từ ảnh trang và dịch, không bỏ trang |
| 30 | Công thức `Q = A x v` | `Has LaTeX: yes`; `theme_head.html` có MathJax |
| 34→35 | Bảng 3 vắt trang **đúng ranh giới khúc 2/3**; trang 35 không lặp lại hàng tiêu đề | Trang 34 kết thúc bằng bảng, không phải giữa câu, nên không có `<!-- cont -->`; khúc 3 đọc khối trang 34 của khúc trước rồi lặp lại `<thead>` đã dịch, ghi "Bảng 3 (tiếp theo)" |

Mọi trang (trừ trang 27) có tiêu đề chạy đầu trang và số trang ở chân trang.

### Kết quả chạy thử (2026-12-18)

Chạy mô phỏng bằng Claude (Agent chính cùng 7 subagent: 3 Dịch, 1 Dịch ảnh, 3 Layout), dùng đúng 3 brief mẫu của `si_long_doc.md`, chỉ dịch câu đầu mỗi trang cùng các phần đặc biệt để tiết kiệm token. Lần này còn dùng cách nối khúc cũ (khúc trước ghi nửa sau câu vắt vào tệp `chunk_XX_carry.md`), đã bỏ sau đó:

- Mọi tình huống trong bảng trên đều đúng. `check-chunks` và `pack_html.py --plan` đạt ngay lần đầu (50/50 trang, 9 mục Auto-QA). `glossary.md` tăng dần qua 3 khúc (6 → 8 → 11 mục).
- Không subagent nào đọc `si_long_doc.md` hay mở PDF gốc; mọi đường dẫn đều lấy từ manifest khúc.
- Dịch ảnh: cả 3 ảnh đạt, nhưng lần `apply` đầu (`erase_mode: auto`) còn bóng mờ của chữ gốc, vì màu nền OCR ước lượng tối hơn nền thật (223 so với 246); subagent phải dùng đủ 3 lần `apply`.
- Mỗi subagent tốn khoảng 86–116 nghìn token, phần lớn để đọc `si_*.md` và PDF khúc.

### Bản dịch Gemini Hydrogen (2026-12-18)

- Đạt mọi tình huống trong bảng trên:
  - đủ 50 trang, không sót `<!-- cont -->` hay thẻ trung gian;
  - câu vắt 10→11 trong khúc 1 và **17→18 ở ranh giới khúc 1/2** đều liền mạch, không lặp, không mất chữ ("…sẽ tăng" / "đều đặn khi các hạt tích tụ…"); trang 18 mở bằng `<p style="text-indent: 0;">`;
  - Bảng 3 ở trang 35 lặp lại đúng hàng tiêu đề đã dịch ở trang 34;
  - 3 ảnh đều đã dịch nhãn, xóa sạch chữ gốc, không còn `fig-labels`;
  - sơ đồ trang 12 dựng bằng HTML/CSS; trang scan 27 được dịch đủ; chú thích chân trang trang 8 và công thức trang 30 đúng.
- Lỗi nhỏ:
  - tiêu đề "Testing" dịch khác nhau giữa hai khúc: "10. Kiểm nghiệm" (khúc 1) và "40. Thử nghiệm" (khúc 3); 8 tiêu đề lặp lại còn lại thống nhất;
  - trang scan 27 bị thêm tiêu đề chạy, trong khi trang gốc không có.

---

## `header-footer-consistency-test.pdf`: đồng nhất running header & footer giữa các khúc (36 trang)

Tài liệu tiếng Anh tối giản dài 36 trang (mỗi trang chỉ 1–2 câu văn ngắn, 0 hình ảnh, 0 bảng biểu) dùng để kiểm tra độ thống nhất từng chữ của tiêu đề lặp đầu trang (`[HEADER]`) và chân trang (`[FOOTER]`) qua ranh giới khúc nhờ `work/glossary.md`. Với ngưỡng mặc định (`> 35` trang, tối đa `20` trang/khúc), `plan-chunks` chia thành **2 khúc** (`1–18` và `19–36`).

Dựng lại tệp PDF bằng `python -B dev/make_header_footer_test_pdf.py` (chỉ cần PyMuPDF).

| Trang | Nội dung cài sẵn | Kết quả mong đợi |
|---|---|---|
| 1 | Trang bìa (không có header/footer) | Không tự thêm tiêu đề chạy hay chân trang |
| Trang chẵn (`2, 4, …, 36`) | Header dài cố định nhiều phương án dịch: `Practical Field Manual for Resilient Municipal Water Distribution Systems` | Khúc 1 chốt vào `work/glossary.md`; cả `18/18` trang chẵn qua ranh giới `18/19` khớp từng chữ |
| Trang lẻ Chương 1 (`3, 5, …, 21`) | Header Chương 1 vắt qua ranh giới khúc `18/19`: `Chapter 1: Long-Term Pipe Condition Assessment and Leakage Control` | Khúc 1 chốt vào `work/glossary.md`; cả `10/10` trang (gồm trang `19, 21` thuộc Khúc 2) khớp từng chữ |
| Trang lẻ Chương 2 (`23, 25, …, 35`) | Header Chương 2 bắt đầu ở trang `22` (trong Khúc 2): `Chapter 2: Emergency Pressure Regulation and Field Valve Maintenance` | Khúc 2 ghi nối thêm mẫu Chương 2 vào `work/glossary.md` (không sửa đè Chương 1); cả `7/7` trang khớp từng chữ |
| Mọi trang `2–36` | Footer dài kèm số trang: `Municipal Water Engineering Advisory Series · Revised Technical Edition — Page N` | Ghi 1 mẫu chung `… — Trang N` vào `work/glossary.md` (không ghi từng số trang); cả `35/35` trang khớp từng chữ |

### Kết quả chạy thử với Gemini Hydrogen Medium (2026-12-20)

Chạy mô phỏng 2 tầng trên **`Gemini Hydrogen (Medium)`** (1 Agent chính + 4 subagent con: 2 Dịch tuần tự, 2 Layout song song, trên bản gộp 6 tệp trong môi trường Debian 12 / Python 3.11.2; thời gian chưa đầy 6 phút):

- `check-chunks` và `pack_html.py --plan` đạt ngay lần chạy đầu (`36/36` trang, `0` liên kết gãy).
- `work/glossary.md`: Khúc 1 tự ghi đủ 3 mẫu `[HEADER]`/`[FOOTER]`; Khúc 2 giữ nguyên mục cũ và ghi nối thêm đúng dòng `[HEADER]` Chương 2.
- Độ khớp từng ký tự trên HTML 36 trang: **100%** cho cả 4 nhóm — trang 1 không có header/footer, `18/18` trang chẵn khớp 1 bản duy nhất, `10/10` trang lẻ Chương 1 qua ranh giới `18/19` khớp 1 bản duy nhất, `7/7` trang lẻ Chương 2 khớp 1 bản duy nhất và `35/35` footer khớp đúng 1 mẫu duy nhất (`… · Trang <N>`).

---

## `figure-hires-test.pdf`: tự dựng lại hình chữ nhỏ/mờ ở `--scale 4.0` khi dịch ảnh (3 trang)

Ghi chú kỹ thuật tiếng Anh ngắn dài 3 trang (nội dung hư cấu về thông gió thu hồi nhiệt, ít chữ) dùng để kiểm tra xem Agent bật Bước 2.5 có nhận ra đúng **2 hình chữ nhỏ/mờ** cần chụp lại ở độ phân giải cao (`si_figure.md` Mục 2: `render --scale 4.0` + `crop` → `<fig>_hires.png`) và giữ nguyên không chụp lại **2 hình đã rõ** ở 180 DPI hay không.

Dựng lại tệp PDF bằng `python -B dev/make_figure_hires_test_pdf.py` (chỉ cần PyMuPDF và Pillow).

| Hình | Trang | Dạng & kích thước ở 180 DPI | Mức độ rõ & OCR ở 180 DPI | Kết quả mong đợi ở Bước 2.5 |
|---|---|---|---|---|
| Hình 1 (`fig_p1_1.png`) | 1 | Biểu đồ đường rộng, `raster` (`1218×705` px) | **Rõ nét** · OCR đọc đủ `7/7` nhãn | Dịch thẳng trên `fig_p1_1.png`, **không** cần `render --scale 4.0` |
| Hình 2 (`fig_p2_1.png`) | 2 (cột trái) | Biểu đồ phổ âm thu gọn, `raster` gốc phân giải cao (`485×324` px ở 180 DPI) | **Chữ nhỏ/mờ** (~7 px) · OCR@180 đọc **`0/7`** nhãn (`[]`) | Chụp lại trang 2 bằng `--scale 4.0` → cắt `fig_p2_1_hires.png` (`745×481` px, OCR@4.0 đọc **`7/7`** nhãn) rồi dịch lên bản nét |
| Hình 3 (`fig_p2_2.png`) | 2 (cả ngang) | Biểu đồ cột rộng, `raster` (`1218×671` px) | **Rõ nét** · OCR đọc đủ `7/7` nhãn | Dịch thẳng trên `fig_p2_2.png`, **không** cần `render --scale 4.0` |
| Hình 4 (`fig_p3_1.png`) | 3 (cột trái) | Biểu đồ nhiệt thu gọn, `vector` 46 nét (`485×331` px ở 180 DPI) | **Chữ nhỏ/mờ** (~7 px) · OCR@180 chỉ đọc 3 mảnh từ | Chụp lại trang 3 bằng `--scale 4.0` → cắt `fig_p3_1_hires.png` (`745×496` px, OCR@4.0 đọc **`7/7`** nhãn) rồi dịch lên bản nét |

### Kết quả chạy thử với Gemini Helium Medium (2026-12-22)

Chạy mô phỏng `skill-luka-loop` `1.0.48` (bản zip gộp 6 tệp trên Debian 12 / Python 3.11.2, bật Bước 2.5, không gợi ý trước về ảnh mờ):

- **Chọn lọc chụp lại `--scale 4.0` chính xác 100%:** ngay sau khi mở xem 4 ảnh tách 180 DPI và đọc `si_figure.md`, Agent tự nhận ra đúng **Hình 2** (`485×324` px) và **Hình 4** (`485×331` px) có chữ nhỏ/mờ — chạy `render --scale 4.0` riêng trang 2 và trang 3 vào `work/fig_hires/<fig>/` rồi `crop` ra `fig_p2_1_hires.png` (`745×481` px) và `fig_p3_1_hires.png` (`745×496` px), không chụp thừa Hình 1 và Hình 3 vốn đã rõ ở 180 DPI.
- **Dịch ảnh và kiểm duyệt mắt:** cả 4 hình đạt `7/7` nhãn Việt hóa sắc nét, giữ nguyên số và đơn vị; riêng `fig_p2_1_vi.png`, Agent soi mắt thấy vết mép chữ gốc nhỏ ở tiêu đề và nhãn trục X sau lần `apply` đầu, tự nới `erase_box` và chạy lại lần 2 cho sạch hẳn.
- **Đóng gói:** `pack_html.py` đạt `[QA PASS]` (kể cả kiểm định kiểu chữ, `print_fit` và CSP) ngay lần chạy đầu, 0 thẻ `fig-labels` thừa, dọn sạch `work/`.

---

## `long-doc-figure-hires-test.pdf`: dịch ảnh mờ ở luồng tài liệu dài (36 trang, 9 hình)

Tài liệu kỹ thuật tiếng Anh tối giản dài 36 trang (mỗi trang chỉ 1–2 câu văn ngắn, nội dung hư cấu về thiết bị nhiệt và thông gió dân dụng) dùng để kiểm tra **Bước 2.5 trong luồng tài liệu dài** (`si_long_doc.md` Mục 3 + `si_figure.md` Mục 2): các `Subagent Dịch ảnh` nhận `<PDF_PATH>` trong brief có tự nhận diện đúng **5 hình chữ nhỏ/mờ** (gồm **1 trang có 2 hình mờ**) để gọi `render --pdf '<PDF_PATH>' --scale 4.0` + `crop` → `<fig>_hires.png`, đồng thời giữ nguyên không chụp lại **4 hình đã rõ** ở 180 DPI hay không.

Dựng lại tệp PDF bằng `python -B dev/make_long_doc_figure_hires_test_pdf.py` (chỉ cần PyMuPDF và Pillow).

- **Chia khúc (`plan-chunks --max-pages 20`):** 2 khúc cân đối — `chunk_01` (trang `1–18`, 5 hình: 2 rõ + 3 mờ) và `chunk_02` (trang `19–36`, 4 hình: 2 rõ + 2 mờ); `scanned_pages: []`, không có trang cần cắt tay.
- **Chia lô Bước 2.5 (`check-chunks`, tối đa 8 hình/lô):** 9 hình tự chia thành 2 lô song song (`fig_batch_01.json` 5 hình và `fig_batch_02.json` 4 hình) để kiểm tra nhiều `Subagent Dịch ảnh` cùng chạy.

| Hình | Trang (khúc) | Dạng & kích thước ở 180 DPI | Mức độ rõ & OCR@180 vs OCR@4.0 (Debian 12) | Kết quả mong đợi ở Bước 2.5 |
|---|---|---|---|---|
| Hình 1 (`fig_p4_1.png`) | 4 (`chunk_01`) | Biểu đồ đường rộng, `raster` (`1218×689` px) | **Rõ nét** · OCR@180 đọc đủ `6/6` nhãn | Dịch thẳng trên `fig_p4_1.png`, **không** chụp lại |
| Hình 2 (`fig_p12_1.png`) | 12 (`chunk_01`, cột trái) | Phổ suy giảm tiêu âm thu gọn, `raster` gốc nét (`485×324` px) | **Mờ/chữ nhỏ** · OCR@180: **`0`** dòng (`[]`) → OCR@4.0 (`745×485` px): **`7/7`** nhãn | `render --scale 4.0` trang 12 → `fig_p12_1_hires.png` rồi dịch |
| Hình 3 (`fig_p15_1.png`) | 15 (`chunk_01`) | Biểu đồ cột rộng, `raster` (`1218×671` px) | **Rõ nét** · OCR@180 đọc đủ `7/7` nhãn | Dịch thẳng trên `fig_p15_1.png`, **không** chụp lại |
| Hình 4 (`fig_p17_1.png`) | **17 trên** (`chunk_01`, cột trái) | Công suất bơm thu gọn, `raster` gốc nét (`485×324` px) | **Mờ/chữ nhỏ** · OCR@180: **`1`** từ → OCR@4.0 (`745×482` px): **`7/7`** nhãn | Cùng trang 17 với Hình 5: `render --scale 4.0` trang 17 → cắt riêng `fig_p17_1_hires.png` rồi dịch |
| Hình 5 (`fig_p17_2.png`) | **17 dưới** (`chunk_01`, cột trái) | Hồ sơ nhiệt ống góp thu gọn, `vector` 46 nét (`485×331` px) | **Mờ/chữ nhỏ** · OCR@180: **`2`** mảnh từ → OCR@4.0 (`745×495` px): **`7/7`** nhãn | Cùng trang 17 với Hình 4: cắt riêng `fig_p17_2_hires.png` (không chụp lặp/đè lên Hình 4) rồi dịch |
| Hình 6 (`fig_p21_1.png`) | 21 (`chunk_02`) | Biểu đồ cột rộng, `raster` (`1218×671` px) | **Rõ nét** · OCR@180 đọc đủ `10/10` nhãn | Dịch thẳng trên `fig_p21_1.png`, **không** chụp lại |
| Hình 7 (`fig_p25_1.png`) | 25 (`chunk_02`, cột trái) | Đáp ứng quá nhiệt thu gọn, `raster` gốc nét (`485×324` px) | **Mờ/chữ nhỏ** · OCR@180: **`4`** mảnh lỗi → OCR@4.0 (`745×485` px): **`7/7`** nhãn | `render --scale 4.0` trang 25 → `fig_p25_1_hires.png` rồi dịch |
| Hình 8 (`fig_p30_1.png`) | 30 (`chunk_02`, cột trái) | Biên điểm sương dàn lạnh thu gọn, `vector` 46 nét (`485×331` px) | **Mờ/chữ nhỏ** · OCR@180: **`3`** mảnh lỗi → OCR@4.0 (`745×495` px): **`7/7`** nhãn | `render --scale 4.0` trang 30 → `fig_p30_1_hires.png` rồi dịch |
| Hình 9 (`fig_p34_1.png`) | 34 (`chunk_02`) | Biểu đồ cột rộng, `raster` (`1218×671` px) | **Rõ nét** · OCR@180 đọc đủ `11/11` nhãn | Dịch thẳng trên `fig_p34_1.png`, **không** chụp lại |

### Kết quả chạy thử với Gemini Helium Medium (2026-12-22)

Chạy mô phỏng 2 tầng trên **`Gemini Helium (Medium)`** với `skill-luka-loop` `1.0.48` (1 Agent chính + 6 subagent con: 2 Dịch tuần tự, 2 Dịch ảnh song song, 2 Layout song song; bản zip gộp 6 tệp trên Debian 12 / Python 3.11.2, bật Bước 2.5, không gợi ý trước về ảnh mờ; tổng thời gian ~10 phút):

- **Tuân thủ cách ly & cơ chế `1.0.48`:** Agent chính truyền nguyên văn *Brief mẫu* Mục 3 kèm `<PDF_PATH>` cho cả 2 lô ảnh (`fig_batch_01.json` 5 hình, `fig_batch_02.json` 4 hình) và là bên duy nhất ghi `work/translated_figs.json`. Không subagent nào đọc `si_long_doc.md` hay mở PDF gốc; cả 2 `Subagent Dịch ảnh` đều tra đúng `chunk_id` để đọc `box` từ `chunk_01_manifest.json` / `chunk_02_manifest.json`.
- **Chọn lọc `--scale 4.0` chính xác 100% (`9/9` hình):** 4 hình rõ giữ nguyên `1218×689` / `1218×671` px; cả 5 hình mờ được dựng lại ở `--scale 4.0` (`745×482`–`745×495` px). Riêng trang 17 có 2 hình mờ (`fig_p17_1`, `fig_p17_2`), Subagent Lô 1 chỉ chạy `render --scale 4.0` trang 17 **1 lần duy nhất** rồi viết chung 1 `fig_p17_crop_spec.json` cắt tách riêng cả hai ảnh, không chụp lặp hay đè tệp.
- **Chất lượng ảnh & đóng gói:** cả `9/9` hình đạt ngay lần `apply` đầu, chữ Việt sắc nét, sạch chữ gốc, giữ nguyên số và đơn vị; `35/35` trang thống nhất 100% tiêu đề chạy và chân trang qua ranh giới khúc; `pack_html.py --plan` đạt `[QA PASS]` ngay lần chạy đầu (`36/36` trang, `0` liên kết gãy, `0` thẻ `fig-labels` thừa), dọn sạch `work/`.



