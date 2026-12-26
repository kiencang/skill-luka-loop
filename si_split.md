# Hướng dẫn Luồng A — Chia Sách PDF Tiêu Chuẩn theo Chương (`skill-luka-loop`)

> Tài liệu chuyên trách **Chia sách PDF theo chương** cho skill [`skill-luka-loop`](./SKILL.md). Chỉ đọc tệp này khi người dùng yêu cầu chia sách/tách chương hoặc khi PDF vượt ngưỡng `500` trang / `1.000` hình ở Luồng B. Đảm bảo đã kiểm tra PyMuPDF (Bước 0 trong [`SKILL.md`](./SKILL.md)); nếu cần xuất ảnh soi trang mục lục, dùng lệnh `render` ở mục **Phụ lục** trong `SKILL.md`.

---

## Luồng A: Chia Sách PDF Tiêu Chuẩn theo Chương (`scripts/split_pdf_book.py`)

Quy trình gồm **2 bước** nếu sách đã có sẵn danh mục chương chuẩn, hoặc **3 bước** nếu cần phân tích mục lục in.

> **PHẠM VI CỨNG:**
> - **Công cụ chỉ nhận sách PDF nằm trong thư mục làm việc hiện tại (`<WORKDIR>`, vd `input/<tên_sách>.pdf` hoặc `<tên_sách>.pdf`)** và chỉ áp dụng cho sách PDF tiêu chuẩn có lớp văn bản. Nếu tệp nằm ngoài thư mục làm việc, sao chép vào thư mục làm việc trước (vd `input/`). Nếu công cụ báo `SCANNED_PDF`, dừng ngay và thông báo tính năng chia sách chỉ hỗ trợ PDF có lớp chữ (không hỗ trợ PDF scan thuần ảnh).
> - **Đầu ra ghi vào `<SPLIT_DIR>/<tên_sách>/`** (tự đánh số `<tên_sách>_2`, `_3` nếu đã tồn tại): mặc định là `book-split/` trên máy cá nhân và AI web thông thường, hoặc tự động dùng `artifacts/file_generation/ttl=63d/intermediate/book-split/` trên Gemini Task. Tệp kế hoạch `--plan-out` bắt buộc nằm trong `work/`.

> **HẠN MỨC GỌI LỆNH & CHỐNG LẶP MÁY MÓC:**
> - **Trần gọi tối đa trong một phiên chia sách:** `--probe-pages` tối đa **5 lần** *(gom nhiều khoảng trang cần kiểm tra vào 1 lệnh, vd `'14-16,119-121,376-378'`, tối đa 25 trang/lệnh)*, `resolve` tối đa **5 lần**, `split` tối đa **5 lần**.
> - **Không lặp máy móc:** Mỗi lần gọi lại phải có thay đổi dữ liệu thực chất (đọc khoảng trang mới, sửa JSON theo thông báo lỗi cụ thể). Nếu **2 lần liên tiếp** cho cùng kết quả hoặc cùng lỗi mà không có hướng mới, **dừng và hỏi người dùng**.
> - **Sách dày (`> 800` trang ở Tầng 1):** `resolve` có thể mất `30–90` giây để quét đặc trưng chữ toàn sách — chờ lệnh hoàn tất, không coi là treo để chạy lại.

> **Hiển thị tiến độ thân thiện:** Nếu giao diện hiển thị danh sách bước, **chỉ liệt kê những bước thực sự cần chạy**; không để bước không dùng ở trạng thái bỏ qua / gạch ngang. Khi sách đã có sẵn danh mục chương ở A1, thông báo tự nhiên (vd *"Đã đọc được đầy đủ danh mục chương của sách, đang tiến hành cắt..."*) thay vì nói *"bỏ qua bước A2"*.

### A1. Xác định tệp & Khảo sát Sách (`inspect`)

1. Nếu người dùng nêu rõ tên tệp, dùng ngay tệp đó. Nếu chỉ nói chung chung (*"chia cuốn sách tôi vừa gửi"*) mà có nhiều tệp `.pdf`, hỏi người dùng chọn tệp nào, không tự đoán.
2. Chạy lệnh khảo sát (không cần mở đọc trực tiếp tệp PDF gốc):

