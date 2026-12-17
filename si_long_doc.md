# Hướng dẫn Chế độ Tài liệu Dài — Điều phối Subagent (`skill-luka-loop`)

> Tài liệu chuyên trách **dịch PDF dài `> 35` trang (tới `500` trang)** cho Luồng B của skill [`skill-luka-loop`](./SKILL.md). Chỉ nạp và đọc trọn 1 lần tệp này sau Bước 1 khi `total_pages > 35` và môi trường hỗ trợ subagent. *(Nếu `total_pages <= 35` hoặc môi trường không hỗ trợ subagent, bỏ qua tệp này và chạy trực tiếp Bước 2 → Bước 4 trong [`SKILL.md`](./SKILL.md).)*

---

## Vai trò Agent chính (Điều phối / Coordinator) & Nguyên tắc chung

Agent chính đóng vai **điều phối (coordinator)** — giữ ngữ cảnh gọn, không tự mở hàng chục ảnh trang gốc hay tự viết toàn bộ bản dịch/HTML; thay vào đó chia tài liệu thành các khúc (chunks) cân bằng `<= 20` trang để mỗi subagent làm việc trong một ngữ cảnh sạch hoàn toàn (fresh context window):

- **Truyền `<WORKDIR>` và `<PDF_PATH>` vào mọi brief:** Vì mỗi subagent có thư mục làm việc mặc định riêng (separate default cwd), Agent chính chạy `pwd` lấy đường dẫn tuyệt đối `<WORKDIR>` ở đầu quy trình và ghi rõ cả `<WORKDIR>` lẫn `<PDF_PATH>` (từ dòng `Resolved PDF -> ...` ở Bước 1) vào brief của từng subagent. `<PDF_PATH>` chỉ dùng làm tham số cho lệnh `render`; subagent **không** tự mở đọc tệp PDF gốc (sẽ nạp cả cuốn vào ngữ cảnh). Mọi lệnh bash của subagent **bắt buộc** bắt đầu bằng `cd '<WORKDIR>' && ...`, và mọi tệp đọc/ghi dùng đường dẫn dưới `<WORKDIR>/...`.
- **Luôn tạo subagent MỚI cho mỗi khúc:** Tuyệt đối **không tái sử dụng (do not reuse)** subagent đã chạy xong khúc trước cho khúc sau, để ngữ cảnh mỗi khúc luôn sạch như trang đầu.
- **Báo cáo ngắn gọn 2–3 dòng:** Yêu cầu mỗi subagent chỉ trả về đường dẫn tệp đã ghi, khoảng trang, trạng thái OK/lỗi — **không** dán nội dung bản dịch hay HTML vào câu trả lời gửi về Agent chính.
- **Cập nhật tiến độ ngắn gọn cho người dùng (1 dòng kèm bước tiếp theo, không dừng lượt):** Vì thao tác bên trong subagent bị ẩn trên màn hình chính, ở mỗi mốc chuyển pha/khúc (sau `plan-chunks`, sau mỗi khúc dịch `k/K`, sau `check-chunks`, sau khi xong Bước 2.5 nếu bật, sau khi chốt Global CSS, sau khi xong các khúc layout và trước khi chạy đóng gói Bước 4), Agent chính xuất **1 dòng tiến độ ngắn bằng tiếng Việt ngay trong cùng lượt gọi công cụ/subagent tiếp theo** (vd: *"Hoàn tất dịch Khúc 1/3 (trang 1–20). Đang dịch Khúc 2/3 (trang 21–40)..."*; *"Đã chốt giao diện chung. Đang dựng bố cục song song Khúc 1–3..."*). **Tuyệt đối không** dừng lượt hay hỏi xác nhận sau dòng tiến độ — luôn gọi ngay bước kế tiếp trong cùng lượt đó.
- **Dự phòng khi 1 khúc lỗi/timeout:** Chỉ chạy lại đúng khúc đó, giữ nguyên các khúc đã xong; hoặc chia đôi: giao 2 subagent mới nối tiếp nhau, mỗi subagent một nửa khoảng trang, cùng ghi nối vào đúng `chunk_XX.md` (Pha Layout: `chunk_XX_sections.html`). **Không** chạy lại `plan-chunks` (đổi cách chia sẽ làm lệch các khúc đã xong).
- **Làm tiếp khi phiên bị gián đoạn (hết hạn mức, lỗi giữa chừng):** nếu `work/chunks/plan.json` vẫn còn thì **không** chạy lại `extract` hay `plan-chunks`. Ở Pha Dịch, chạy `check-chunks`: lệnh liệt kê mọi khúc thiếu hoặc rỗng trang, chỉ giao lại đúng các khúc đó (giữ nguyên khúc đã đủ và `work/glossary.md`). Nếu đã có `work/theme_head.html`, giữ nguyên tệp này và các `chunk_XX_sections.html` đã có, chạy thẳng lệnh Bước 4: lỗi lắp ghép sẽ chỉ ra đúng khúc còn thiếu để giao lại.

