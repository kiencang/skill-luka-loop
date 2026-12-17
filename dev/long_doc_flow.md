# Luồng dịch tài liệu dài (chế độ subagent)

Tài liệu cho người phát triển: mô tả luồng dịch PDF dài của skill đang chạy thế nào, bám theo chỉ dẫn (`SKILL.md`, `si_long_doc.md`) và mã thực tế (`scripts/luka/chunk_ops.py`, `packager.py`, `_pymupdf_compat.py`). Tệp này nằm trong `dev/` nên không vào gói zip; Agent của Gemini Task không đọc nó.

Khi sửa luồng này, cập nhật cả tệp này.

## 1. Khi nào chạy

| Điều kiện (sau Bước 1 `extract`) | Luồng |
|---|---|
| `total_pages <= 35`, hoặc môi trường không có subagent | Luồng trực tiếp: Bước 2 → 4 trong `SKILL.md`, một Agent làm hết, ra `work/translated.md` và `work/draft.html` |
| `35 < total_pages <= 500` và có subagent | **Chế độ tài liệu dài**: Agent chính nạp `si_long_doc.md` một lần và điều phối subagent theo khúc |
| `> 500` trang hoặc `> 1.000` hình | `extract` báo vượt giới hạn an toàn → chuyển Luồng A (chia sách theo chương, `si_split.md`), rồi dịch từng chương |

Ngưỡng 35 trang và cỡ khúc tối đa 20 trang là riêng của skill này (Luka-Loop và Max dùng số khác, có chủ ý).

## 2. Các vai và ai ghi tệp nào

| Vai | Ngữ cảnh | Ghi |
|---|---|---|
| **Agent chính (coordinator)** | Giữ gọn: không tự dịch, không tự dựng HTML, không mở hàng chục ảnh trang | `work/chunks/plan.json` (qua `plan-chunks`), `work/theme_head.html`, `work/translated_figs.json`; gửi brief mẫu, không chuyển nội dung nào giữa các khúc |
| **Subagent Dịch** (1 subagent mới / khúc, chạy **tuần tự**) | Sạch: `si_translation.md` + manifest khúc + PDF khúc + trang cuối khúc trước | `work/chunks/chunk_XX.md`, ghi nối `work/glossary.md`, `chunk_XX_carry.md` (nếu có câu vắt sang khúc sau) |
| **Subagent Dịch ảnh** (tùy chọn, 1 / lô `fig_batch_XX.json` tối đa 8 ảnh, **song song** tối đa 3–4) | Sạch: `si_figure.md` + tệp lô của mình + `glossary.md` | `work/<fig>_ocr.json`, `_spec.json`, `_vi.png` (riêng cho từng ảnh) |
| **Subagent Layout** (1 / khúc, **song song cuốn chiếu** tối đa 3–4) | Sạch: `si_layout.md` + `theme_head.html` + `chunk_XX.md` + ảnh trang | `work/chunks/chunk_XX_sections.html` |
| **Python** (`extract_pdf_assets.py`, `pack_html.py`) | — | Kế hoạch khúc, PDF khúc, kiểm tra, lắp ghép `work/draft.html`, Auto-QA, tệp HTML cuối |

Quy tắc chung (đầu `si_long_doc.md`):

- **Subagent không đọc `si_long_doc.md`.** Quy tắc chỉ tới được subagent qua brief, nên mỗi mục 2, 3, 4b có một khối *Brief mẫu* mà Agent chính gửi **nguyên văn**, chỉ thay `<WORKDIR>`, `<PDF_PATH>`, `<XX>` (hoặc `<BATCH_FILE>`). Mọi đường dẫn khác subagent tự lấy trong `chunk_XX_manifest.json`.
- Agent chính lấy `<WORKDIR>` bằng `pwd`; mọi lệnh của subagent bắt đầu bằng `cd '<WORKDIR>' && ...`, vì mỗi subagent có thư mục mặc định riêng.
- `<PDF_PATH>` (dòng `Resolved PDF -> ...` của Bước 1) **chỉ** dùng làm tham số cho lệnh `render`; subagent không tự mở đọc PDF gốc.
- Luôn tạo subagent **mới** cho mỗi khúc, không dùng lại.
- Subagent chỉ báo 2–3 dòng (tệp đã ghi, khoảng trang, OK/lỗi), không dán nội dung.
- Ở mỗi mốc, Agent chính in 1 dòng tiến độ tiếng Việt rồi gọi bước tiếp ngay trong cùng lượt, không dừng hỏi.

