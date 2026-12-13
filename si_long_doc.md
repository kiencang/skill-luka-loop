# Hướng dẫn Chế độ Tài liệu Dài — Điều phối Subagent (`skill-luka-loop`)

> Tài liệu chuyên trách **dịch PDF dài `> 20` trang (tới `500` trang)** cho Luồng B của skill [`skill-luka-loop`](./SKILL.md). Chỉ nạp và đọc trọn 1 lần tệp này sau Bước 1 khi `total_pages > 20` và môi trường hỗ trợ subagent. *(Nếu `total_pages <= 20` hoặc môi trường không hỗ trợ subagent, bỏ qua tệp này và chạy trực tiếp Bước 2 → Bước 4 trong [`SKILL.md`](./SKILL.md).)*

---

## Vai trò Agent chính (Điều phối) & Nguyên tắc chung

Agent chính đóng vai **điều phối** — giữ ngữ cảnh gọn, không tự mở hàng chục ảnh trang gốc hay tự viết toàn bộ bản dịch/HTML; thay vào đó chia tài liệu thành các khúc cân bằng `<= 15` trang để mỗi subagent làm việc trong một ngữ cảnh sạch hoàn toàn:

- **Truyền `<WORKDIR>` vào mọi brief:** Vì mỗi subagent có thư mục làm việc mặc định riêng, Agent chính chạy `pwd` lấy đường dẫn tuyệt đối `<WORKDIR>` ở đầu quy trình và ghi rõ vào brief của từng subagent. Mọi lệnh bash của subagent **bắt buộc** bắt đầu bằng `cd '<WORKDIR>' && ...`, và mọi tệp đọc/ghi dùng đường dẫn dưới `<WORKDIR>/...`.
- **Luôn tạo subagent MỚI cho mỗi khúc:** Tuyệt đối không giao tiếp khúc sau vào subagent đã chạy xong khúc trước, để ngữ cảnh mỗi khúc luôn sạch như trang đầu.
- **Báo cáo ngắn gọn 2–3 dòng:** Yêu cầu mỗi subagent chỉ trả về đường dẫn tệp đã ghi, khoảng trang, trạng thái OK/lỗi — **không** dán nội dung bản dịch hay HTML vào câu trả lời gửi về Agent chính.
- **Dự phòng khi 1 khúc lỗi/timeout:** Chỉ chạy lại (hoặc chia đôi) đúng khúc đó, giữ nguyên các khúc đã xong.

---

## 1. Lập kế hoạch khúc (`plan-chunks`)

Ngay sau khi Bước 1 (`extract`) hoàn tất và báo `total_pages > 20`, lấy `<WORKDIR>` từ `pwd` và tách `manifest.json` thành các khúc cân bằng `<= 15` trang:

```bash
python3 -B scripts/extract_pdf_assets.py plan-chunks --manifest 'work/assets/manifest.json' --out-dir 'work/chunks' --max-pages 15
```

- **Contract `plan-chunks`:** `--manifest` *(mặc định `work/assets/manifest.json`)*, `--out-dir` *(mặc định `work/chunks`)*, `--max-pages <int>` *(`5–50`, mặc định `15`)*. Ghi `work/chunks/plan.json` và `work/chunks/chunk_XX_manifest.json` (chỉ chứa hình/trang scan/manual-crop thuộc đúng khoảng trang của khúc đó) rồi in bảng tóm tắt các khúc ra stdout.

---

## 2. Pha Dịch (tuần tự từng khúc để nối thông `work/glossary.md`)