```bash
python3 -B scripts/split_pdf_book.py inspect --pdf '<ten_sach>.pdf' --plan-out 'work/split_plan.json'
```

- **Contract `inspect`:**
  - **Tham số:** `--pdf` *(bắt buộc, nằm trong thư mục làm việc)*, `--plan-out` *(tùy chọn, tệp `.json` khóa chặt trong `work/`; ở Tầng 0 công cụ tự xuất thẳng `suggested_plan[]` vào tệp này và in `Wrote split plan -> ...`; nếu sách có trên `120` phần hoặc vượt `40 KB`, bản đầy đủ vẫn nằm trong tệp này còn stdout tự rút gọn đầu/cuối)*, `--probe-pages` *(tùy chọn, lấy thêm tối đa 25 trang text dạng `'26-45'` khi mục lục chưa hết hoặc cần soi một số mốc nghi ngờ — tối đa 5 lần mỗi phiên)*, `--max-chapter-pages` *(mặc định `100`, khoảng `10–1000`: ngưỡng tự tách chương dài)*.
  - **Giới hạn an toàn:** Tối đa `3.000` trang mỗi sách. Tự lấy mẫu 20 trang rải đều để từ chối sớm PDF scan (`ERROR: SCANNED_PDF: ...`).
  - **Đầu ra stdout (3 tầng tự động):**
    - **Tầng 0 (có sẵn Bookmark hợp lệ):** in `Wrote split plan -> ...`, `Inspected book (Tier 0 bookmarks) -> ...` và khối `=== BOOK INSPECT JSON START ===` chứa `bookmarks[]` (rút gọn theo cấp chương chính) cùng `suggested_plan[]` đã tính sẵn (tách riêng `front_matter`, chương, tự chia nhỏ chương `> 100` trang, tách riêng phần cuối sách). Kiểm tra nhanh `suggested_plan[]` xem tên chương/ranh giới đầu–cuối có hợp lý không → nếu hợp lý, dùng thẳng `work/split_plan.json` để **chuyển sang A3 (`split`), bỏ qua A2**.
    - **Tầng 1 (không có Bookmark hợp lệ — tự dò trang Mục lục trong 60 trang đầu):** in `Inspected book (Tier 1 printed TOC) -> ...` kèm `toc_pages_text[]` (text thuần đã lọc, trần tối đa 25 trang / 48 KB) và `page_labels`. Nếu mục lục vẫn còn tiếp sau trang cuối của `toc_pages_text[]` hoặc JSON có `toc_coverage_warning` (số trang lớn nhất trong mục lục `< 60%` tổng số trang), gọi thêm `--probe-pages '<p_tiep>-<p_cuoi>'` hoặc xuất ảnh các trang mục lục / liền kề bằng lệnh `render` (mục **Phụ lục**, `--out-dir 'work/toc_check'`) để soi bằng mắt; nếu JSON có `garbled_toc_adjacent_pages` (trang mục lục liền kề bị lỗi mã font chữ), xuất ảnh trang đó để đọc bằng mắt trước khi sang **A2**.
      - **Chủ động kiểm tra ảnh khi nghi ngờ ngữ nghĩa (kể cả khi không có cờ cảnh báo):** Nếu `toc_pages_text[]` mạch lạc, thứ tự chương và số trang liên tục hợp lý thì **không** tự ý xuất ảnh. Ngược lại, nếu thấy dấu hiệu bất thường rõ rệt (nhảy cóc số thứ tự chương, mục lục mở đầu hoặc đứt ngang lưng chừng, văn bản trộn ngang nhiều cột hoặc lệch số trang…), chủ động xuất ảnh đúng các trang mục lục liên quan *(cùng tối đa 1–2 trang liền trước/sau)* trong **1 lượt gọn** để kiểm chứng trước khi sang **A2**.
    - **Tầng 2 (không có Bookmark lẫn Mục lục rõ ràng):** in `Inspected book (Tier 2 fallback) -> ...` kèm `toc_pages_text[]` (15 trang đầu) và `detected_headings[]` (các tiêu đề chương cỡ chữ lớn dò được). Đề xuất kế hoạch chia dựa trên `detected_headings[]` (hoặc chia đều ~50–80 trang/phần) và **hỏi người dùng xác nhận** trước khi chạy A3.

