# Hướng dẫn Chế độ Tài liệu Dài — Điều phối Subagent (`skill-luka-loop`)

> Tài liệu chuyên trách **dịch PDF dài `> 35` trang (tới `500` trang)** cho Luồng B của skill [`skill-luka-loop`](./SKILL.md). Chỉ nạp và đọc trọn 1 lần tệp này sau Bước 1 khi `total_pages > 35` và môi trường hỗ trợ subagent. *(Nếu `total_pages <= 35` hoặc môi trường không hỗ trợ subagent, bỏ qua tệp này và chạy trực tiếp Bước 2 → Bước 4 trong [`SKILL.md`](./SKILL.md).)*

---

## Vai trò Agent chính (Điều phối / Coordinator) & Nguyên tắc chung

Agent chính đóng vai **điều phối (coordinator)** — giữ ngữ cảnh gọn, không tự mở hàng chục ảnh trang gốc hay tự viết toàn bộ bản dịch/HTML; thay vào đó chia tài liệu thành các khúc (chunks) cân bằng `<= 20` trang để mỗi subagent làm việc trong một ngữ cảnh sạch hoàn toàn (fresh context window):

- **Truyền `<WORKDIR>`, `<SKILL_DIR>` và `<PDF_PATH>` vào mọi brief:** Vì mỗi subagent có thể có thư mục làm việc mặc định riêng, Agent chính lấy đường dẫn tuyệt đối `<WORKDIR>`, `<SKILL_DIR>` (thư mục chứa `SKILL.md` và các tệp `si_*.md`; trên Gemini Task là `skills/user/skill-luka-loop`) và `<PDF_PATH>` (từ dòng `Resolved PDF -> ...` ở Bước 1) ở đầu quy trình rồi ghi rõ vào brief của từng subagent. `<PDF_PATH>` chỉ dùng làm tham số cho lệnh `render`; subagent **không** tự mở đọc tệp PDF gốc (sẽ nạp cả cuốn vào ngữ cảnh). Mọi lệnh shell của subagent phải chạy trong `<WORKDIR>` (trên Linux/macOS: `cd '<WORKDIR>' && ...`; trên Windows PowerShell: `Set-Location '<WORKDIR>'; ...`, dùng `python -B` và `<SKILL_DIR>/scripts/...` nếu `scripts/` không nằm trong `<WORKDIR>`), và mọi tệp đọc/ghi dùng đường dẫn dưới `<WORKDIR>/...`.
- **Luôn tạo subagent MỚI cho mỗi khúc:** Tuyệt đối **không tái sử dụng (do not reuse)** subagent đã chạy xong khúc trước cho khúc sau, để ngữ cảnh mỗi khúc luôn sạch như trang đầu.
- **Báo cáo ngắn gọn 2–3 dòng:** Yêu cầu mỗi subagent chỉ trả về đường dẫn tệp đã ghi, khoảng trang, trạng thái OK/lỗi — **không** dán nội dung bản dịch hay HTML vào câu trả lời gửi về Agent chính.
- **Gửi brief mẫu nguyên văn:** Subagent **không** đọc tệp này, nên quy tắc chỉ tới được subagent qua brief. Với mỗi subagent, gửi **nguyên văn** khối *Brief mẫu* của mục tương ứng (Mục 2, Mục 3, Mục 4b), chỉ thay các chỗ `<...>` — không tóm tắt, không bỏ dòng. Mọi đường dẫn khác (PDF khúc, tệp bản dịch, tệp của khúc trước) subagent tự lấy trong `chunk_XX_manifest.json`.
- **Cập nhật tiến độ ngắn gọn cho người dùng (1 dòng kèm bước tiếp theo, không dừng lượt):** Vì thao tác bên trong subagent bị ẩn trên màn hình chính, ở mỗi mốc chuyển pha/khúc (sau `plan-chunks`, sau mỗi khúc dịch `k/K`, sau `check-chunks`, sau khi xong Bước 2.5 nếu bật, sau khi chốt Global CSS, sau khi xong các khúc layout và trước khi chạy đóng gói Bước 4), Agent chính xuất **1 dòng tiến độ ngắn bằng tiếng Việt ngay trong cùng lượt gọi công cụ/subagent tiếp theo** (vd: *"Hoàn tất dịch Khúc 1/3 (trang 1–20). Đang dịch Khúc 2/3 (trang 21–40)..."*; *"Đã chốt giao diện chung. Đang dựng bố cục song song Khúc 1–3..."*). **Tuyệt đối không** dừng lượt hay hỏi xác nhận sau dòng tiến độ — luôn gọi ngay bước kế tiếp trong cùng lượt đó.
- **Dự phòng khi 1 khúc lỗi/timeout:** Chỉ chạy lại đúng khúc đó (brief mẫu mới), giữ nguyên các khúc đã xong; hoặc chia đôi: giao 2 subagent mới nối tiếp nhau, mỗi subagent một nửa khoảng trang (ghi rõ khoảng trang vào cuối brief mẫu), cùng ghi nối vào đúng `chunk_XX.md` (Pha Layout: `chunk_XX_sections.html`). Ở Pha Dịch, nửa sau **không** đọc `prev_md_file` mà nhìn lùi bằng khối trang cuối nửa đầu vừa ghi trong chính `chunk_XX.md` (trang ngay trước trang đầu của nửa sau). **Không** chạy lại `plan-chunks` (đổi cách chia sẽ làm lệch các khúc đã xong).
- **Làm tiếp khi phiên bị gián đoạn (hết hạn mức, lỗi giữa chừng):** nếu `work/chunks/plan.json` vẫn còn thì **không** chạy lại `extract` hay `plan-chunks`. Ở Pha Dịch, chạy `check-chunks`: lệnh liệt kê mọi khúc thiếu hoặc rỗng trang, chỉ giao lại đúng các khúc đó (giữ nguyên khúc đã đủ và `work/glossary.md`). Nếu đã có `work/theme_head.html`, giữ nguyên tệp này và các `chunk_XX_sections.html` đã có, chạy thẳng lệnh Bước 4: lỗi lắp ghép sẽ chỉ ra đúng khúc còn thiếu để giao lại.