---

## 1. Lập kế hoạch khúc (`plan-chunks`)

Ngay sau khi Bước 1 (`extract`) hoàn tất và báo `total_pages > 35`, lấy `<WORKDIR>` từ `pwd` và tách `manifest.json` thành các khúc cân bằng `<= 20` trang:

```bash
python3 -B scripts/extract_pdf_assets.py plan-chunks --manifest 'work/assets/manifest.json' --out-dir 'work/chunks' --max-pages 20 --pdf '<PDF_PATH>'
```

- **Contract `plan-chunks`:** `--manifest` *(mặc định `work/assets/manifest.json`)*, `--out-dir` *(mặc định `work/chunks`)*, `--max-pages <int>` *(`5–50`, mặc định `20`)*, `--pdf <PDF_PATH>` *(luôn truyền)*: ghi thêm `work/chunks/chunk_XX.pdf` cho mỗi khúc, gồm đúng các trang của khúc **cộng 1 trang kế tiếp chỉ để đọc** (trừ khúc cuối); `plan.json` ghi `pdf_file` và `lookahead_page` cho từng khúc. Lệnh từ chối PDF khác tệp đã `extract`. Ghi `work/chunks/plan.json` và `work/chunks/chunk_XX_manifest.json` (chỉ chứa hình/trang scan/manual-crop thuộc đúng khoảng trang của khúc đó) rồi in bảng tóm tắt các khúc ra stdout.

---

## 2. Pha Dịch (tuần tự từng khúc — sequential chunks — để nối thông `work/glossary.md`)

- Giao từng khúc `chunk_01` → `chunk_02` → … **tuần tự (sequentially)** (khúc trước hoàn tất mới tạo subagent mới cho khúc sau) để nối thông (append cumulatively) `work/glossary.md`.
- Mỗi **Subagent Dịch** thực hiện trong ngữ cảnh sạch (fresh context window):
  1. Đọc trực tiếp `<WORKDIR>/skills/user/skill-luka-loop/si_translation.md` ([si_translation.md](./si_translation.md)) và `<WORKDIR>/work/chunks/chunk_XX_manifest.json`, rồi đọc PDF riêng của khúc `<WORKDIR>/work/chunks/chunk_XX.pdf`: trang 1 của tệp = trang gốc `start_page`; nếu có `lookahead_page`, trang cuối của tệp là trang gốc đó, chỉ đọc để nối câu (Bước 3), **không dịch**. Số trong `<!-- p:N -->` luôn là **số trang gốc**, không phải số trang trong `chunk_XX.pdf`.
  2. Mở xem ảnh hình tách được của khúc mình (`<WORKDIR>/work/assets/<figures[].file>`). Chỉ render ảnh trang khi cần `page_png` để cắt lại hình (tự chạy `cd '<WORKDIR>' && python3 -B scripts/extract_pdf_assets.py render --pdf '<PDF_PATH>' --out-dir 'work/pages' --pages '<p>'`; giữ nguyên ảnh `work/pages/` để Pha Layout dùng lại — Pha Layout tự render phần còn lại). Nếu ảnh Nhóm B trong khúc bị sót hoặc cắt hỏng rõ ràng (thiếu hình, mất nhãn trục/chú giải, dính chữ ngoài hình) — **KHÔNG** cắt tay cho sơ đồ Nhóm A — ghi mảng JSON vào `<WORKDIR>/work/chunks/chunk_XX_crop_spec.json` (mỗi phần tử gồm `page_png`, `box` `[x0, y0, x1, y1]` chuẩn hóa `0.0–1.0`, `out_name`, `auto_trim: true`), chạy `cd '<WORKDIR>' && python3 -B scripts/extract_pdf_assets.py crop --spec 'work/chunks/chunk_XX_crop_spec.json' --out-dir 'work/assets'`, mở xem ảnh vừa cắt rồi dùng `out_name` mới.
  3. **Nối thuật ngữ & ngữ cảnh ranh giới khúc — gối đầu 1 trang (1-page read-only boundary overlap, no duplicate translation):**
     - *Khúc 1:* tạo mới `<WORKDIR>/work/glossary.md` theo Mục 3 của [si_translation.md](./si_translation.md).
     - *Từ Khúc 2 trở đi — nhìn lùi (lookback):* đọc `<WORKDIR>/work/glossary.md` (ghi nối thêm thuật ngữ mới phát sinh, không sửa đè mục cũ) và đọc **~20 dòng cuối của `chunk_{XX-1}.md`** để giữ liền mạch văn phong, đại từ và mục đang viết dở; nếu cuối khúc trước có `<!-- cont -->` hoặc bảng vắt trang, mở xem lại ảnh `work/pages/page_<start_page - 1>.png` (render đúng trang đó nếu chưa có) và ghép theo mảnh câu nối (carry-over fragment) Agent chính chuyển sang.
     - *Mọi khúc trừ khúc cuối — nhìn tới (forward lookahead):* nếu cuối trang `end_page` kết thúc giữa chừng một câu hoặc bảng vắt sang trang `end_page + 1`, đọc **trang cuối của `chunk_XX.pdf`** (trang gốc `lookahead_page` = `end_page + 1`) để dịch trọn câu gốc, đặt mảnh đầu + `<!-- cont -->` vào cuối `end_page` (**tuyệt đối không** ghi `<!-- p:end_page+1 -->` vào `chunk_XX.md`), và gửi kèm 1 dòng mảnh câu nối tiếp (carry-over fragment) sang trang `end_page + 1` trong báo cáo ngắn trả về Agent chính để truyền sang khúc kế tiếp.
  4. Ghi bản dịch khúc ra `<WORKDIR>/work/chunks/chunk_XX.md` đúng chuẩn Mục 4 của [si_translation.md](./si_translation.md) (khúc `<= 6` trang ghi 1 lần; khúc `> 6` trang **ghi nối dần** theo từng lô `5–6` trang): đủ cặp `<!-- p:N --> ... <!-- /p:N -->` cho mọi trang của khúc, dịch đầy đủ **100% nội dung** (mọi đoạn văn, phụ lục, bảng biểu và trọn vẹn `References` kèm DOI/URL — **tuyệt đối không tóm tắt hay rút gọn `...`**), không viết mô tả CSS/màu sắc/pixel.