## 3. Tệp trong `work/`

| Tệp | Do ai tạo | Dùng ở |
|---|---|---|
| `work/assets/manifest.json`, `work/assets/fig_*.png` | `extract` (Bước 1) | Mọi pha |
| `work/chunks/plan.json` | `plan-chunks` | `check-chunks`, `pack_html.py --plan`, Agent chính |
| `work/chunks/chunk_XX_manifest.json` | `plan-chunks` | Subagent Dịch, Subagent Layout (mọi đường dẫn của khúc và hai khúc kề) |
| `work/chunks/chunk_XX.pdf` | `plan-chunks --pdf` | Subagent Dịch |
| `work/chunks/chunk_XX.md` | Subagent Dịch | `check-chunks`, Subagent Layout, kiểm tra tụt chữ khi lắp ghép |
| `work/glossary.md` | Subagent Dịch (khúc 1 tạo, các khúc sau ghi nối) | Các khúc dịch sau, Subagent Dịch ảnh |
| `work/chunks/chunk_XX_carry.md` | Subagent Dịch khúc XX (chỉ khi trang cuối dừng giữa câu) | Subagent Dịch khúc kế tiếp (`carry_in_file`) |
| `work/chunks/fig_labels.json` | `check-chunks` (khi có `[FIG-LABELS]`) | Tra cứu; không subagent nào phải đọc |
| `work/chunks/fig_batch_XX.json` | `check-chunks` | Mỗi Subagent Dịch ảnh đọc đúng 1 tệp |
| `work/translated_figs.json` | Agent chính (Bước 2.5) | Subagent Layout |
| `work/pages/page_<p>.png` | `render`, theo nhu cầu | Cắt hình (Pha Dịch), Global CSS, Layout |
| `work/theme_head.html` | Agent chính (Mục 4a) | Subagent Layout, lắp ghép |
| `work/chunks/chunk_XX_sections.html` | Subagent Layout | Lắp ghép |
| `work/draft.html` | `pack_html.py` (lắp ghép) | Auto-QA; **không sửa tay**, được ghi lại mỗi lần chạy |

`pack_html.py --clean-dir 'work'` xóa toàn bộ `work/` chỉ sau khi QA đạt và đã ghi tệp đích.

## 4. Từng bước

### Bước 0–1 (chung với luồng trực tiếp)

1. `get_skill_resources` một lần, gắn liên kết `scripts`, kiểm tra PyMuPDF (không có thì dùng bộ dự phòng pypdf + pdfplumber + Pillow + pdftoppm).
2. `extract --pdf '<input.pdf>' --out-dir 'work/assets'` → `manifest.json` (`pdf` là **tên tệp**, `total_pages`, `scanned_pages`, `manual_crop_pages`, `figures[]`), đồng thời đọc `si_translation.md` một lần.
3. Thấy `total_pages > 35` → nạp `si_long_doc.md` một lần.

### Mục 1 — Lập kế hoạch khúc (`plan-chunks`)

```bash
python3 -B scripts/extract_pdf_assets.py plan-chunks --manifest 'work/assets/manifest.json' --out-dir 'work/chunks' --max-pages 20 --pdf '<PDF_PATH>'
```

**Chia khúc cân bằng** (`_balanced_page_ranges`): số khúc `K = ceil(N / max_pages)`, mỗi khúc `floor(N / K)` trang, `N mod K` khúc đầu được thêm 1 trang. Không bao giờ có khúc cuối lẻ loi:

| Tổng trang | Các khúc |
|---|---|
| 36 | 18 + 18 |
| 41 | 14 + 14 + 13 |
| 55 | 19 + 18 + 18 |
| 60 | 20 + 20 + 20 |
| 100 | 5 × 20 |
| 500 | 25 × 20 |

**Kiểm tra đầu vào:** `--max-pages` trong `5–50`; `total_pages` trong `1–500`; `figures`, `scanned_pages`, `manual_crop_pages` phải là danh sách; mọi đường dẫn nằm dưới thư mục làm việc, không qua symlink/junction.

**Đầu ra:**

- `chunk_XX_manifest.json`: hình, trang scan, trang cắt tay thuộc khoảng trang của khúc; `chunk_index`, `chunk_count`, `start_page`, `end_page`, `pdf_file`, `lookahead_page`; và đường dẫn `md_file`, `html_file`, `prev_md_file` (bản dịch khúc trước), `carry_in_file` (`chunk_{XX-1}_carry.md`), `carry_out_file` (`chunk_XX_carry.md`). Trường không áp dụng là `null` (khúc đầu không có `prev_md_file`/`carry_in_file`, khúc cuối không có `carry_out_file`/`lookahead_page`). Đây là tệp duy nhất subagent cần để biết mọi đường dẫn. Tên khúc đánh số tối thiểu 2 chữ số (`chunk_01`…).
- `plan.json`: `version`, `pdf`, `dpi`, `total_pages`, `max_pages_per_chunk`, `work_dir`, `manifest`, `draft_html` (`work/draft.html`) và `chunks[]`, mỗi khúc có `id`, `start_page`, `end_page`, `pages`, `page_count`, `manifest_file`, `md_file`, `html_file`, `figure_count`, `scanned_pages`, `manual_crop_pages`, `pdf_file`, `lookahead_page`.
- Với `--pdf`: `chunk_XX.pdf` = các trang của khúc **cộng trang `end_page + 1`** (trừ khúc cuối), ghi vào `lookahead_page`. Ví dụ 41 trang: `chunk_01.pdf` chứa trang gốc 1–15 (15 là trang nhìn tới), `chunk_02.pdf` 15–29, `chunk_03.pdf` 29–41.
  - Lệnh từ chối PDF khác tệp đã `extract`: khác tên với `manifest.json` → `is not the PDF manifest.json was extracted from`; khác số trang → `--pdf has X pages but manifest.json has total_pages=Y`. Từ chối cả PDF có mật khẩu và đường dẫn là link.
  - Trang được chép **không kèm link và annotation** (`links=False, annots=False`): subagent chỉ cần nội dung trang. Với pypdf, chép kèm annotation từng kéo theo cả cuốn vào mỗi khúc (khúc 16–29 MB thay vì 1–4 MB).
- Stdout: `Planned <K> chunks for <N> pages (max 20 pages/chunk) -> work/chunks/plan.json`, rồi mỗi khúc một dòng, vd `chunk_02: pages 15-28 (14p, 3 figs) -> md=... | html=... | pdf=work/chunks/chunk_02.pdf (pages 15-28, +p29 read-only)`.

`plan-chunks` là tất định: chạy lại cho cùng kết quả, ghi đè `plan.json`, manifest và PDF của khúc, nhưng không đụng `chunk_XX.md` hay `chunk_XX_sections.html`. Dù vậy chỉ dẫn **cấm chạy lại** khi đã có `plan.json` (xem mục 5).

Đo trên sách thật (2026-12-18): 83 / 298 / 383 trang tách thành 5 / 15 / 20 PDF khúc trong 0,9–1,7 s (PyMuPDF) hoặc 3,5–7,6 s (bộ dự phòng); tổng dung lượng xấp xỉ PDF gốc, khúc lớn nhất 2–4 MB.

### Mục 2 — Pha Dịch (tuần tự)