- Giao từng khúc `chunk_01` → `chunk_02` → … **tuần tự** (khúc trước hoàn tất mới tạo subagent mới cho khúc sau).
- Mỗi **Subagent Dịch** thực hiện trong ngữ cảnh sạch:
  1. Đọc trực tiếp `<WORKDIR>/skills/user/skill-luka-loop/si_translation.md` ([si_translation.md](./si_translation.md)) và `<WORKDIR>/work/chunks/chunk_XX_manifest.json`.
  2. Mở xem ảnh hình tách được của khúc mình và ảnh trang `work/pages/page_<p>.png` (tự chạy `cd '<WORKDIR>' && python3 -B scripts/extract_pdf_assets.py render --pdf '<PDF_PATH>' --out-dir 'work/pages' --pages '<p1>-<p2>'` từng cụm `5–8` trang nếu chưa có hoặc không đọc trực tiếp được PDF theo trang; giữ nguyên ảnh `work/pages/` để Pha Layout dùng lại). Xử lý cắt tay (`crop`) cho ảnh Nhóm B sót/hỏng trong khúc nếu có (ghi spec riêng `work/chunks/chunk_XX_crop_spec.json`).
  3. **Nối thuật ngữ & câu vắt trang:**
     - *Khúc 1:* tạo mới `<WORKDIR>/work/glossary.md` theo Mục 3 của [si_translation.md](./si_translation.md).
     - *Từ Khúc 2 trở đi:* đọc `<WORKDIR>/work/glossary.md` (ghi nối thêm thuật ngữ mới phát sinh, không sửa đè mục cũ) và đọc ~20 dòng cuối của `chunk_{XX-1}.md` để nối mượt câu vắt trang (`<!-- cont -->`).
  4. Ghi trọn bản dịch khúc ra `<WORKDIR>/work/chunks/chunk_XX.md` (đủ cặp `<!-- p:N --> ... <!-- /p:N -->` cho mọi trang của khúc theo đúng Bước 2 của [`SKILL.md`](./SKILL.md) và [si_translation.md](./si_translation.md)).
- Sau khi khúc cuối hoàn tất, Agent chính chạy lệnh kiểm tra toàn vẹn Pha Dịch:

```bash
python3 -B scripts/extract_pdf_assets.py check-chunks --plan 'work/chunks/plan.json' --glossary 'work/glossary.md'
```

- **Contract `check-chunks`:** `--plan` *(mặc định `work/chunks/plan.json`)*, `--glossary` *(mặc định `work/glossary.md`)*. In `[CHUNKS MD PASS] Chunks: <K>/<K> | Pages: <N>/<N> | Has LaTeX: yes|no | Fig-label blocks: <M> | Glossary entries: <G>`. Nếu báo thiếu/rỗng trang ở khúc nào, gọi sửa cục bộ đúng khúc đó rồi chạy lại `check-chunks`.

---

## 3. Bước 2.5 — Dịch chữ trên ảnh (chỉ khi người dùng bật)

Nếu người dùng bật công tắc dịch ảnh và `check-chunks` báo có khối `[FIG-LABELS]`:
1. Agent chính chạy `python3 -B scripts/translate_figure.py check` 1 lần (nếu thiếu thư viện thì bỏ qua Bước 2.5 như chuẩn cũ).
2. Giao các ảnh Nhóm B cần Việt hóa theo từng nhóm **`6–8` ảnh** cho subagent xử lý (có thể chạy song song vì mỗi ảnh có tệp `_ocr.json`/`_spec.json`/`_vi.png` riêng; vẫn kiểm duyệt bằng mắt và tối đa `3` lần `apply`/ảnh theo Bước 2.5 của [`SKILL.md`](./SKILL.md)).
3. Ghi danh sách các ảnh đã Việt hóa đạt chuẩn (`<fig>_vi.png`) vào `work/translated_figs.json` để Pha Layout biết hình nào dùng `assets/<fig>_vi.png`, hình nào giữ ảnh gốc kèm `<span class="fig-labels">`.

---

## 4. Pha Dựng Layout (chốt khung 1 lần → chạy song song cuốn chiếu)

