# Hướng dẫn Bước 2.5 — Việt hóa Nhãn chữ Trực tiếp trên Ảnh Nhóm B (`scripts/translate_figure.py`)

> Tài liệu chuyên trách **Bước 2.5 (mặc định TẮT)** cho Luồng B của [`skill-luka-loop`](./SKILL.md). Chỉ nạp và đọc trọn 1 lần khi người dùng yêu cầu dịch cả chữ trên ảnh và tài liệu có ảnh Nhóm B mang khối `[FIG-LABELS]`. Dùng chung cho cả luồng trực tiếp (`<= 35` trang) lẫn **Subagent Dịch ảnh** ở chế độ tài liệu dài ([`si_long_doc.md`](./si_long_doc.md)).
>
> **Áp dụng có chọn lọc (Triage khi đã BẬT):** Chỉ chạy cho ảnh **Nhóm B** có nhãn chữ tiếng Anh rõ ràng (biểu đồ, sơ đồ giải phẫu, infographic, hình minh họa có nhãn trong hình). **Bỏ qua** ảnh chụp không có chữ, hình đã là tiếng Việt, sơ đồ **Nhóm A** (dựng bằng HTML/CSS ở Bước 3), hoặc hình có chữ đè lên nền ảnh chụp/y khoa quá rối mà xóa nền sẽ làm hỏng chi tiết quan trọng (những hình này giữ ảnh gốc kèm `<span class="fig-labels">` ở Bước 3).
>
> **Quy tắc đường dẫn & công cụ:** Chỉ gọi đúng các lệnh `scripts/translate_figure.py` (và `scripts/extract_pdf_assets.py` khi cần tăng DPI/cắt lại), luôn kèm cờ `-B` (`python3 -B` trên Linux/macOS, `python -B` trên Windows) và bọc đường dẫn bằng dấu nháy đơn `'...'` — **không mở đọc mã nguồn trong `scripts/`**. Khi chạy trong subagent, đảm bảo mọi lệnh thực thi trong `<WORKDIR>`.

---

## 1. Kiểm tra công cụ (1 lần/phiên khi có ảnh cần Việt hóa)

```bash
python3 -B scripts/translate_figure.py check
```

Công cụ chạy thuần xử lý ảnh (**Tesseract OCR + OpenCV + Pillow + PyCairo**, **không dùng PyMuPDF**). Nếu lệnh báo thiếu thư viện (`exit != 0`), tự động bỏ qua Bước 2.5 và lùi về hiển thị `<span class="fig-labels">` trong `<figcaption>` ở Bước 3 — không dừng quy trình dịch. *(Ở chế độ tài liệu dài, Agent chính chạy lệnh này 1 lần trước khi gọi subagent.)*

## 2. Đảm bảo ảnh đầu vào sắc nét & đúng chiều

- **Ảnh bị xoay ngang/ngược:** truyền `--rotate 90|180|270` (theo chiều kim đồng hồ) trực tiếp cho `ocr` và ghi `"rotate"` vào `spec.json`.
- **Riêng một hình có chữ nhỏ/mờ (mặc định Bước 1 là `180` DPI):** **không** chạy lại `extract` cho cả PDF; chỉ dựng lại đúng **1 trang `<p>`** ở độ phân giải cao (`--scale 4.0`, tương đương ~288 DPI) vào thư mục tạm riêng rồi cắt đúng 1 hình đó (theo `box` `[x0, y0, x1, y1]` trong `manifest.json` hoặc `chunk_XX_manifest.json`) ra `work/assets/<fig>_hires.png`, sau đó chạy `ocr` và `apply` trên `work/assets/<fig>_hires.png` để xuất `work/assets/<fig>_vi.png` (giữ nguyên tệp gốc `<fig>.png` phòng khi cần lùi về ảnh gốc):
  ```bash
  python3 -B scripts/extract_pdf_assets.py render --pdf '<PDF_PATH>' --out-dir 'work/fig_hires/<fig>' --pages '<p>' --scale 4.0
  python3 -B scripts/extract_pdf_assets.py crop --spec 'work/<fig>_crop_spec.json' --out-dir 'work/assets'
  ```
  *(Nội dung `work/<fig>_crop_spec.json`: `[{"page_png": "work/fig_hires/<fig>/page_<p>.png", "box": [x0, y0, x1, y1], "out_name": "<fig>_hires.png", "auto_trim": true}]`.)*