---

## 1. Lập kế hoạch khúc (`plan-chunks`)

Ngay sau khi Bước 1 (`extract`) hoàn tất và báo `total_pages > 35`, lấy `<WORKDIR>` từ `pwd` và tách `manifest.json` thành các khúc cân bằng `<= 20` trang:

```bash
python3 -B scripts/extract_pdf_assets.py plan-chunks --manifest 'work/assets/manifest.json' --out-dir 'work/chunks' --max-pages 20 --pdf '<PDF_PATH>'
```

- **Contract `plan-chunks`:** `--manifest` *(mặc định `work/assets/manifest.json`)*, `--out-dir` *(mặc định `work/chunks`)*, `--max-pages <int>` *(`5–50`, mặc định `20`)*, `--pdf <PDF_PATH>` *(luôn truyền)*: ghi thêm `work/chunks/chunk_XX.pdf` cho mỗi khúc, gồm đúng các trang của khúc **cộng 1 trang kế tiếp chỉ để đọc** (trừ khúc cuối); `plan.json` ghi `pdf_file` và `lookahead_page` cho từng khúc. Lệnh từ chối PDF khác tệp đã `extract`. Ghi `work/chunks/plan.json` và `work/chunks/chunk_XX_manifest.json` rồi in bảng tóm tắt các khúc ra stdout. Manifest khúc chứa hình/trang scan/manual-crop thuộc đúng khoảng trang của khúc, `start_page`, `end_page`, `pdf_file`, `lookahead_page`, cùng đường dẫn `md_file`, `html_file`, `prev_md_file` (bản dịch khúc trước; `null` ở khúc đầu).

---

## 2. Pha Dịch (tuần tự từng khúc — sequential chunks — để nối thông `work/glossary.md`)

- Giao từng khúc `chunk_01` → `chunk_02` → … **tuần tự (sequentially)** (khúc trước hoàn tất mới tạo subagent mới cho khúc sau) để nối thông (append cumulatively) `work/glossary.md` và để khúc sau đọc được bản dịch của khúc trước. Agent chính **không** chuyển nội dung gì giữa các khúc: khúc sau tự đọc khối trang cuối của `prev_md_file`.
- **Brief mẫu — Subagent Dịch** (gửi nguyên văn, thay `<WORKDIR>`, `<SKILL_DIR>`, `<PDF_PATH>`, `<XX>`):