- Sau khi khúc cuối hoàn tất, Agent chính chạy lệnh kiểm tra toàn vẹn Pha Dịch:

```bash
python3 -B scripts/extract_pdf_assets.py check-chunks --plan 'work/chunks/plan.json' --glossary 'work/glossary.md'
```

- **Contract `check-chunks`:** `--plan` *(mặc định `work/chunks/plan.json`)*, `--glossary` *(mặc định `work/glossary.md`)*. In 2 dòng: `[CHUNKS MD PASS] Chunks: <K>/<K> | Pages: <N>/<N> | Has LaTeX: yes|no | Fig-label blocks: <M> | Glossary entries: <G>` và `Sample pages for Global CSS (<S> pages): <p1> (first), <p2> (body), ...` (tự chọn tối thiểu `10` trang tiêu biểu rải đều trên toàn tài liệu theo nội dung thật để Mục 4a mở xem đúng đích danh). Khi `Fig-label blocks > 0`, lệnh tự xuất thêm `work/chunks/fig_labels.json` (danh sách `{file, page, chunk_id, labels}` trích từ mọi `chunk_XX.md`) và in dòng thứ 3 `Figure labels index (<F> figures, optional Step 2.5): work/chunks/fig_labels.json` để Mục 3 chia lô ảnh mà không cần mở đọc lại các `chunk_XX.md`. Nếu báo thiếu/rỗng trang ở khúc nào, gọi sửa cục bộ đúng khúc đó rồi chạy lại `check-chunks`.

---

## 3. Bước 2.5 — Dịch chữ trên ảnh (chỉ khi người dùng bật)