## 3. Quy trình 2 bước `ocr` → `apply` (Agent-in-the-loop)

1. **Quét tọa độ chữ (`ocr`):**
   ```bash
   python3 -B scripts/translate_figure.py ocr --img 'work/assets/<fig>.png' --out 'work/<fig>_ocr.json' [--rotate 0|90|180|270]
   ```
   *Contract `ocr`:* Tìm nhãn qua 2 giai đoạn: (1) quét cả ảnh bằng Tesseract trên ảnh thường, ảnh đảo màu và ảnh nhị phân hóa cục bộ; (2) cắt riêng từng dòng ứng viên rồi đọc lại, nên bắt được nhãn trên dải/ô màu, đọc đủ nhãn bị cắt cụt và thu khung sát chữ. Chỉ giữ dòng đủ tin cậy (dòng ngắn cần độ tin cậy cao), nên hình vẽ hiếm khi bị đọc thành chữ; số và công thức ngắn (`H2O`, `CO2`) có thể bị bỏ qua vì không cần dịch. Ghi `image_size`, `rotate` và `lines[]` (`box` pixel, `norm_box`, `text`, `fg_mode`, `fg_rgb` màu chữ gốc, `bg_uniform`, `bg_rgb` màu nền RGB khớp `bg_color`). OCR vẫn có thể sót nhãn, nhất là chữ xoay hoặc nghiêng (chữ dọc dùng `--rotate`): luôn đối chiếu ảnh gốc. Nếu stdout có dòng `WARN Tesseract timed out`, một số lượt quét đã bị bỏ qua: đối chiếu ảnh gốc kỹ hơn vì dễ sót nhãn. Nếu `ocr` báo lỗi (`exit != 0`, vd Tesseract quá giờ ở mọi lượt) thì không chạy lại: giữ `src="assets/<fig>.png"` và đưa nhãn vào `<span class="fig-labels">` như khi không bật Bước 2.5.

2. **Lập tệp đặc tả `work/<fig>_spec.json`:** **Lấy bản dịch `[FIG-LABELS]` đã chốt ở Bước 2** (`work/translated.md` ở luồng ngắn, hoặc `work/chunks/fig_labels.json` cùng `work/glossary.md` ở luồng dài) **kết hợp ảnh gốc làm danh sách nhãn chuẩn** — nhớ kiểm tra đủ trên ảnh gốc mọi vị trí **nhãn lặp** (vì `[FIG-LABELS]` chỉ ghi mỗi nhãn lặp 1 lần) cũng như nhãn nhỏ/nghiêng nếu Bước 2 ghi thiếu. **Chỉ dùng `work/<fig>_ocr.json` làm bảng tra tọa độ và màu sắc (`box`, `fg_rgb`, `bg_rgb`)** để khớp vào danh sách đó: **bỏ qua** các dòng rác do OCR nhận nhầm nét vẽ/hình khối; **cắt gọn `erase_box`** nếu OCR gộp đường chỉ dẫn, vạch chia, công thức/ký hiệu bên cạnh hoặc nhãn lân cận vào chung khung; gom các dòng bị tách rời thành khối câu hoàn chỉnh và mở rộng/tự ước lượng tọa độ từ ảnh gốc khi OCR đọc sót nhãn, rớt từ ở giữa hoặc cắt cụt chữ cuối. **Chỉ đưa vào `items` phần chữ cần Việt hóa**; **không** đưa vào số, số trên trục, đơn vị (`nm`, `kJ/kg`), ký hiệu/viết tắt chuẩn và công thức toán–lý–hóa (`E = mc²`, `F = ma`, `H₂O`, `pH`, `ATP`, `mRNA`), chữ đánh dấu hình con (`(a)`, `(b)`), **tên riêng sản phẩm/thương hiệu/tổ chức/mã hiệu/URL**, để `apply` giữ nguyên nét gốc:
   ```json
   {
     "rotate": 0,
     "items": [
       {
         "erase_box": [120, 40, 480, 95],
         "draw_box": [110, 38, 495, 98],
         "text": "Tiêu đề tiếng Việt",
         "erase_mode": "auto",
         "weight": "bold",
         "align": "center",
         "valign": "middle",
         "max_size": 24
       }
     ],
     "curved_items": []
   }
   ```
   *(Đồng đều cỡ chữ theo cụm: `erase_box` ôm sát chữ gốc để tránh xóa trúng nét hình, còn **`draw_box` nên nới rộng sang phía nền trống** — đặt `align: "left"` nếu trống bên phải, `"right"` nếu trống bên trái, `"center"` nếu trống hai bên — và nới nhẹ chiều cao vài px cho dấu tiếng Việt; đồng thời gắn cùng **`group`** (tên chuỗi, vd `"labels"`, `"legend"`, `"axes"`) và cùng `max_size` cho các nhãn cùng cỡ ở bản gốc để `apply` khóa đồng cỡ tự động cho cả cụm. Trường tùy chọn khác của mỗi phần tử trong `items`: `angle` (độ xoay ngược chiều kim đồng hồ cho riêng nhãn đó, mặc định `0`; dùng `90` cho nhãn trục tung trái đọc từ dưới lên, `-90` cho trục tung phải, hoặc góc xiên như `45`/`-30` — không cần PyCairo), `weight` `"regular"|"medium"|"semibold"|"bold"` (mặc định `"medium"`), `italic` `true|false` (mặc định `false`; bật khi nhãn gốc in nghiêng), `erase_mode` `"auto"|"solid"|"inpaint_dark"|"inpaint_light"|"inpaint_both"|"none"`, `bg_color` `[r,g,b]`, `color` `[r,g,b]` (mặc định lấy màu chữ gốc trong khung), `min_size`, `line_spacing`, `pad` (đệm quanh `erase_box`, mặc định `3` px; đặt `0` — kết hợp `"solid"` + `bg_color` nếu nền đồng nhất — khi nhãn nằm trong thanh/ô hẹp sát viền). `curved_items` dùng PyCairo cho chữ chạy cong theo cung tròn: `text`, `cx`, `cy`, `radius`, `center_angle_deg`, `font_size`, `clockwise`, `weight`, `italic`, `color`, `letter_spacing`, và `erase_arc` `{r_in, r_out, start_angle_deg, end_angle_deg, bg_color}`.)*