Các khúc dịch lần lượt `chunk_01 → chunk_02 → …`; khúc sau chỉ bắt đầu khi khúc trước xong, vì `glossary.md` và mảnh câu ở ranh giới phải có sẵn trên đĩa. Agent chính không chuyển nội dung gì giữa hai khúc.

Mỗi Subagent Dịch (theo brief mẫu của Mục 2):

1. Đọc `si_translation.md`, `chunk_XX_manifest.json` (hiểu `work/translated.md` là `md_file`), rồi `pdf_file`. Trang 1 của tệp là trang gốc `start_page`; nếu có `lookahead_page`, trang cuối của tệp là trang đó, **chỉ đọc để nối câu, không dịch**. Số trong `<!-- p:N -->` luôn là số trang gốc.
2. Mở xem các ảnh hình đã tách của khúc. Trang trong `scanned_pages` hoặc `manual_crop_pages` (hình chưa được tách), và hình Nhóm B bị sót hay cắt hỏng: render đúng trang đó, ghi `work/chunks/chunk_XX_crop_spec.json`, chạy `crop`, mở xem ảnh vừa cắt (không cắt sơ đồ Nhóm A). Quy tắc này vốn ở Phụ lục `SKILL.md`, mà subagent không đọc, nên được chép vào brief. Pha Dịch không render trang nào khác; Pha Layout tự render phần còn thiếu.
3. **Thuật ngữ:** khúc 1 tạo `work/glossary.md` (theo Mục 3 của `si_translation.md`); các khúc sau đọc và chỉ ghi nối thuật ngữ mới, không sửa mục cũ.
4. **Ranh giới khúc** (không dịch trùng trang nào):
   - *Nhìn lùi* (từ khúc 2): đọc đúng khối trang cuối `<!-- p:start_page-1 --> … <!-- /p:start_page-1 -->` của `prev_md_file` (tìm bằng `grep -n`, chỉ đọc đoạn đó) để giữ văn phong, đại từ, thuật ngữ, mục đang dở; bảng vắt trang thì khối này đã có dòng tiêu đề bảng bằng tiếng Việt. Không xem ảnh trang trước.
   - *Mảnh câu vào*: nếu `carry_in_file` tồn tại, trang `start_page` mở đầu (sau `[HEADER]` nếu có) bằng `<!-- cont -->` + **nguyên văn** tệp đó, rồi dịch tiếp từ sau câu ấy.
   - *Nhìn tới* (mọi khúc trừ khúc cuối): nếu trang `end_page` dừng giữa câu, đọc trang cuối của `pdf_file` (trang gốc `end_page + 1`), dịch trọn câu, đặt mảnh đầu + `<!-- cont -->` cuối trang `end_page`, **không** ghi `<!-- p:end_page+1 -->`, và ghi phần tiếng Việt còn lại (chỉ chữ, không thẻ) vào `carry_out_file`. Không có câu vắt thì xóa `carry_out_file` cũ nếu còn.
   - Mảnh câu nằm trên đĩa nên vẫn còn khi phiên bị gián đoạn, và khúc sau nhận đúng nguyên văn, không qua tay Agent chính.
5. Ghi `md_file` theo Mục 4 của `si_translation.md`: khúc `<= 6` trang ghi một lần, dài hơn thì ghi nối từng lô 5–6 trang; đủ cặp `<!-- p:N --> … <!-- /p:N -->` cho mọi trang, dịch đủ 100%.
6. Báo 2–3 dòng: `md_file`, khoảng trang, OK/lỗi, có ghi `carry_out_file` hay không.

### Kiểm tra Pha Dịch (`check-chunks`)

```bash
python3 -B scripts/extract_pdf_assets.py check-chunks --plan 'work/chunks/plan.json' --glossary 'work/glossary.md'
```