**Nếu người dùng KHÔNG yêu cầu dịch ảnh → bỏ qua hoàn toàn Mục 3** (không nạp `si_figure.md`, không đọc `fig_labels.json`) và đi thẳng sang Mục 4. Chỉ khi người dùng bật công tắc dịch ảnh và `check-chunks` báo `Fig-label blocks > 0` (đã xuất `work/chunks/fig_labels.json`):
1. **Chuẩn bị (Agent chính chạy 1 lần):** Nạp [si_figure.md](./si_figure.md) bằng `get_skill_resources` (để tệp có sẵn trên đĩa tại `<WORKDIR>/skills/user/skill-luka-loop/si_figure.md`) và chạy `python3 -B scripts/translate_figure.py check` 1 lần (nếu thiếu thư viện thì bỏ qua Bước 2.5 như chuẩn cũ). Chia `<F>` mục của `work/chunks/fig_labels.json` (số `<F>` lấy từ dòng `Figure labels index (<F> figures, ...)` của `check-chunks`) thành từng lô **`6–8` mục liền nhau theo số thứ tự** (vd mục `1–8`, `9–16`…) — **không** mở đọc tệp này ở Agent chính (mỗi subagent tự đọc đúng các mục của lô mình).
2. **Chạy song song cuốn chiếu (rolling concurrency pool, max 3–4 active subagents):** Khởi chạy tối đa **3–4 subagent mới** cùng lúc (1 lô `6–8` ảnh / subagent mới; subagent nào xong trước thì mở ngay lô kế tiếp — an toàn song song vì mỗi ảnh ghi ra `_ocr.json`/`_spec.json`/`_vi.png` riêng). Mỗi **Subagent Dịch ảnh** thực hiện trong ngữ cảnh sạch (fresh context window):
   1. Đọc trực tiếp `<WORKDIR>/skills/user/skill-luka-loop/si_figure.md` ([si_figure.md](./si_figure.md)), `<WORKDIR>/work/chunks/fig_labels.json` (chỉ lấy đúng các mục thuộc lô mình được giao, theo số thứ tự; mục nào thiếu tên tệp `"file": null` hoặc tệp không tồn tại trong `work/assets/` thì bỏ qua, giữ ảnh gốc kèm `<span class="fig-labels">`) và `<WORKDIR>/work/glossary.md` (nếu có).
   2. Thực hiện đúng quy trình trong [si_figure.md](./si_figure.md) cho từng ảnh của lô: mọi lệnh bash bắt buộc bắt đầu bằng `cd '<WORKDIR>' && ...` (chạy `ocr` → lập `work/<fig>_spec.json` bám sát `[FIG-LABELS]` & `work/glossary.md` → chạy `apply` → mở xem ảnh `<fig>_vi.png` kết hợp đọc `WARN item #...`, tối đa `3` lần `apply`/ảnh).
   3. **Không tự ghi `work/translated_figs.json`** (tránh nhiều subagent ghi đè lẫn nhau). Trả về báo cáo ngắn 2–3 dòng liệt kê rõ: các ảnh **đạt chuẩn** (`<fig>.png -> <fig>_vi.png`) và các ảnh **giữ gốc/bỏ qua** (`<fig>.png`) kèm lý do ngắn.
3. **Tổng hợp (chỉ Agent chính ghi 1 lần duy nhất):** Sau khi toàn bộ các lô hoàn tất, Agent chính gộp báo cáo từ các subagent và ghi 1 tệp duy nhất `work/translated_figs.json` theo dạng `{"translated": {"fig_p5_1.png": "fig_p5_1_vi.png", ...}, "kept_original": ["fig_p9_2.png", ...]}` để Pha Layout ở Mục 4b ánh xạ chính xác không nhầm tên tệp.

---

## 4. Pha Dựng Layout (chốt khung 1 lần → chạy song song cuốn chiếu / rolling concurrency pool)

### 4a. Chốt Global CSS (`work/theme_head.html`)
- Nạp [si_layout.md](./si_layout.md) bằng `get_skill_resources` (để tệp có sẵn trên đĩa tại `<WORKDIR>/skills/user/skill-luka-loop/si_layout.md`), rồi mở xem toàn bộ các ảnh trang mẫu tiêu biểu (representative sample pages) do `check-chunks` liệt kê ở dòng `Sample pages for Global CSS` (tối thiểu `10` trang rải đều từ đầu, giữa đến cuối toàn bộ tài liệu gồm trang đầu, thân bài, bảng, hình/sơ đồ, callout, công thức/chú thích và phần cuối; mở song song `1–2` lượt, `5` ảnh/lượt; tự `render` các trang chưa có trong `work/pages/` bằng một lệnh `--pages 'p1,p2,...'`).
- Ghi **1 tệp duy nhất** `work/theme_head.html` chứa trọn `<!DOCTYPE html>` đến hết `</head>`:
  - Global CSS chuẩn Mục 2 của [si_layout.md](./si_layout.md) (font `'Inter'`, `html { font-size: 18px; }`, `--page-width` và `--page-pad-x` chọn theo bố cục thân bài chính, bảng biến màu `--doc-*`, và hệ thống class dùng chung — shared design tokens & classes — cho toàn tài liệu). Với các class đặc thù định nghĩa thêm (hộp ví dụ, nhãn chương, kiểu bảng…), ghi kèm 1 dòng comment CSS ngắn (`/* ... */`) ngay trên class để mọi Subagent Layout ở Mục 4b dùng đồng bộ.
  - Nhúng đúng 1 thẻ `<script id="MathJax-script" ...>` bản `3.2.2` nếu `check-chunks` báo `Has LaTeX: yes`.
  - **Không** viết nội dung trong `<body>`.