```text
Bạn là Subagent Dịch cho khúc chunk_<XX> của một tài liệu PDF dài, làm việc trong ngữ cảnh sạch.
Chạy mọi lệnh trong `<WORKDIR>` (Linux/macOS: `cd '<WORKDIR>' && ...`; Windows PowerShell: `Set-Location '<WORKDIR>'; ...`); mọi tệp đọc/ghi nằm dưới <WORKDIR>/. Không mở tệp PDF gốc '<PDF_PATH>' (chỉ dùng làm tham số --pdf của lệnh render).

1. Đọc trọn `<SKILL_DIR>/si_translation.md` và `work/chunks/chunk_<XX>_manifest.json` (gọi tắt: manifest khúc). Mọi chỗ si_translation.md nói `work/translated.md` thì hiểu là `md_file` của manifest khúc.
2. Đọc tệp `pdf_file` của manifest khúc: trang 1 của tệp là trang gốc `start_page`. Nếu `lookahead_page` khác null, trang cuối của tệp là trang gốc đó: chỉ đọc để nối câu (bước 4), KHÔNG dịch, KHÔNG ghi `<!-- p:<lookahead_page> -->`. Số trong `<!-- p:N -->` luôn là số trang gốc, không phải số trang trong tệp PDF khúc.
3. Hình: mở xem từng ảnh `work/assets/<file>` trong `figures` của manifest khúc. Với mỗi trang trong `scanned_pages` hoặc `manual_crop_pages` (hình trên đó chưa được tách), và mỗi hình Nhóm B bị sót hoặc cắt hỏng rõ ràng (thiếu một phần hình, mất nhãn trục/chú giải, dính chữ ngoài hình): render đúng trang đó bằng `python3 -B scripts/extract_pdf_assets.py render --pdf '<PDF_PATH>' --out-dir 'work/pages' --pages '<p>'`, ghi mảng JSON vào `work/chunks/chunk_<XX>_crop_spec.json` (mỗi phần tử gồm `page_png`, `box` [x0, y0, x1, y1] chuẩn hóa 0.0–1.0, `out_name`, `auto_trim: true`), chạy `python3 -B scripts/extract_pdf_assets.py crop --spec 'work/chunks/chunk_<XX>_crop_spec.json' --out-dir 'work/assets'`, mở xem ảnh vừa cắt rồi dùng `out_name` trong `[FIG: ...]`. KHÔNG cắt sơ đồ Nhóm A (để dựng HTML/CSS). Không render trang nào khác; giữ nguyên ảnh trong `work/pages/`.
4. Thuật ngữ và ranh giới khúc (không dịch trùng trang nào):
   - Nếu `prev_md_file` là null (khúc đầu): tạo `work/glossary.md` theo Mục 3 của si_translation.md.
   - Nếu `prev_md_file` khác null: đọc `work/glossary.md` (bám sát thuật ngữ và mẫu `[HEADER]`/`[FOOTER]` đã chốt; chỉ ghi nối mục mới, không sửa mục cũ), và đọc đúng khối trang cuối `<!-- p:<start_page - 1> --> ... <!-- /p:<start_page - 1> -->` của `prev_md_file` (dùng `grep -n` tìm số dòng rồi chỉ đọc đoạn đó) để giữ liền mạch văn phong, đại từ, thuật ngữ, mục và bảng đang dở. Nếu mảnh câu cuối của khối đó đi kèm `<!-- cont -->` (câu vắt sang trang `start_page`): trang `start_page` mở đầu (ngay sau [HEADER]...[/HEADER] nếu có) bằng `<!-- cont -->` rồi dịch phần còn lại của câu gốc sao cho nối liền đúng ngữ pháp với mảnh đầu đã có; nếu khối đó kết thúc trọn câu thì không thêm `<!-- cont -->` và không dịch lặp phần đã có.
   - Nếu `lookahead_page` khác null và trang `end_page` kết thúc giữa một câu vắt sang `lookahead_page`: đọc trang cuối của tệp PDF khúc để hiểu trọn câu, dịch mảnh đầu sao cho khớp ý cả câu và đặt `<!-- cont -->` ngay sau mảnh đầu ở cuối trang `end_page` (theo si_translation.md); KHÔNG dịch phần còn lại (khúc sau sẽ dịch).
5. Ghi bản dịch ra `md_file` đúng chuẩn Mục 4 của si_translation.md (khúc <= 6 trang ghi 1 lần; khúc > 6 trang ghi nối dần theo từng lô 5–6 trang): đủ cặp `<!-- p:N --> ... <!-- /p:N -->` cho mọi trang từ `start_page` đến `end_page`, dịch đầy đủ 100% nội dung (mọi đoạn văn, phụ lục, bảng biểu và trọn vẹn References kèm DOI/URL — tuyệt đối không tóm tắt hay rút gọn "..."), không viết mô tả CSS/màu sắc/pixel.
6. Chỉ báo về 2–3 dòng: `md_file`, khoảng trang, OK/lỗi. Không dán nội dung bản dịch.
```
- Sau khi khúc cuối hoàn tất, Agent chính chạy lệnh kiểm tra toàn vẹn Pha Dịch:

```bash
python3 -B scripts/extract_pdf_assets.py check-chunks --plan 'work/chunks/plan.json' --glossary 'work/glossary.md'
```

- **Contract `check-chunks`:** `--plan` *(mặc định `work/chunks/plan.json`)*, `--glossary` *(mặc định `work/glossary.md`)*. In 2 dòng: `[CHUNKS MD PASS] Chunks: <K>/<K> | Pages: <N>/<N> | Has LaTeX: yes|no | Fig-label blocks: <M> | Glossary entries: <G>` và `Sample pages for Global CSS (<S> pages): <p1> (first), <p2> (body), ...` (tự chọn tối thiểu `10` trang tiêu biểu rải đều trên toàn tài liệu theo nội dung thật để Mục 4a mở xem đúng đích danh). Khi `Fig-label blocks > 0`, lệnh tự xuất thêm `work/chunks/fig_labels.json` (danh sách `{file, page, chunk_id, labels}` trích từ mọi `chunk_XX.md`) và in dòng thứ 3 `Figure labels index (<F> figures, optional Step 2.5): work/chunks/fig_labels.json`, đồng thời chia sẵn các mục có tệp ảnh trong `work/assets/` thành các lô cân bằng `<= 8` ảnh `work/chunks/fig_batch_XX.json` và in dòng thứ 4 `Figure batches for Step 2.5 (<B> batches, <= 8 figures each[; <n> left out: no image file in assets/]): work/chunks/fig_batch_01.json .. work/chunks/fig_batch_<B>.json` (hoặc `Figure batches for Step 2.5: none` nếu không mục nào có tệp ảnh). Mục bị để ngoài giữ ảnh gốc kèm `<span class="fig-labels">`. Nếu báo thiếu/rỗng trang ở khúc nào, gọi sửa cục bộ đúng khúc đó rồi chạy lại `check-chunks`.

---

## 3. Bước 2.5 — Dịch chữ trên ảnh (chỉ khi người dùng bật)

**Nếu người dùng KHÔNG yêu cầu dịch ảnh → bỏ qua hoàn toàn Mục 3** (không nạp `si_figure.md`, không đọc các tệp lô ảnh) và đi thẳng sang Mục 4. Chỉ khi người dùng bật công tắc dịch ảnh và `check-chunks` in dòng `Figure batches for Step 2.5 (<B> batches, ...)`:
1. **Chuẩn bị (Agent chính chạy 1 lần):** Đảm bảo `<SKILL_DIR>/si_figure.md` đã có trên đĩa (trên Gemini Task nạp [si_figure.md](./si_figure.md) bằng `get_skill_resources`) và chạy `python3 -B scripts/translate_figure.py check` 1 lần (nếu thiếu thư viện thì bỏ qua Bước 2.5 như chuẩn cũ). Mỗi tệp `work/chunks/fig_batch_XX.json` là 1 lô cho 1 subagent — **không** mở đọc các tệp này ở Agent chính.
2. **Chạy song song cuốn chiếu (rolling concurrency pool, max 3–4 active subagents):** Khởi chạy tối đa **3–4 subagent mới** cùng lúc, mỗi subagent 1 lô; subagent nào xong trước thì mở ngay lô kế tiếp (an toàn song song vì mỗi ảnh ghi ra `_ocr.json`/`_spec.json`/`_vi.png` riêng).
   - **Brief mẫu — Subagent Dịch ảnh** (gửi nguyên văn, thay `<WORKDIR>`, `<SKILL_DIR>`, `<PDF_PATH>`, `<BATCH_FILE>`):