1. Kiểm tra `plan.json`: khúc liên tục từ trang 1 đến `total_pages`, `id` không trùng, có `md_file`/`html_file`.
2. Với mỗi khúc (`_parse_md_pages`), gom **mọi** lỗi của mọi khúc rồi mới báo một lần:
   - thiếu tệp `chunk_XX.md`;
   - thẻ trang mở mà không đóng, đóng lạc, đóng sai số, trang trùng;
   - trang ngoài khoảng của khúc (`unexpected page markers outside …`): bắt trường hợp lỡ dịch trang nhìn tới hoặc đánh số theo PDF khúc;
   - thiếu trang, sai thứ tự, trang rỗng.
3. Mối nối câu vắt ở mỗi ranh giới khúc (`_check_chunk_seams`). Trang `end_page` của khúc trước "kết thúc bằng `<!-- cont -->`" nếu thẻ đứng cuối sau khi bỏ các khối `[FN]`/`[FOOTER]` ở đuôi; trang `start_page` của khúc sau "mở bằng `<!-- cont -->`" nếu thẻ đứng đầu sau khi bỏ `[HEADER]`. Thẻ `cont` giữa hai trang trong cùng một khúc không bị kiểm ở đây.
   - Khúc trước có `cont`, khúc sau không → **lỗi**, giao lại khúc sau; nếu `chunk_XX_carry.md` thiếu hoặc rỗng thì thông báo bảo dịch lại khúc trước trước (để có tệp mảnh câu), rồi mới tới khúc sau.
   - Khúc sau có `cont`, khúc trước không → **lỗi**, giao lại khúc sau (bỏ qua tệp mảnh câu cũ nếu còn).
   - Cả hai có `cont` → mối nối đủ, kể cả khi không còn tệp mảnh câu. Nếu tệp còn mà chữ sau `cont` ở khúc sau không bắt đầu bằng đúng nội dung tệp (so sau khi gộp khoảng trắng) → chỉ **cảnh báo**, in `[CHUNKS MD WARN] …` ngay sau dòng PASS và trả về trong `seam_warnings`.
   - Không bên nào có `cont` → bỏ qua, tệp mảnh câu còn sót cũng vô hại.
4. Đạt thì in:
   - `[CHUNKS MD PASS] Chunks: K/K | Pages: N/N | Has LaTeX: yes|no | Fig-label blocks: M | Glossary entries: G`
   - `Sample pages for Global CSS (S pages): …`: ít nhất 10 trang (`_select_css_sample_pages`): trang đầu, trang thân bài đầu tiên có `>= 80` từ, trang đầu tiên có bảng / hình / callout / công thức khối / chú thích, trang cuối, rồi lấp các khoảng trống lớn nhất (ưu tiên trang `>= 50` từ gần giữa khoảng).
   - Nếu có `[FIG-LABELS]`: ghi `work/chunks/fig_labels.json` (`{count, figures: [{file, page, chunk_id, labels}]}`) và in `Figure labels index (F figures, optional Step 2.5): …`. Không có thì xóa tệp cũ nếu còn.
   - Chia các mục có tệp ảnh thật trong `<work_dir>/assets/` thành lô cân bằng `<= 8` (`_write_fig_batches`, cùng công thức với chia khúc; vd 18 ảnh → 6 + 6 + 6): ghi `work/chunks/fig_batch_XX.json` (`{batch, batch_count, figures: [...]}`), xóa tệp lô cũ trước, rồi in `Figure batches for Step 2.5 (B batches, <= 8 figures each[; n left out: no image file in assets/]): work/chunks/fig_batch_01.json .. fig_batch_B.json` hoặc `Figure batches for Step 2.5: none`. Mục bị để ngoài (`"file": null` hoặc không có tệp) giữ ảnh gốc kèm `fig-labels`.
5. Lỗi thì Agent chính giao sửa đúng khúc bị nêu rồi chạy lại `check-chunks`.

### Mục 3 — Bước 2.5: dịch chữ trên ảnh (chỉ khi người dùng bật)

Tắt (mặc định) thì bỏ hẳn. Bật và `check-chunks` in dòng `Figure batches for Step 2.5 (B batches, ...)`:

1. Agent chính nạp `si_figure.md`, chạy `translate_figure.py check` một lần. Mỗi `fig_batch_XX.json` là một lô; Agent chính **không** mở các tệp lô.
2. Tối đa 3–4 subagent song song cuốn chiếu, mỗi subagent một lô (brief mẫu của Mục 3, thay `<BATCH_FILE>`): đọc `si_figure.md`, tệp lô của mình và `glossary.md`; mỗi ảnh chạy `ocr` → viết spec → `apply`, tối đa 3 lần `apply`; báo ảnh đạt / giữ gốc. Không ghi `translated_figs.json`.
3. Agent chính gộp báo cáo, ghi **một lần** `work/translated_figs.json` (`{"translated": {...}, "kept_original": [...]}`).

### Mục 4a — Chốt Global CSS (`work/theme_head.html`)

Agent chính nạp `si_layout.md`, mở xem các trang mẫu do `check-chunks` liệt kê (render các trang chưa có bằng một lệnh `--pages 'p1,p2,...'`, mở 5 ảnh mỗi lượt), rồi ghi **một** tệp từ `<!DOCTYPE html>` đến `</head>`: Global CSS (Inter, `html { font-size: 18px; }`, `--page-width`, `--page-pad-x`, bảng màu `--doc-*`, class dùng chung kèm comment), thẻ MathJax 3.2.2 nếu `Has LaTeX: yes`. Không có nội dung `<body>`.

### Mục 4b — Dựng layout từng khúc (song song cuốn chiếu)

Chạy tối đa 3–4 Subagent Layout cùng lúc; xong khúc nào thì mở ngay khúc kế tiếp. Mỗi subagent (theo brief mẫu của Mục 4b):

1. Đọc `si_layout.md`, `theme_head.html`, `chunk_XX_manifest.json`, `md_file`, và `translated_figs.json` nếu có: ảnh đã dịch dùng `src="assets/<tên_vi>"`, bỏ `fig-labels`; ảnh còn lại giữ `src="assets/<tên_gốc>"` kèm `<span class="fig-labels">`.
2. Áp dụng `si_layout.md` với các điều chỉnh của chế độ khúc (vì `si_layout.md` viết cho luồng một Agent): `translated.md` là `md_file`, `draft.html` là `html_file`; **không sửa** `theme_head.html` (các subagent chạy song song sẽ ghi đè nhau), kiểu riêng đặt trong `<style>` chỉ dùng `#pdf-page-N`; không viết `<head>`/`<body>`/MathJax; Mục 5 của `si_layout.md` chỉ rà các trang của khúc; không chạy `pack_html.py`.
3. Mở ảnh trang của khúc theo cụm 3–4 trang (render nếu chưa có) và đối chiếu ngay trước khi viết HTML cụm đó. Bước nhìn trang gốc này là bắt buộc, không bỏ để tiết kiệm token.
4. Ghi `html_file` (nối dần theo cụm nếu khúc > 6 trang): **chỉ** các `<section id="pdf-page-N" class="pdf-page" data-page="N">` đúng thứ tự, kèm `<style>` cục bộ chỉ dùng bộ chọn `#pdf-page-N …` nếu cần; không có `<!DOCTYPE>`, `<html>`, `<head>`, `<body>`. Câu vắt qua ranh giới khúc giữ nguyên chỗ ngắt (`</p>` cuối trang trước, `<p style="text-indent: 0;">` đầu trang sau, bỏ `<!-- cont -->`), không kéo chữ sang khúc khác, để các khúc độc lập khi chạy song song.

### Mục 5 — Lắp ghép, Auto-QA, đóng gói

```bash
python3 -B scripts/pack_html.py --head 'work/theme_head.html' --plan 'work/chunks/plan.json' --out 'artifacts/file_generation/ttl=63d/output/<ten>_layout_vi.html' --clean-dir 'work'
```