### A2. Phân tích Mục lục & Định vị Trang thật (`resolve` — chỉ khi đi qua Tầng 1)

1. Đọc `toc_pages_text[]` từ A1, trích xuất trọn vẹn danh sách mục cấu trúc (chương chính, phần đầu/cuối có trong mục lục như `Appendix`, `References`, `Index`, và **cả tiểu mục `level: 2`** cho các chương có dấu hiệu dài trên `100` trang) vào `work/toc_chapters.json`:

   ```json
   {
     "toc_pages": [5, 6, 7],
     "entries": [
       {"label": "Chapter 1", "title": "Introduction", "printed_page": 1, "level": 1},
       {"label": "Chapter 2", "title": "Deep Architectures", "printed_page": 45, "level": 1},
       {"label": "2.1", "title": "Convolutional Layers", "printed_page": 45, "level": 2},
       {"label": "2.2", "title": "Attention Mechanisms", "printed_page": 102, "level": 2},
       {"label": "References", "title": "References", "printed_page": 210, "level": 1}
     ]
   }
   ```

   *(Quy ước `level`: `1` là cấp chương chính/phụ lục/tài liệu tham khảo; `2` là tiểu mục bên trong chương. Nếu sách có cấp `Part I/II` bọc ngoài Chương thì ghi `Part` là `level: 1`, `Chapter` là `level: 2`, tiểu mục là `level: 3`. `printed_page` nhận số nguyên hoặc chuỗi dạng `"2-1"` nếu sách đánh số theo chương.)*

2. Chạy lệnh định vị trang PDF thật (offset header/footer + khớp mờ tiêu đề cỡ chữ lớn + căn chỉnh DP):

```bash
python3 -B scripts/split_pdf_book.py resolve --pdf '<ten_sach>.pdf' --spec 'work/toc_chapters.json' --plan-out 'work/split_plan.json'
```

- **Đầu ra stdout:** in `Wrote split plan -> ...`, `Resolved split boundaries -> ...` và khối `=== BOOK RESOLVE JSON START ===` chứa `confidence_summary` (`high`/`medium`/`low`), `needs_confirmation`, `needs_toc_visual_check`, `suspicious_long_chapters[]`, `resolved_entries[]`, `suggested_plan[]` và `verification_snippets[]` (trích đoạn đầu/cuối trang kèm cỡ chữ của các mốc nghi ngờ, nếu có).
- **Quyết định hành động:**
  - **Mọi mốc đều tin cậy cao (`needs_confirmation == false` và `needs_toc_visual_check == false`):** dùng thẳng `work/split_plan.json` và chuyển sang **A3**, không cần hỏi lại người dùng.
  - **Có chương hoặc khoảng đầu sách dài bất thường (`needs_toc_visual_check == true`, tức `suspicious_long_chapters[]` có mục `> 35%` tổng số trang hoặc `> 200` trang):** **bắt buộc xuất ảnh các trang mục lục (và 1–2 trang liền trước/sau)** bằng lệnh `render` (`--out-dir 'work/toc_check'`) để soi bằng mắt xem có bị cắt cụt mục lục, sót cột hay bỏ qua chương nào không. Thiếu chương → bổ sung vào `work/toc_chapters.json` rồi chạy lại `resolve`; nếu ảnh xác nhận mục lục gốc thực sự chỉ có chương dài như vậy (và không còn mốc `low`/`medium` mơ hồ) → sang A3.
  - **Có vài mốc `low`/`medium` kèm `verification_snippets[]`:** đối chiếu tiêu đề & cỡ chữ trong `verification_snippets[]` để chỉnh `start_page` chính xác (nếu chắc chắn 100% thì cập nhật vào `work/split_plan.json` rồi sang A3).
  - **Vẫn còn mốc nghi ngờ hoặc `too_many_uncertain == true`:** **dừng lại**, trình bày bảng kế hoạch chia dự kiến theo đúng 4 cột (`STT | Tên phần | Trang PDF | Số trang`), kèm dòng ghi chú liệt kê rõ các mốc cần kiểm tra để người dùng xác nhận/chỉnh sửa trước khi chạy A3.