```text
Bạn là Subagent Dịch ảnh cho lô <BATCH_FILE>, làm việc trong ngữ cảnh sạch.
Chạy mọi lệnh trong `<WORKDIR>` (Linux/macOS: `cd '<WORKDIR>' && ...`; Windows PowerShell: `Set-Location '<WORKDIR>'; ...`); mọi tệp đọc/ghi nằm dưới <WORKDIR>/. Không mở tệp PDF gốc '<PDF_PATH>' (chỉ dùng làm tham số --pdf của lệnh render khi một hình chữ nhỏ/mờ cần dựng lại ở độ phân giải cao theo Mục 2 của si_figure.md).

1. Đọc trọn `<SKILL_DIR>/si_figure.md`, `<BATCH_FILE>` (các ảnh của lô: mỗi mục có `file`, `page`, `chunk_id`, `labels` là bản dịch nhãn từ [FIG-LABELS]) và `work/glossary.md` nếu có.
2. Với từng ảnh của lô, làm đúng quy trình trong si_figure.md: chạy `ocr` → lập `work/<fig>_spec.json` bám sát `labels` và `work/glossary.md` → chạy `apply` → mở xem ảnh `<fig>_vi.png` kết hợp đọc `WARN item #...`, tối đa 3 lần `apply` mỗi ảnh.
3. Không ghi `work/translated_figs.json`. Chỉ báo về 2–3 dòng: các ảnh đạt (`<fig>.png -> <fig>_vi.png`) và các ảnh giữ gốc (`<fig>.png`) kèm lý do ngắn.
```
3. **Tổng hợp (chỉ Agent chính ghi 1 lần duy nhất):** Sau khi toàn bộ các lô hoàn tất, Agent chính gộp báo cáo từ các subagent và ghi 1 tệp duy nhất `work/translated_figs.json` theo dạng `{"translated": {"fig_p5_1.png": "fig_p5_1_vi.png", ...}, "kept_original": ["fig_p9_2.png", ...]}` để Pha Layout ở Mục 4b ánh xạ chính xác không nhầm tên tệp.

---

## 4. Pha Dựng Layout (chốt khung 1 lần → chạy song song cuốn chiếu / rolling concurrency pool)

### 4a. Chốt Global CSS (`work/theme_head.html`)
- Đọc trọn [si_layout.md](./si_layout.md) (trên Gemini Task nạp bằng `get_skill_resources` để tệp có sẵn trên đĩa tại `<SKILL_DIR>/si_layout.md`), rồi mở xem toàn bộ các ảnh trang mẫu tiêu biểu (representative sample pages) do `check-chunks` liệt kê ở dòng `Sample pages for Global CSS` (tối thiểu `10` trang rải đều từ đầu, giữa đến cuối toàn bộ tài liệu gồm trang đầu, thân bài, bảng, hình/sơ đồ, callout, công thức/chú thích và phần cuối; mở song song `1–2` lượt, `5` ảnh/lượt; tự `render` các trang chưa có trong `work/pages/` bằng một lệnh `--pages 'p1,p2,...'`).
- Ghi **1 tệp duy nhất** `work/theme_head.html` chứa trọn `<!DOCTYPE html>` đến hết `</head>`:
  - Global CSS chuẩn Mục 2 của [si_layout.md](./si_layout.md) (font `'Inter'`, `html { font-size: 18px; }`, `--page-width` và `--page-pad-x` chọn theo bố cục thân bài chính, bảng biến màu `--doc-*`, và hệ thống class dùng chung — shared design tokens & classes — cho toàn tài liệu). Với các class đặc thù định nghĩa thêm (hộp ví dụ, nhãn chương, kiểu bảng…), ghi kèm 1 dòng comment CSS ngắn (`/* ... */`) ngay trên class để mọi Subagent Layout ở Mục 4b dùng đồng bộ.
  - Nhúng đúng 1 thẻ `<script id="MathJax-script" ...>` bản `3.2.2` nếu `check-chunks` báo `Has LaTeX: yes`.
  - **Không** viết nội dung trong `<body>`.

### 4b. Dựng từng khúc song song cuốn chiếu (rolling concurrency pool, max 3–4 active subagents)
- Khởi chạy đồng thời tối đa **3–4 subagent mới** cho 3–4 khúc đầu; **bất kỳ subagent nào hoàn tất trước thì tạo ngay 1 subagent mới** cho khúc kế tiếp cho đến hết (không chờ xong cả đợt 4 mới mở khúc tiếp).
- **Brief mẫu — Subagent Layout** (gửi nguyên văn, thay `<WORKDIR>`, `<SKILL_DIR>`, `<PDF_PATH>`, `<XX>`):

```text
Bạn là Subagent Layout cho khúc chunk_<XX> của một tài liệu PDF dài, làm việc trong ngữ cảnh sạch; các khúc khác do subagent khác dựng song song.
Chạy mọi lệnh trong `<WORKDIR>` (Linux/macOS: `cd '<WORKDIR>' && ...`; Windows PowerShell: `Set-Location '<WORKDIR>'; ...`); mọi tệp đọc/ghi nằm dưới <WORKDIR>/. Không mở tệp PDF gốc '<PDF_PATH>' (chỉ dùng làm tham số --pdf của lệnh render).