1. **Lắp ghép** (`assemble_html_from_chunks`), gom mọi lỗi rồi báo một lần, mỗi lỗi nêu đúng tệp khúc và trang:
   - tệp khúc thiếu; có `<!DOCTYPE>`/`<html>`/`<head>`/`<body>`; `<style>` hay `<section>` không đóng; section lồng nhau;
   - trang trùng, thiếu, ngoài khoảng, sai thứ tự;
   - **tụt chữ nặng**: trang có `>= 40` từ trong `chunk_XX.md` mà HTML còn dưới 40% số từ đó;
   - tổng thể phải đúng trang `1..total_pages`.

   Đạt thì: phần đầu của `theme_head.html` (tới trước `</head>`) + mọi `<style>` cục bộ được chuyển lên `<head>` + `</head><body>` + các mảnh section nối nhau → ghi `work/draft.html`, in `Assembled K chunks (N pages) -> work/draft.html`.
2. **Đóng gói** (`packager.py`, dùng chung với luồng trực tiếp): nhúng ảnh Base64 (nén JPEG/co ảnh theo `--jpeg-quality`, `--max-width`), chèn script chặn link trong công thức MathJax nếu có, chèn script in theo kích thước trang (`print_fit.py`; tắt mọi `@media print`), chạy 9 mục Auto-QA, thêm CSP, ghi tệp đích (tự đánh số `_2`, `_3` nếu trùng), rồi mới xóa `work/`.
3. **QA trượt:** không tạo tệp đích, giữ nguyên `work/`. Lỗi lắp ghép nêu sẵn khúc và trang. Lỗi Auto-QA không nêu trang thì `grep -n` trong `work/draft.html` (không mở đọc cả tệp) để biết `pdf-page-N`, rồi sửa `chunk_XX_sections.html` chứa trang đó; lỗi ở `<head>` sửa trong `theme_head.html`. Sửa xong chạy lại đúng lệnh trên.

## 5. Lỗi giữa chừng và làm tiếp

- **Một khúc lỗi hoặc timeout:** chỉ làm lại khúc đó (brief mẫu mới), giữ nguyên các khúc đã xong. Hoặc chia đôi: 2 subagent mới nối tiếp nhau, mỗi subagent nửa khoảng trang (ghi vào cuối brief mẫu), cùng ghi nối vào đúng `chunk_XX.md` (Pha Layout: `chunk_XX_sections.html`). Ở Pha Dịch chỉ nửa đầu đọc `carry_in_file`, chỉ nửa sau ghi `carry_out_file`; nửa sau nhìn lùi bằng khối trang cuối của chính `chunk_XX.md`.
- **Không chạy lại `plan-chunks`**: đổi `--max-pages` hay chạy với manifest khác sẽ làm lệch các khúc đã xong.
- **Phiên bị gián đoạn**, còn `work/chunks/plan.json`: không chạy lại `extract` hay `plan-chunks`.
  - Pha Dịch: `check-chunks` liệt kê mọi khúc thiếu hoặc rỗng trang; chỉ giao lại các khúc đó, giữ `glossary.md` và các `chunk_XX_carry.md`.
  - Đã có `theme_head.html`: chạy thẳng lệnh đóng gói; lỗi lắp ghép chỉ ra đúng khúc còn thiếu.

## 6. Chi phí và những chỗ đã tối ưu