### A3. Cắt PDF & Dọn `work/` (`split`)

1. Nếu A1 hoặc A2 đã xuất sẵn `work/split_plan.json` và không cần chỉnh thêm, dùng thẳng tệp đó. Nếu cần điều chỉnh (hoặc đi qua Tầng 2), ghi kế hoạch cuối cùng vào `work/split_plan.json` (**giữ riêng phần đầu sách `00_front_matter`**, **giữ riêng phần cuối sách**, và **bao phủ liên tục 100% từ trang `1` đến `total_pages`** không sót không trùng):

   ```json
   {
     "parts": [
       {"name": "00_front_matter", "title": "Front Matter", "start_page": 1, "end_page": 16},
       {"name": "01_chapter_1_introduction", "title": "Chapter 1: Introduction", "start_page": 17, "end_page": 54}
     ]
   }
   ```

2. Chạy lệnh cắt sách (tự kiểm tra bảo toàn 100% trang, tự chia nhỏ mọi chương còn `> 100` trang, xuất vào `<SPLIT_DIR>/<tên_sách>/` — tự chọn `book-split` hoặc `artifacts/file_generation/ttl=63d/intermediate/book-split` nếu bỏ trống `--out-dir` — và dọn sạch `work/`):

```bash
python3 -B scripts/split_pdf_book.py split --pdf '<ten_sach>.pdf' --spec 'work/split_plan.json' --clean-dir 'work'
```

- **Contract `split`:**
  - **Tham số:** `--pdf` *(bắt buộc, trong thư mục làm việc)*, `--spec` *(bắt buộc, tệp JSON kế hoạch chia)*, `--out-dir` *(tùy chọn; mặc định tự chọn `book-split` hoặc `artifacts/file_generation/ttl=63d/intermediate/book-split` trên Gemini Task; chỉ chấp nhận nằm trong 1 trong 2 thư mục này)*, `--max-chapter-pages` *(mặc định `100`, khoảng `10–1000`)*, `--clean-dir` *(tùy chọn, truyền `'work'` để tự dọn thư mục tạm sau khi cắt xong)*.
  - **Đầu ra stdout xác nhận thành công:**
    - `[SPLIT QA PASS] Parts: <K> | Total pages: <N>/<N> (100% covered, 0 gaps, 0 overlaps)`
    - `Output collision avoided; auto-numbered -> <đường_dẫn>` *(nếu thư mục đích đã tồn tại)*
    - `Split book into -> <đường_dẫn> (<K> files, <N> pages)` *(theo sau là danh sách từng tệp đã xuất)*
    - `Cleaned temp directory -> <đường_dẫn>/work` *(khi dùng `--clean-dir`)*
- **Quy tắc phản hồi sau khi cắt xong:** Lấy **đúng tên thư mục và tên tệp thực tế** trên stdout (kể cả khi tự đánh số `_2`, `_3`…), báo gọn bằng bảng 4 cột cố định (`STT | Tên phần | Trang PDF | Số trang` — không thêm cột phụ, **tránh cụm từ kỹ thuật** như `Tier 0`, `SPLIT QA PASS`, `JSON` hay nhắc thư mục tạm `work/`), kèm dòng **Ghi chú** (chỉ khi có chương dài > 100 trang được tự tách nhỏ, vd *"Các phần `03a`–`03d` được tự động tách từ chương **The Controls** vì dài hơn 100 trang."*), dòng **Trạng thái kiểm định** (bảo toàn đủ `<N>/<N>` trang, không sót và không trùng trang), và nhắc người dùng có thể yêu cầu dịch trực tiếp từng phần (các tệp chương đã nằm sẵn trên máy chủ; chỉ nén `.zip` hoặc xuất tệp tải về khi người dùng yêu cầu rõ). *(Nếu stdout đã rút gọn danh sách khi có trên `150` tệp, giữ bảng gọn đầu + cuối kèm dòng ghi rõ số tệp còn lại.)*