1. Đọc trọn `<SKILL_DIR>/si_layout.md`, `work/theme_head.html`, `work/chunks/chunk_<XX>_manifest.json` (gọi tắt: manifest khúc), tệp `md_file` của manifest khúc, và `work/translated_figs.json` nếu có (ảnh có tên trong "translated" nhúng `src="assets/<tên_vi>"` và bỏ `<span class="fig-labels">`; ảnh còn lại giữ `src="assets/<tên_gốc>"` kèm `<span class="fig-labels">`).
2. Áp dụng si_layout.md với các điều chỉnh của chế độ khúc:
   - `work/translated.md` hiểu là `md_file`; `work/draft.html` hiểu là `html_file` của manifest khúc.
   - Global CSS đã chốt trong `work/theme_head.html`: dùng lại biến và class ở đó, KHÔNG sửa tệp này. Cần kiểu riêng thì đặt trong `<style>` cục bộ ngay trong `html_file`, chỉ dùng bộ chọn `#pdf-page-N ...`.
   - Không viết `<!DOCTYPE>`, `<html>`, `<head>`, `<body>`, không thêm thẻ MathJax (đã có trong theme_head.html nếu cần).
   - Rà 6 điểm ở Mục 5 của si_layout.md cho các trang của khúc (bỏ phần cấu trúc `<head>`/`<body>`); KHÔNG chạy pack_html.py.
3. Làm theo từng cụm 3–4 trang: mở xem `work/pages/page_<p>.png` của cụm (render nếu chưa có: `python3 -B scripts/extract_pdf_assets.py render --pdf '<PDF_PATH>' --out-dir 'work/pages' --pages '<p1>-<p2>'`) rồi đối chiếu từng trang ngay trước khi viết HTML cho cụm đó.
4. Ghi `html_file` (khúc <= 6 trang ghi 1 lần; khúc > 6 trang ghi nối dần theo từng cụm 3–4 trang ngay sau khi xem ảnh của cụm): chỉ các khối `<section id="pdf-page-N" class="pdf-page" data-page="N">...</section>` đúng thứ tự từ `start_page` đến `end_page`, cùng `<style>` cục bộ nếu cần.
5. Câu vắt qua ranh giới với khúc trước/sau: giữ nguyên chỗ ngắt (`</p>` cuối trang trước, `<p style="text-indent: 0;">` đầu trang sau, xóa `<!-- cont -->`); không kéo chữ sang khúc khác.
6. Chỉ báo về 2–3 dòng: `html_file`, khoảng trang, OK/lỗi. Không dán HTML.
```

---

## 5. Lắp ghép, Auto-QA & Đóng gói (Bước 4)

Sau khi toàn bộ các `chunk_XX_sections.html` hoàn tất, Agent chính chạy đúng 1 lệnh Bước 4 trong [`SKILL.md`](./SKILL.md):

```bash
python3 -B scripts/pack_html.py --head 'work/theme_head.html' --plan 'work/chunks/plan.json' --out '<OUT_DIR>/<ten_file_goc>_layout_vi.html' --clean-dir 'work'
```

- Công cụ tự lắp ghép các khúc ra `work/draft.html`, tự chuyển (hoist) các khối `<style>` scoped `#pdf-page-N` lên `<head>`, kiểm đủ trang `1..total_pages`, chặn trang bị tụt `> 60%` số từ so với `chunk_XX.md` (severe content drop guard), chạy trọn bộ 9 mục Auto-QA, nhúng Base64 và tự dọn sạch `work/`.
- Nếu fail: lỗi lắp ghép nêu đúng tệp khúc và trang (`chunk_XX_sections.html`, `pdf-page-N`), sửa cục bộ khúc đó. Lỗi Auto-QA không nêu trang thì tìm bằng `grep -n` trong `work/draft.html` (vừa được lắp ghép, **không** mở đọc cả tệp) để biết `pdf-page-N`, rồi sửa đúng `chunk_XX_sections.html` chứa trang đó; lỗi trong `<head>` (cỡ chữ gốc, font, MathJax) sửa ở `work/theme_head.html`. **Không sửa `work/draft.html`**: tệp này được lắp ghép lại mỗi lần chạy. Sửa xong chạy lại đúng lệnh trên. Xong thì trả lời người dùng đúng theo **Quy tắc phản hồi sau khi hoàn tất** ở Bước 4 của [`SKILL.md`](./SKILL.md).