- **PDF:** Subagent Dịch chỉ đọc `chunk_XX.pdf` (tối đa 21 trang), không nạp cả cuốn; `<PDF_PATH>` chỉ là tham số cho `render`.
- **Ảnh trang:** render theo nhu cầu, không render lại trang đã có (`render` luôn ghi đè nếu gọi lại, nên chỉ dẫn yêu cầu kiểm tra trước). Pha Dịch chỉ render khi cần cắt hình; Global CSS render các trang mẫu; Pha Layout render phần còn lại theo khúc.
- **Agent chính:** không đọc `chunk_XX.md`, `fig_labels.json`, tệp lô ảnh hay `draft.html` trọn vẹn; dùng số liệu stdout và `grep -n`. Không chuyển mảnh câu giữa các khúc.
- **Brief:** brief mẫu tốn khoảng 1–1,5 nghìn token đầu ra mỗi subagent, rẻ hơn để subagent đọc cả `si_long_doc.md` (~21 KB) và không mất quy tắc như khi Agent chính tự tóm tắt.
- **Subagent Dịch ảnh:** chỉ đọc tệp lô của mình (tối đa 8 mục), không đọc cả `fig_labels.json`.
- **Nhìn lùi:** đọc đúng một khối trang Markdown, không xem ảnh trang trước.
- **Phần đọc được giữ lại vì chất lượng:** mỗi Subagent Dịch đọc trọn `si_translation.md` (33 KB), mỗi Subagent Layout đọc trọn `si_layout.md` (40 KB); Subagent Dịch và Dịch ảnh đọc trọn `glossary.md`; Subagent Layout mở ảnh trang theo cụm.
- **Lỗi được gom:** `check-chunks` và lắp ghép báo hết lỗi một lần, tránh vòng sửa–chạy lại từng lỗi.
- **Song song:** Pha Dịch tuần tự (glossary và mảnh câu nối); Bước 2.5 và Pha Layout song song 3–4 subagent.

## 7. Hằng số và giới hạn

| Hằng số | Giá trị | Ở đâu |
|---|---|---|
| Ngưỡng bật chế độ dài | `> 35` trang | `SKILL.md`, `si_long_doc.md` |
| Cỡ khúc mặc định / cho phép | `20` / `5–50` trang | `DEFAULT_MAX_CHUNK_PAGES`, `MIN_/MAX_CHUNK_PAGES` |
| Tổng trang tối đa | `500` | `MAX_TOTAL_PAGES` (`chunk_ops`), `MAX_PDF_PAGES` (`render`) |
| Kích thước tối đa `manifest.json` / `plan.json` | 10 MB | `MAX_CHUNK_JSON_BYTES` |
| Kích thước tối đa 1 tệp khúc `.md` / `.html`, glossary | 32 MB | `MAX_CHUNK_TEXT_BYTES` |
| Kiểm tra tụt chữ | trang `>= 40` từ, HTML `< 40%` là lỗi | `MIN_MD_WORDS_FOR_DROP_CHECK`, `MIN_HTML_WORD_RATIO` |
| Số trang mẫu Global CSS | tối thiểu `10` | `MIN_CSS_SAMPLE_PAGES` |
| Subagent song song (Bước 2.5, Layout) | `3–4` | `si_long_doc.md` |
| Lô ảnh Bước 2.5 | tối đa `8` ảnh, cân bằng | `FIG_BATCH_MAX` |
| Lô ghi nối: dịch / layout | `5–6` / `3–4` trang | `si_long_doc.md` |

## 8. Bản đồ mã

| Việc | Hàm / tệp |
|---|---|
| Lệnh `plan-chunks`, `check-chunks` | `scripts/extract_pdf_assets.py` → `scripts/luka/extract_assets.py` (`_run_plan_chunks`, `_run_check_chunks`) |
| Chia khúc, PDF khúc | `chunk_ops.plan_chunks`, `_balanced_page_ranges`, `_open_source_pdf`, `_write_chunk_pdf` |
| Chép trang với bộ dự phòng | `_pymupdf_compat.Document.insert_pdf` (không link: `add_page` bỏ `/Annots`, `/B`; có link: `PdfWriter.append`) |
| Kiểm tra Markdown khúc | `chunk_ops.check_md_chunks`, `_parse_md_pages`, `_select_css_sample_pages`, `_extract_page_fig_labels`, `_write_fig_batches` |
| Lắp ghép HTML | `chunk_ops.assemble_html_from_chunks`, `_ChunkHtmlInspector`, `_split_theme_head` |
| Đóng gói, Auto-QA | `scripts/pack_html.py` → `extract_assets.py` → `packager.py`, `html_qa.py`, `print_fit.py` |
| Test | `tests/test_chunk_ops.py` (gồm `TestPlanChunksPdf`), `tests/test_compat_pages.py` (`TestInsertPdfCopiesOnlyThePart`) |