3. **Xóa chữ & ghi đè tiếng Việt (`apply`):**
   ```bash
   python3 -B scripts/translate_figure.py apply --img 'work/assets/<fig>.png' --spec 'work/<fig>_spec.json' --out 'work/assets/<fig>_vi.png'
   ```

4. **Bắt buộc kiểm duyệt bằng mắt:** Mở xem `work/assets/<fig>_vi.png` và đọc các dòng `WARN item #...` trên stdout của `apply` nếu có (xóa trượt `0` pixel, chữ tràn `draw_box`, hoặc chữ bị co `font shrunk ... needs WxH px` — nếu nhìn ảnh thấy quanh nhãn còn khoảng trống thì nới `draw_box` đủ `WxH` để cả cụm giữ cỡ đều đẹp; nếu thực sự bị bó trong hộp chật không nới được thì giữ nguyên hoặc bỏ `group` riêng cho hộp đó); đối chiếu với ảnh gốc và `[FIG-LABELS]` để đảm bảo không sót chữ tiếng Anh cần dịch (kể cả vị trí nhãn lặp), không xóa nhầm nét vẽ hay công thức, không tràn viền hay đè lên biểu tượng, dấu tiếng Việt sắc nét. Nếu chưa đạt, chỉnh `spec.json` rồi chạy lại `apply` — **tối đa 3 lần `apply` cho mỗi hình**. Sau lần thứ 3 vẫn còn lỗi: nếu chỉ là lỗi nhẹ không mất thông tin (vệt mờ nhỏ, cỡ chữ chưa đều) thì dùng ảnh đã dịch; nếu còn sót chữ tiếng Anh cần dịch hoặc xóa/đè mất nét hình, số liệu thì bỏ ảnh dịch, giữ `src="assets/<fig>.png"` và đưa nhãn vào `<span class="fig-labels">` như khi không bật Bước 2.5. Ảnh đạt chuẩn sẽ được nhúng bằng `src="assets/<fig>_vi.png"` ở Bước 3 (và bỏ `<span class="fig-labels">` cho hình đó).