### 4a. Chốt Global CSS (`work/theme_head.html`)
- Nạp [si_layout.md](./si_layout.md) bằng `get_skill_resources` (để tệp có sẵn trên đĩa tại `<WORKDIR>/skills/user/skill-luka-loop/si_layout.md`) và mở xem 3–4 ảnh trang tiêu biểu (trang đầu, trang có bảng, trang có hình/hộp).
- Ghi **1 tệp duy nhất** `work/theme_head.html` chứa trọn `<!DOCTYPE html>` đến hết `</head>`:
  - Global CSS chuẩn Mục 2 của [si_layout.md](./si_layout.md) (font `'Inter'`, `html { font-size: 18px; }`, `--page-width` và `--page-pad-x`, bảng biến màu `--doc-*`, các class lặp lại cho toàn tài liệu).
  - Nhúng đúng 1 thẻ `<script id="MathJax-script" ...>` bản `3.2.2` nếu `check-chunks` báo `Has LaTeX: yes`.
  - **Không** viết nội dung trong `<body>`.

### 4b. Dựng từng khúc song song cuốn chiếu (tối đa 3–4 subagent cùng lúc)
- Khởi chạy đồng thời tối đa **3–4 subagent mới** cho 3–4 khúc đầu; **bất kỳ subagent nào hoàn tất trước thì tạo ngay 1 subagent mới** cho khúc kế tiếp cho đến hết.
- Mỗi **Subagent Layout** thực hiện trong ngữ cảnh sạch:
  1. Đọc trực tiếp `<WORKDIR>/skills/user/skill-luka-loop/si_layout.md`, `<WORKDIR>/work/theme_head.html`, `<WORKDIR>/work/chunks/chunk_XX.md`, `<WORKDIR>/work/chunks/chunk_XX_manifest.json` (và `<WORKDIR>/work/translated_figs.json` nếu có).
  2. Mở xem lại ảnh `work/pages/page_<p>.png` đúng khoảng trang của khúc (tự chạy `render --pages '<p1>-<p2>'` nếu chưa có) rồi đối chiếu từng trang theo từng cụm `3–4` trang trước khi viết HTML.
  3. Ghi `<WORKDIR>/work/chunks/chunk_XX_sections.html`:
     - **Chỉ chứa** các khối `<section id="pdf-page-N" class="pdf-page" data-page="N">...</section>` đúng thứ tự trang của khúc (và `<style>` chỉ gồm bộ chọn `#pdf-page-N ...` nếu trang cần CSS cục bộ — **không** viết `<!DOCTYPE>`, `<html>`, `<head>`, `<body>`).
     - *Câu vắt qua ranh giới giữa hai khúc:* giữ nguyên mạch vắt trang (`</p>` cuối trang trước, `<p style="text-indent: 0;">` đầu trang sau, xóa `<!-- cont -->`; không kéo chữ sang khúc khác để các khúc chạy song song độc lập).

---

## 5. Lắp ghép, Auto-QA & Đóng gói (Bước 4)

Sau khi toàn bộ các `chunk_XX_sections.html` hoàn tất, Agent chính chạy đúng 1 lệnh Bước 4 trong [`SKILL.md`](./SKILL.md):

```bash
python3 -B scripts/pack_html.py --head 'work/theme_head.html' --plan 'work/chunks/plan.json' --out 'artifacts/file_generation/ttl=63d/output/<ten_file_goc>_layout_vi.html' --clean-dir 'work'
```

- Công cụ tự lắp ghép các khúc ra `work/draft.html`, nhấc `<style>` scoped `#pdf-page-N` lên `<head>`, kiểm đủ trang `1..total_pages`, chặn trang bị tụt `> 60%` số từ so với `chunk_XX.md`, chạy trọn bộ 9 mục Auto-QA, nhúng Base64 và tự dọn sạch `work/`.
- Nếu fail lắp ghép hoặc Auto-QA, lỗi chỉ đích danh tệp khúc và số trang (`chunk_XX_sections.html`, `pdf-page-N`): sửa cục bộ đúng khúc đó rồi chạy lại lệnh trên. Xong thì trả lời người dùng đúng theo **Quy tắc phản hồi sau khi hoàn tất** ở Bước 4 của [`SKILL.md`](./SKILL.md).