### 4b. Dựng từng khúc song song cuốn chiếu (rolling concurrency pool, max 3–4 active subagents)
- Khởi chạy đồng thời tối đa **3–4 subagent mới** cho 3–4 khúc đầu; **bất kỳ subagent nào hoàn tất trước thì tạo ngay 1 subagent mới** cho khúc kế tiếp cho đến hết (không chờ xong cả đợt 4 mới mở khúc tiếp).
- Mỗi **Subagent Layout** thực hiện trong ngữ cảnh sạch (fresh context window):
  1. Đọc trực tiếp `<WORKDIR>/skills/user/skill-luka-loop/si_layout.md`, `<WORKDIR>/work/theme_head.html`, `<WORKDIR>/work/chunks/chunk_XX.md`, `<WORKDIR>/work/chunks/chunk_XX_manifest.json` (và `<WORKDIR>/work/translated_figs.json` nếu có: ảnh có tên trong `"translated"` nhúng đúng tệp đích `src="assets/<tên_vi>"` và bỏ `<span class="fig-labels">`; ảnh còn lại giữ `src="assets/<tên_gốc>"` kèm `<span class="fig-labels">`).
  2. Mở xem lại ảnh `work/pages/page_<p>.png` đúng khoảng trang của khúc (tự chạy `cd '<WORKDIR>' && python3 -B scripts/extract_pdf_assets.py render --pdf '<PDF_PATH>' --out-dir 'work/pages' --pages '<p1>-<p2>'` nếu chưa có) rồi đối chiếu từng trang theo từng cụm `3–4` trang ngay trước khi viết HTML cho cụm đó.
  3. Ghi `<WORKDIR>/work/chunks/chunk_XX_sections.html` (khúc `<= 6` trang ghi 1 lần; khúc `> 6` trang **ghi nối dần** theo từng cụm `3–4` trang ngay sau khi mở xem ảnh của cụm đó):
     - **Chỉ chứa mảnh HTML (HTML fragment only):** chỉ gồm các khối `<section id="pdf-page-N" class="pdf-page" data-page="N">...</section>` đúng thứ tự trang của khúc, cùng CSS cục bộ cô lập theo trang (page-scoped `<style>` using `#pdf-page-N ...` selectors only) nếu cần — **không** viết `<!DOCTYPE>`, `<html>`, `<head>`, `<body>`.
     - *Câu vắt qua ranh giới giữa hai khúc:* giữ nguyên mạch vắt trang (`</p>` cuối trang trước, `<p style="text-indent: 0;">` đầu trang sau, xóa `<!-- cont -->`; không kéo chữ sang khúc khác để các khúc chạy song song độc lập).

---

## 5. Lắp ghép, Auto-QA & Đóng gói (Bước 4)

Sau khi toàn bộ các `chunk_XX_sections.html` hoàn tất, Agent chính chạy đúng 1 lệnh Bước 4 trong [`SKILL.md`](./SKILL.md):

```bash
python3 -B scripts/pack_html.py --head 'work/theme_head.html' --plan 'work/chunks/plan.json' --out 'artifacts/file_generation/ttl=63d/output/<ten_file_goc>_layout_vi.html' --clean-dir 'work'
```

- Công cụ tự lắp ghép các khúc ra `work/draft.html`, tự chuyển (hoist) các khối `<style>` scoped `#pdf-page-N` lên `<head>`, kiểm đủ trang `1..total_pages`, chặn trang bị tụt `> 60%` số từ so với `chunk_XX.md` (severe content drop guard), chạy trọn bộ 9 mục Auto-QA, nhúng Base64 và tự dọn sạch `work/`.
- Nếu fail: lỗi lắp ghép nêu đúng tệp khúc và trang (`chunk_XX_sections.html`, `pdf-page-N`), sửa cục bộ khúc đó. Lỗi Auto-QA không nêu trang thì tìm bằng `grep -n` trong `work/draft.html` (vừa được lắp ghép, **không** mở đọc cả tệp) để biết `pdf-page-N`, rồi sửa đúng `chunk_XX_sections.html` chứa trang đó; lỗi trong `<head>` (cỡ chữ gốc, font, MathJax) sửa ở `work/theme_head.html`. **Không sửa `work/draft.html`**: tệp này được lắp ghép lại mỗi lần chạy. Sửa xong chạy lại đúng lệnh trên. Xong thì trả lời người dùng đúng theo **Quy tắc phản hồi sau khi hoàn tất** ở Bước 4 của [`SKILL.md`](./SKILL.md).
