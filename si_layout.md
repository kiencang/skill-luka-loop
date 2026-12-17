# Bộ Quy tắc Tái Tạo Thiết Kế & Dàn Trang HTML/CSS (`skill-luka-loop` — Pha Thiết Kế)

> Tài liệu chuyên trách **Typography & Bảo toàn Thiết kế Từng Trang** cho Bước 3 & Bước 4 của skill [`skill-luka-loop`](./SKILL.md). Đọc file này ngay khi bắt đầu Bước 3 để dựng `work/draft.html` từ `work/translated.md`, PDF gốc, `manifest.json` và ảnh tách ra từ file PDF.

---

## 1. Vai trò & Thứ tự Ưu tiên Thiết kế

Bạn là **Senior Layout Engineer & Typographer**. Với bản dịch đã hoàn chỉnh ở `work/translated.md`, nhiệm vụ của bạn ở pha này là tái tạo giao diện HTML/CSS **trung thực tối đa với cấu trúc thị giác từng trang của PDF gốc**, đồng thời giữ khả năng đọc sắc nét trên màn hình máy tính và xuất bản đẹp sang PDF.

**Thứ tự ưu tiên (khi có xung đột ở Pha 3):**
1. **KHÔNG MẤT NỘI DUNG / KHÔNG CẮT CHỮ:** Tiếng Việt dài hơn tiếng Anh `~15–25%` → không bao giờ ép `height` cứng + `overflow: hidden` làm mất chữ; mọi trang `.pdf-page` phải co giãn chiều cao tự nhiên (`height: auto`).
2. **BẢO TOÀN CẤU TRÚC THỊ GIÁC GỐC:** Giữ đúng số cột, phân vùng trái/phải, bảng biểu phức tạp, hộp callout, màu sắc/nhấn mạnh, đường kẻ và vị trí hình ảnh của từng trang PDF.
3. **KHẢ NĂNG ĐỌC TỐI ƯU & KHÔNG TRÀN NGANG:** Thân bài mặc định `18px` bằng font sans-serif `Inter` (kèm fallback hệ thống), chống tràn ngang container.

---

## 2. Quy chuẩn Font chữ & Global CSS (Đặt trong `<head>` của `work/draft.html`)

### 2.1 Quy tắc một Font Sans-serif Thống nhất
- **Font chính (`--font-sans`):** Bắt buộc ưu tiên **`'Inter'`** (hỗ trợ dấu tiếng Việt sắc nét, gọn bề ngang giúp văn bản tiếng Việt dễ nằm gọn trong các cột/hộp hẹp của thiết kế gốc, đủ `font-weight` `400–800` và `tabular-nums` căn thẳng số liệu; nạp qua `@import` duy nhất ở Mục 2.4) kèm fallback hệ thống Windows/offline **`'Segoe UI', Roboto, 'Noto Sans', Arial, sans-serif`**.
- **Font monospace (cho code/mã số):** `'JetBrains Mono', Consolas, 'Courier New', monospace`.
- **Không sao chép/mô phỏng font của bản gốc:** Kể cả khi PDF gốc dùng font có chân (serif), chữ thư pháp hay font trang trí, **mọi** văn bản trong `work/draft.html` (thân bài, tiêu đề, bảng, chú thích, callout) vẫn dùng `--font-sans` (Inter). Không khai báo `font-family` nào khác ngoài `--font-sans` và `--font-mono`, ngoại trừ class `.cjk` có sẵn ở Mục 2.4 cho đoạn chữ Trung/Nhật/Hàn mà Inter không có: bọc đoạn đó trong `<span class="cjk" lang="zh|ja|ko">` để trình duyệt chọn đúng kiểu chữ. Muốn gợi lại sự khác biệt của bản gốc thì chỉ dùng cỡ chữ, độ đậm, nghiêng hoặc màu.
- **Cỡ chữ thân bài mặc định:** **`18px`** (`1rem` trên `html`), `line-height: 1.6`.
  - *Thành phần phụ đọc theo câu/đoạn:* Hạ có kiểm soát trong **`14px–16.5px`** (`0.78rem–0.92rem`) tại bảng thông thường, `figcaption`, `.table-note`, `footnotes` và `running-header` để giữ tỷ lệ học thuật và bảo đảm dấu thanh kép tiếng Việt sắc nét.
  - *Ngoại lệ cực hẹp (chỉ khi thực sự cần):* Nhãn ngắn trong sơ đồ Nhóm A chật, `badge`/tag, `running-header` dài hoặc bảng quá nhiều cột (7+ cột) khi `14px` vẫn tràn vỡ có thể hạ xuống **`12px–13.5px`** (`0.67rem–0.75rem`, ưu tiên `rem` để tự co đúng tỷ lệ khi xuất PDF) — **tuyệt đối không hạ dưới `12px`** (tương đương sàn `7pt` khi in, trừ `<sup>`/`<sub>`) và **không dùng cho văn xuôi nhiều dòng**.

### 2.2 Khung Giấy Từng Trang (class `.pdf-page`) & Chiều rộng Linh hoạt (`740px–1000px`)
- Toàn bộ tài liệu đặt trên nền ngoài trung tính nhẹ (vd `#eef2f6`), mỗi trang PDF gốc được dựng thành **một khung giấy riêng biệt**:
  `<section id="pdf-page-N" class="pdf-page" data-page="N">...</section>` *(với `N = 1, 2, ...`)*.
- **Độ rộng `--page-width` & lề ngang `--page-pad-x`:** Ở cỡ chữ mặc định `18px` (`Inter`), văn bản 1 cột đọc dễ chịu nhất khi **bề rộng vùng chữ thực** (`--page-width - 2 × --page-pad-x`) nằm quanh **`640px–680px`** (`~72–80` ký tự/dòng). Chọn 1 cặp giá trị ở `:root` theo bố cục chủ đạo của PDF gốc:

  | Bố cục chủ đạo của PDF gốc | `--page-width` | `--page-pad-x` | Lề in `@page` |
  | :--- | :---: | :---: | :---: |
  | **1 cột tiêu chuẩn** *(sách, giáo trình, báo cáo văn xuôi, kể cả có bảng 3–5 cột)* | `760px–780px` *(hoặc `740px`)* | `48px–56px` | `12mm 16mm` |
  | **1 cột có cột lề phụ (`sidebar`/margin notes) hoặc nhiều bảng rất rộng (`6+` cột)** | `820px–860px` | `44px–48px` | `10mm 14mm` |
  | **2–3 cột, bài báo khoa học 2 cột, brochure, slide ngang 16:9** | `920px–1000px` *(tối đa `1000px`)* | `36px–44px` | `10mm 12mm` |

  - **Chống mở rộng nhầm tài liệu 1 cột:** Không kéo `--page-width` của cả tài liệu 1 cột lên `>= 840px` chỉ vì có một vài bảng nhiều cột; thay vào đó giữ trang gọn ở `760px–780px` và bọc riêng bảng đó bằng `.table-wrapper` hoặc hạ cỡ chữ bảng xuống `0.85rem`.
  - **Ngoại lệ nới rộng TỪNG TRANG cho sơ đồ (`.page-wide`):** chỉ trang mà nội dung chính là một sơ đồ Nhóm A dựng lại cần thêm bề ngang (có `>= 3` ô/cột xếp cạnh nhau, làn song song hoặc dòng thời gian ngang, mà ở bề rộng chuẩn các ô bị ép thành cột chữ hẹp hay lệch hàng) mới được gắn thêm lớp: `<section id="pdf-page-N" class="pdf-page page-wide">`, Global CSS khai báo một lần `.pdf-page.page-wide { --page-width: 960px; --page-pad-x: 40px; }` (**trần cứng `1000px`**). **Mọi trang khác BẮT BUỘC giữ `--page-width` chung của tài liệu** — không gắn `.page-wide` cho trang văn xuôi, trang chỉ có bảng (bảng rộng xử lý theo ý trên; bảng in xoay ngang dùng `.page-landscape` ở ý ngay dưới), trang có hình ảnh `<img>`, hay để "cho thoáng". Không đặt `--page-width` riêng bằng `style` trên từng `<section>`.
  - **Ngoại lệ trang bảng khổ ngang (`.page-landscape`):** chỉ dùng khi bảng trong PDF gốc được **in xoay 90°** trên trang dọc (chữ trong bảng chạy dọc theo chiều cao trang: tác giả thiết kế bảng cho khổ ngang rồi xoay để vừa trang tạp chí), hoặc **chính trang gốc là khổ ngang** (rộng hơn cao) và nội dung chính là bảng. Gắn `<section id="pdf-page-N" class="pdf-page page-landscape">` cho đúng các trang đó, kể cả các trang "(tiếp theo)" của cùng bảng; lớp này có sẵn trong Base CSS (Mục 2.4): `--page-width: 1300px` (gần tỷ lệ A4 ngang), bảng giữ bề rộng tối thiểu và cuộn ngang trên màn hình hẹp, khi in tự chuyển sang trang A4 ngang. Không dùng cho bảng nhiều cột in thẳng bình thường (xử lý bằng `.table-wrapper`/hạ cỡ chữ như trên), cho sơ đồ (dùng `.page-wide`) hay trang văn xuôi.
- **Chiều cao linh hoạt (`height: auto`):** Base CSS đặt sàn chiều cao trên màn hình (`--page-min-height`: `800px`, trang ngang `600px`) để trang trắng hay trang ít dòng không co thành dải mỏng; nội dung dài vẫn tự giãn (`height: auto`), bản in không bị ảnh hưởng. **TUYỆT ĐỐI KHÔNG** đặt `height` cố định kèm `overflow: hidden`. Trang gốc để trắng vẫn dựng thành một `<section class="pdf-page">`, chỉ ghi một dòng chú thích mờ "(Trang này để trống trong bản gốc.)", không bỏ trang.

### 2.3 Chiến lược CSS 2 Tầng (Chống Lặp CSS — Tiết Kiệm Token & Cô Lập Trang)
1. **Tầng 1 — Global CSS (`<style>` đầu `<head>`):** Phân tích tổng quan PDF để định nghĩa **một lần duy nhất** bảng biến màu gốc (`--doc-paper`, `--doc-ink`, `--doc-muted`, `--doc-primary`, `--doc-accent`, `--doc-surface`, `--doc-border`), cỡ chữ, tỷ lệ tiêu đề (`h1`, `h2`, `h3` khớp tỷ lệ tài liệu gốc), `.pdf-page`, `.multi-column-flow`, `.col-grid`, `.academic-table` / `.grid-table`, `.callout`, `.running-header`, `.footnotes`, `<hr>`, `.cjk` và `@media print`.
2. **Tầng 2 — Scoped CSS từng trang (`#pdf-page-N ...` hoặc `style="..."` nội tuyến):** Trong từng trang `<section id="pdf-page-N">`, tái sử dụng tối đa class Global CSS ở trên, **chỉ dùng bộ chọn `#pdf-page-N ...` hoặc `style="..."` nội tuyến** cho bố cục/màu sắc đặc thù riêng của trang đó (như trang bìa, banner màu, lưới bất đối xứng `grid-template-columns`, vị trí ảnh/hộp đặc biệt) — đảm bảo trang này hoàn toàn không ghi đè làm hỏng trang khác. Lưới 2 cột đều cho dải có hình/bảng trong cột thì dùng lại `.col-grid` của Tầng 1, không tự đặt thêm class lưới dùng chung khác.

### 2.4 Base CSS khởi tạo (Tùy biến biến màu & `--page-width` theo PDF gốc)
```css
@import url('https://fonts.googleapis.com/css2?family=Inter:ital,opsz,wght@0,14..32,400..800;1,14..32,400..700&display=swap');

:root {
    --font-sans: 'Inter', 'Segoe UI', Roboto, 'Noto Sans', Arial, sans-serif;
    --font-mono: 'JetBrains Mono', Consolas, 'Courier New', monospace;
    --page-width: 780px;       /* CHỌN THEO MỤC 2.2: 1 cột = 760–780px | 1 cột bảng rộng/sidebar = 820–860px | 2–3 cột / slide ngang = 920–1000px */
    --page-pad-x: 52px;        /* 1 cột = 48–56px (vùng chữ ~650–680px) | 1 cột bảng rộng = 44–48px | 2–3 cột = 36–44px */
    --page-min-height: 800px;  /* sàn chiều cao trang trên màn hình: trang trắng/ít dòng không co thành dải mỏng */
    --doc-canvas: #eef2f6;
    --doc-paper: #ffffff;
    --doc-surface: #f8fafc;
    --doc-ink: #1e293b;
    --doc-heading: #0f172a;
    --doc-muted: #475569;
    --doc-primary: #1d4ed8;    /* Chỉnh theo màu chủ đạo của PDF gốc */
    --doc-accent: #0369a1;
    --doc-border: #cbd5e1;
}

*, *::before, *::after { box-sizing: border-box; }

html { font-size: 18px; }      /* Gốc 1rem = 18px (khi in = 10.5pt) để mọi thành phần rem co đúng tỷ lệ */

body {
    margin: 0;
    padding: 28px 16px;
    background-color: var(--doc-canvas);
    color: var(--doc-ink);
    font-family: var(--font-sans);
    font-size: 1rem;
    line-height: 1.6;
    overflow-wrap: break-word;
}

/* Khung trang (page container) — chiều cao linh hoạt */
.pdf-page {
    width: 100%;
    max-width: var(--page-width);
    height: auto;
    margin: 0 auto 28px;
    padding: 40px var(--page-pad-x);
    background-color: var(--doc-paper);
    border: 1px solid #dbe2ea;
    border-radius: 6px;
    box-shadow: 0 4px 18px rgba(15, 23, 42, 0.08);
}
@media screen { .pdf-page { min-height: var(--page-min-height); } } /* chỉ trên màn hình; bản in giữ nguyên */

h1, h2, h3, h4, h5, h6 {
    color: var(--doc-heading);
    line-height: 1.28;
    margin-top: 1.2em;
    margin-bottom: 0.5em;
    break-after: avoid;
    page-break-after: avoid;
}

.pdf-page > :first-child { margin-top: 0; }
p { margin: 0 0 0.85em; }

/* Tiêu đề lặp & số trang in gọn nhẹ từng trang */
.running-header {
    font-size: 0.78rem;
    color: #64748b;
    border-bottom: 1px solid #e2e8f0;
    padding-bottom: 6px;
    margin-bottom: 20px;
    display: flex;
    justify-content: space-between;
    gap: 12px;
    font-style: italic;
}
.running-header > :last-child, .page-footer > :last-child { flex-shrink: 0; white-space: nowrap; }

/* Văn bản dàn nhiều cột liên tục (continuous multi-column flow) */
.multi-column-flow { column-gap: 28px; column-fill: balance; orphans: 2; widows: 2; }
.cols-2 { columns: 2; }
.cols-3 { columns: 3; }
.col-rule { column-rule: 1px solid var(--doc-border); }
.span-all { column-span: all; }

/* Lưới 2 cột cố định — CHỈ cho dải có hình/bảng nằm gọn trong một cột (Mục 3.1) */
.col-grid { display: grid; grid-template-columns: 1fr 1fr; column-gap: 28px; align-items: start; }
.col-grid > * { min-width: 0; }

/* Hình ảnh & Chú thích */
img, svg { max-width: 100%; height: auto; object-fit: contain; display: block; margin: 0 auto; border-radius: 4px; }
figure { margin: 1.1rem 0; break-inside: avoid; page-break-inside: avoid; }
figcaption { font-size: 0.88rem; color: var(--doc-muted); line-height: 1.45; margin-top: 0.45rem; }
.fig-labels { display: block; font-style: italic; margin-top: 0.25rem; }
td img, th img { margin: 0.2rem auto; }

/* Bảng biểu học thuật & bảng lưới */
.table-wrapper { width: 100%; overflow-x: auto; margin: 1rem 0; -webkit-overflow-scrolling: touch; }
table { width: 100%; border-collapse: collapse; font-size: 0.9rem; margin: 1rem 0; font-variant-numeric: tabular-nums; }
.table-wrapper > table { margin: 0; }
tr { break-inside: avoid; page-break-inside: avoid; }
th, td { border: 1px solid var(--doc-border); padding: 7px 10px; text-align: left; vertical-align: top; }
th { background-color: #f1f5f9; font-weight: 600; color: var(--doc-heading); }
table.academic-table th, table.academic-table td { border-left: none; border-right: none; }
table.academic-table thead th { background: transparent; border-top: 2px solid var(--doc-heading); border-bottom: 1.5px solid var(--doc-heading); }
table.academic-table tbody tr:last-child td { border-bottom: 2px solid var(--doc-heading); }
tr.summary-row td { font-weight: 700; background-color: var(--doc-surface); border-top: 1.5px solid var(--doc-heading); }
.ws-nowrap { white-space: nowrap; }
.num { text-align: right; font-variant-numeric: tabular-nums; }
.table-note { font-size: 0.85rem; color: var(--doc-muted); margin-top: 0.35rem; break-before: avoid; page-break-before: avoid; }
/* Trang bảng khổ ngang — CHỈ cho bảng in xoay 90° hoặc trang gốc khổ ngang có bảng (Mục 2.2) */
.pdf-page.page-landscape { --page-width: 1300px; --page-pad-x: 40px; --page-min-height: 600px; }
@media screen { .pdf-page.page-landscape .table-wrapper > table { min-width: 1100px; } }

/* Hộp Callout / Định lý */
.callout {
    border: 1px solid #e2e8f0;
    border-left: 4px solid var(--doc-primary);
    background-color: var(--doc-surface);
    border-radius: 6px;
    padding: 12px 16px;
    margin: 1rem 0;
    break-inside: avoid;
    page-break-inside: avoid;
}

/* Footnotes cuối trang & Đường kẻ & CJK */
.footnotes {
    margin-top: 20px;
    padding-top: 10px;
    border-top: 1px solid var(--doc-border);
    font-size: 0.84rem;
    color: var(--doc-muted);
    line-height: 1.45;
}

.footnotes p { margin: 3px 0; }
ul.ref-list { list-style: none; padding-left: 0; }
ul.ref-list li { padding-left: 2em; text-indent: -2em; margin-bottom: 0.55em; overflow-wrap: anywhere; }
.cjk { font-family: 'Microsoft YaHei', 'Yu Gothic', 'Malgun Gothic', 'Noto Sans CJK SC', sans-serif; }
.cjk:lang(ja) { font-family: 'Yu Gothic', Meiryo, 'Noto Sans CJK JP', sans-serif; }
.cjk:lang(ko) { font-family: 'Malgun Gothic', 'Noto Sans CJK KR', sans-serif; }
pre { background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 12px; overflow-x: auto; font-size: 0.88rem; }
code { font-family: var(--font-mono); font-size: 0.88em; background: #f1f5f9; padding: 1px 4px; border-radius: 3px; }
pre code { background: transparent; padding: 0; font-size: 1em; }

/* Công thức toán đánh số & chống thanh cuộn dọc thừa */
.eq-row { display: flex; align-items: center; gap: 12px; margin: 12px 0; break-inside: avoid; page-break-inside: avoid; }
.eq-main { flex: 1; min-width: 0; text-align: center; overflow-x: auto; overflow-y: hidden; padding: 4px 0; }
.eq-main mjx-container { margin: 0 !important; }
.eq-num { flex-shrink: 0; font-size: 0.9rem; color: var(--doc-muted); white-space: nowrap; }

/* An toàn xuất PDF */
@media print {
    @page { size: A4; margin: 12mm 16mm; } /* 1 cột: 12mm 16mm | 1 cột bảng rộng: 10mm 14mm | 2–3 cột: 10mm 12mm */
    @page landscape { size: A4 landscape; margin: 10mm 12mm; } /* chỉ các trang .page-landscape in khổ ngang */
    html { font-size: 10.5pt; }
    body { background: #ffffff !important; padding: 0 !important; }
    figure img { max-height: 82vh; }
    .eq-main { overflow: visible !important; }
    .pdf-page {
        width: 100% !important;
        max-width: 100% !important;
        margin: 0 0 12mm !important;
        padding: 0 !important;
        border: none !important;
        box-shadow: none !important;
        border-radius: 0 !important;
    }
    .pdf-page.print-break-after { break-after: page; page-break-after: always; }
    .pdf-page.page-landscape { page: landscape; }
}
```
*(Lưu ý `@media print` & responsive: Nếu toàn bộ PDF gốc là slide/infographic khổ ngang, đổi thành `@page { size: A4 landscape; margin: 8mm 10mm; }`. Mọi media query responsive cho màn hình nhỏ **BẮT BUỘC** viết `@media screen and (max-width: ...)` — **TUYỆT ĐỐI KHÔNG** viết `@media (max-width: ...)` thiếu `screen and`, vì vùng in giấy A4 dọc chỉ rộng ~`703px` khiến trình duyệt kích hoạt nhầm bố cục 1 cột di động và phá vỡ lưới cột/thẻ KPI/lề bên khi xuất PDF. Chỉ gắn class `print-break-after` cho các trang ít chữ chắc chắn nằm gọn trong 1 trang giấy như trang bìa hoặc từng slide, tránh tạo trang thừa 1–2 dòng khi trang văn bản tiếng Việt dài ra.)*

---

## 3. Quy tắc Dàn Trang Theo Cấu Trúc Gốc

1. **Chia cột: Cột liên tục hay Lưới — xét xem trong cột có hình/bảng hay không:**
   - **Tách dải (horizontal band) trước:** Hình, bảng hoặc tiêu đề **vắt ngang toàn bộ bề rộng các cột** (span all columns) nằm ngoài khối cột (hoặc dùng `.span-all` bên trong cột liên tục). Một trang có thể gồm nhiều dải chồng lên nhau (vd dải trên chữ 2 cột có hình trong cột, giữa là hình vắt ngang, dải dưới chỉ có chữ) — **áp hai luật dưới đây riêng cho từng dải**, không quyết theo cả trang.
   - **Dải chỉ có chữ (không có hình/bảng nằm gọn trong một cột) → BẮT BUỘC cột liên tục (CSS multi-column layout):** Viết toàn bộ nội dung dải theo đúng thứ tự đọc vào **1 khối** `.multi-column-flow.cols-2` (hoặc `.cols-3`; thêm `.col-rule` nếu bản gốc có đường kẻ dọc ngăn cột — vertical column divider) để trình duyệt tự ngắt cột và cân bằng chiều cao. **Không** giữ chỗ ngắt cột của bản gốc — chữ tiếng Việt dài hơn nên chỗ ngắt luôn dịch đi; tiêu đề mục trôi nhẹ lên/xuống so với bản gốc là chấp nhận được. **TUYỆT ĐỐI KHÔNG** dùng lưới cố định (fixed CSS Grid) cho dải chỉ có chữ: lưới không tự cân, một cột sẽ dài hẳn ra còn cột kia bỏ trống. Gắn `break-inside: avoid` cho callout/khối trích bên trong để không bị cắt làm đôi.
   - **Dải có hình hoặc bảng (có chú thích) nằm gọn trong một cột → lưới `.col-grid`:** Hình và bảng là **mốc cố định**, phải đứng đúng cột và đúng thứ tự trên–dưới như bản gốc (cột liên tục sẽ làm hình trôi theo chữ). Mỗi ô của lưới chứa đúng nội dung cột tương ứng của bản gốc. Nếu một đoạn văn vắt từ đáy cột trái sang đầu cột phải, **cắt đoạn văn đúng chỗ bản gốc cắt**: nửa đầu ở cuối ô trái, nửa sau là một `<p>` không thụt đầu dòng (`text-indent: 0`) ở đầu ô phải — **không** dời chỗ ngắt về đầu câu, đầu đoạn hay đầu mục để khỏi phải cắt. Hai cột lệch nhau phía dưới do tiếng Việt dài hơn là chấp nhận được.
   - Biểu tượng, logo, thẻ số chương bên lề và hình nhỏ không có chú thích **không** tính là hình khi áp hai luật trên.
   - **Khối độc lập đặt cạnh nhau (sidebar + thân bài, 2 card so sánh, 2 cột metadata, bố cục trang bìa/brochure, cột lệch tỷ lệ như 1/3–2/3):** Dùng **`CSS Grid` / `Flexbox`** viết riêng cho trang bằng `#pdf-page-N ...` hoặc `style="..."` (`display: grid; grid-template-columns: ...; gap: ...; align-items: start;`). Thêm `min-width: 0;` cho item bên trong Grid để bảng/ảnh không phá rộng cột.
   - **TUYỆT ĐỐI KHÔNG** dùng `<table>` để giả lập chia cột dàn trang.
2. **Câu văn nối từ trang nọ sang trang kia (cross-page split sentence — `<!-- cont -->`):**
   - Cặp dấu `<!-- cont -->` (cuối Trang `N` và đầu Trang `N+1`) đánh dấu một câu bị ngắt qua ranh giới giữa Trang `N` và Trang `N+1` trong bản gốc (không chèn tag này vào HTML đầu ra).
   - **Nếu phần còn lại của câu ở đầu Trang `N+1` ngắn** (chỉ còn vài từ đến khoảng một mệnh đề ngắn) và không kéo theo chú thích chân trang (`[FN]`) của Trang `N+1`: có thể kéo nốt phần cuối câu đó về cuối `<section id="pdf-page-N">` để câu kết thúc trọn vẹn trên cùng khung trang.
   - **Nếu phần còn lại dài hơn (hoặc cần giữ sát ranh giới trang gốc):** giữ nguyên mạch câu vắt qua hai trang — đóng `</p>` ở cuối Trang `N`, sang đầu Trang `N+1` mở `<p style="text-indent: 0;">` viết tiếp tự nhiên (giữ nguyên chữ thường nếu đang giữa câu). **Tuyệt đối không** tự chèn dấu `...` vào cuối trang trước hay đầu trang sau (dễ gây nhầm là lược bớt nội dung hoặc lẫn ký hiệu toán học).
3. **Thụt lề đầu dòng & Drop Caps:**
   - Chỉ áp dụng `text-indent: 1.5em` khi tài liệu gốc thực sự thụt đầu dòng từng đoạn. Nếu tái tạo Drop Caps (`float: left`), kiểm tra cẩn thận để không làm vỡ khoảng cách từ đầu tiên.
4. **Bảng biểu phức tạp:**
   - Hỗ trợ đầy đủ `<table>`, `<caption>`, `<thead>`, `<tbody>`, `<tfoot>`, `colspan`, `rowspan`, `academic-table` (3 đường kẻ học thuật) vs bảng lưới, `ws-nowrap` cho số/mã ngắn, `.num` căn phải cho cột số liệu.
   - **Độ rộng cột theo nội dung:** để trình duyệt tự chia cột (`table-layout: auto`, mặc định của Base CSS): cột nhiều chữ tự rộng, cột chỉ có "Có/Không" tự hẹp, và không cột nào hẹp hơn từ dài nhất trong cột nên tên riêng và thuật ngữ không bị cắt giữa chữ. **Không** dùng `table-layout: fixed` kèm `<colgroup>` chia % cho mọi cột ở bảng nhiều chữ; chỉ đặt `width`/`min-width` cho 1–2 cột khi bản gốc cho thấy rõ cột đó rộng hơn hẳn mà cách tự chia chưa đạt. Không dùng `word-break: break-all` hay `overflow-wrap: anywhere` trong ô bảng.
   - Nếu bảng quá nhiều cột có nguy cơ tràn ngang vượt `--page-width`, chủ động bọc riêng bảng đó trong `<div class="table-wrapper">` *(Auto-QA trong `scripts/pack_html.py` không ép bọc mọi bảng để bạn tự do giữ thiết kế bảng gọn)*.
   - **Bảng in xoay 90° trong bản gốc (rotated 90° / broadside table**, chữ chạy dọc trang) hoặc nằm trên trang gốc khổ ngang: **dựng bảng thẳng theo chiều đọc bình thường (render upright as a normal horizontal table**, không dùng `transform: rotate` hay `writing-mode`), đặt trong trang `.page-landscape` (Mục 2.2) và bọc `<div class="table-wrapper">`; bảng vắt nhiều trang thì mọi trang của bảng đều gắn `.page-landscape` và lặp `<thead>` như ý dưới.
   - **Bảng dài vắt qua trang:** Đóng `</table>` ở cuối `<section id="pdf-page-N">`, sang đầu `<section id="pdf-page-N+1">` mở bảng mới kèm lặp lại `<thead>` *(có thể ghi chú "Bảng X (tiếp theo)")*.
5. **Hộp Callout, Thơ ca, Footnotes, Running Header & Đường kẻ:**
   - **Callouts (Định lý, Định nghĩa, Cảnh báo):** Dùng `.callout` + `style="border-left-color: ...; background: ...;"` theo màu PDF gốc, thêm `<div style="text-align: right;">■</div>` cho ký hiệu kết thúc chứng minh nếu có.
   - **Thơ / Trích dẫn:** Dùng `<blockquote ...>` giữ nguyên xuống dòng từng câu thơ; câu đối song song dùng `display: flex; justify-content: space-around;`.
   - **`Running header` & `Footnotes`:** Đặt `.running-header` ở đỉnh trang và `.footnotes` ở đáy **đúng khung trang `.pdf-page` tương ứng** theo bản gốc.
   - **Đường kẻ trang trí:** Khớp kiểu gốc bằng `<hr style="width: 80px; border: 0; border-top: 1.5px solid ...; margin: 18px auto;">` (gạch ngắn căn giữa), vạch mảnh toàn trang, hoặc đường kẻ đôi (`border-top: 3px double ...`).
6. **MathJax & Công thức Toán học (An toàn tuyệt đối):**
   - Khi tài liệu có công thức `\( \)` / `\[ \]`, nhúng vào `<head>`:
     ```html
     <script id="MathJax-script" async src="https://cdn.jsdelivr.net/npm/mathjax@3.2.2/es5/tex-mml-chtml.js"></script>
     ```
   - Block math không đánh số đặt trong `<div class="eq-main" style="margin: 12px 0; break-inside: avoid;">\[ ... \]</div>`; với phương trình có đánh số `(1)`, `(4.3)`, **BẮT BUỘC** tách số hiệu bằng `<div class="eq-row"><div class="eq-main">\[ ... \]</div><span class="eq-num">(1)</span></div>` (không nhồi `\qquad (1)` vào trong LaTeX để số phương trình luôn thẳng hàng sát mép phải và không đội thừa bề rộng công thức). Chừa khoảng trắng quanh `<` và `>` trong LaTeX (`\( x < y \)`); **không** bọc LaTeX trong `<code>` hay `<pre>`.
   - **KHÔNG** định nghĩa macro LaTeX (`\newcommand`, `\renewcommand`, `\def`, `\let`, `\newenvironment`...): viết công thức đầy đủ (vd `\mathbb{R}`, không đặt `\R`) — Auto-QA từ chối mọi định nghĩa macro, cùng các lệnh riêng của MathJax `\mmlToken`, `\bbox` (đóng khung công thức dùng `\boxed{...}`) và `\require`; khi câu văn nhắc tên một lệnh LaTeX (vd `\url`), đặt tên lệnh đó trong `<code>`.
7. **Chuyển đổi sạch thẻ trung gian (intermediate tags) & Liên kết `References`:**
   - Thay thế trọn vẹn mọi tag tạm từ `work/translated.md` — **cả thẻ đơn lẫn cặp thẻ mở/đóng** (`<!-- p:N -->`/`<!-- /p:N -->`, `<!-- cont -->`, `[TBL-IMG:]`, `[HEADER]`/`[/HEADER]`, `[FOOTER]`/`[/FOOTER]`, `[FIG:]`/`[/FIG]`, `[FIG-LABELS]`/`[/FIG-LABELS]`, `[DIAGRAM-A]`/`[/DIAGRAM-A]`, `[CALLOUT]`/`[/CALLOUT]`, `[FN]`/`[/FN]`) — bằng cấu trúc HTML/CSS tương ứng; **tuyệt đối không để sót bất kỳ thẻ mở hay thẻ đóng thô nào trong `work/draft.html`**.
   - Với `References` / `Bibliography`: giữ nguyên phần nhận diện không dịch kèm định dạng in đậm/nghiêng gốc, dùng `ul.ref-list` nếu bản gốc thụt lề ngược (*hanging indent*), và chuyển mọi **URL / DOI** thành liên kết `<a href="..." target="_blank" rel="noopener">` nhấp được.

---

## 4. Khai thác `manifest.json` & Tái tạo Hình ảnh / Sơ đồ trên Từng Trang

1. **Áp dụng đúng thông tin từ `work/assets/manifest.json` (và ảnh cắt bằng `extract_pdf_assets.py crop`):**
   - Dùng đường dẫn tương đối `src="assets/<tên_file>.png"` và luôn viết `alt` tiếng Việt ngắn gọn cho ảnh. *(Lưu ý: ảnh cắt bằng `extract_pdf_assets.py crop` không tự ghi vào `manifest.json` — nhớ đối chiếu bổ sung đủ toàn bộ `out_name`.)*
   - **`box: [x0, y0, x1, y1]` (`0.0–1.0`):** Cực kỳ hữu ích cho bảo toàn thiết kế! Dùng trực tiếp tỷ lệ `x0, x1` để đặt ảnh đúng vùng trên trang:
     - Nằm gọn cột trái (`x1 <= 0.50`) / cột phải (`x0 >= 0.50`) / trải rộng (`x0 < 0.45 && x1 > 0.55`).
     - Có thể tính gần đúng tỷ lệ bề rộng hiển thị của ảnh (vd `width = (x1 - x0) * 100%`) để hình minh họa trên `.pdf-page` có kích thước tương xứng bản gốc (kết hợp `max-width: 100%`).
   - **Giữ đúng thứ tự trên–dưới:** Xếp ảnh chính xác thứ tự và đặt mỗi ảnh cạnh đúng đoạn/bước văn bản nằm ngang hàng với nó trong PDF gốc. Nếu hình có số/nhãn in sẵn (①, ②, *Step 3*, *(a)*…), mở xem ảnh để đọc nhãn và đối chiếu với vị trí trên trang gốc, tuyệt đối không suy thứ tự hay số bước từ tên tệp.
   - **`placement` (`"figure"` | `"table_cell"`):** Khi là `"table_cell"`, đặt `<img src="assets/..." alt="..." style="max-width: 140px;">` vào đúng ô `<td>` của hàng bảng khớp `context`. Khi là `"figure"`, bọc hình trong `<figure>...</figure>`. Chỉ thêm `<figcaption>` khi gốc có chú thích (lấy toàn văn từ `work/translated.md` / PDF gốc, không chép bản rút gọn `20` từ `...` trên stdout) hoặc khi ảnh có dòng nhãn `[FIG-LABELS]` (ý dưới); không tự bịa số hình hay chú thích.
   - **Nhãn chữ trên ảnh Nhóm B (`[FIG-LABELS] ... [/FIG-LABELS]`):** **Tuyệt đối không** dùng CSS (`position: absolute`, lớp phủ HTML…) đặt chữ dịch chồng lên `<img>` — lớp phủ CSS luôn xô lệch khi thu phóng/in. Thay vào đó:
      - **Mặc định (không bật Bước 2.5)** hoặc giữ ảnh gốc (nền ảnh chụp quá rối / môi trường thiếu thư viện): giữ `src="assets/<fig>.png"` và chuyển khối `[FIG-LABELS] ... [/FIG-LABELS]` thành `<span class="fig-labels">Nhãn trên hình: Time (s) → Thời gian (s); …</span>` đặt **cuối `<figcaption>`, ngay sau chú thích** (hình không có chú thích gốc nhưng có `[FIG-LABELS]` thì vẫn thêm `<figcaption>` chỉ chứa dòng này). Không có `[FIG-LABELS]` thì không thêm gì.
      - **Khi người dùng bật dịch ảnh** và ảnh đã được Việt hóa trực tiếp thành `assets/<fig>_vi.png` ở Bước 2.5 (`scripts/translate_figure.py`): nhúng `src="assets/<fig>_vi.png"` và **bỏ** `<span class="fig-labels">` trong `<figcaption>` để tránh lặp thừa (chỉ giữ `<span class="fig-labels">` cho nhãn phụ còn sót chưa ghi đè được).
   - **`source`, `drawings`, `width_px`, `height_px`, `dpi`:**
     - `"raster"` hoặc `"hybrid"` → **Nhóm B** (giữ nguyên `<img src="assets/...">`; nếu chữ trong hình Nhóm B mờ, chạy lại Bước 1 với `--dpi 250` hoặc `--dpi 300`). **Ngoại lệ:** sơ đồ nhiều chữ được lưu dưới dạng ảnh (lưu đồ, cây quyết định, sơ đồ bậc, chu trình — đã gắn `[DIAGRAM-A]` theo `si_translation.md`) là **Nhóm A**: dựng lại bằng HTML/CSS và bỏ PNG gốc.
     - `"vector"` kèm `drawings` thấp/vừa (`<= ~30–50`) → ưu tiên tái tạo bằng HTML/CSS (**Nhóm A**) phối đúng bảng màu của `.pdf-page` và font `--font-sans` (rất sắc nét và dễ căn kích thước theo thiết kế trang; nếu đã tái tạo hoàn chỉnh thì bỏ PNG gốc để tránh trùng). `"vector"` nhiều nét phức tạp (scatter/ROC/violin plot...) → **Nhóm B**, giữ nguyên PNG.
2. **Không bao giờ bỏ sót hình hay ghi *"vui lòng xem ở bản gốc"*:** Mọi hình chụp/biểu đồ phức tạp đều phải giữ bằng `<img>` đã tách (hoặc cắt bằng `extract_pdf_assets.py crop`), mọi sơ đồ đơn giản đều phải dựng HTML/CSS hoàn chỉnh.
3. **Dựng sơ đồ Nhóm A (`[DIAGRAM-A]`) — áp dụng cho mọi loại** (lưu đồ, cây quyết định, sơ đồ tổ chức, làn song song/swimlane, dòng thời gian, chu trình, kim tự tháp, ma trận…). Mở xem ảnh hình gốc trong lúc dựng.
   - **Bố cục:** giữ vị trí tương đối các ô (node) theo lưới hàng–cột của bản gốc (CSS Grid): ô cùng hàng trong bản gốc thì cùng hàng trong HTML, không dồn ô sang cột khác hay đẩy xuống cuối; giữ màu nền–viền từng loại ô. Chữ trong ô `0.8rem–0.85rem` (khi rất chật được xuống sàn `12px` theo Mục 2), có `padding` để chữ không chạm viền. Các ô cạnh nhau vẫn bị ép thành cột chữ hẹp thì dùng ngoại lệ `.page-wide` ở Mục 2.2.
   - **Vẽ cả sơ đồ bằng một `<svg>` nội tuyến (được phép):** thay cho ô CSS Grid kèm lớp SVG phủ, có thể vẽ cả ô, chữ và đường nối trong **một** `<svg>` (`viewBox` rộng xấp xỉ **bề rộng thật của khung chứa sơ đồ**, để 1 đơn vị ≈ 1px: khoảng `680` khi sơ đồ chiếm cả bề ngang trang, khoảng `880` với `.page-wide`, khoảng `330` khi sơ đồ nằm gọn trong một cột của bố cục 2 cột), nhất là khi sơ đồ có đường gấp khúc, vòng lặp, rẽ nhánh hay hợp nhánh. Điều kiện:
     - chữ `font-size` từ `13` đơn vị `viewBox` trở lên;
     - tự ngắt dòng bằng nhiều `<text>`/`<tspan>` và nới ô cho vừa dòng dài nhất, không để chữ tràn viền;
     - mọi quy tắc về đường nối và nhãn bên dưới vẫn áp dụng.

     **Chỉ dành cho sơ đồ Nhóm A** (ô, chữ, mũi tên). **Không** dùng SVG để vẽ lại biểu đồ dữ liệu, hình kỹ thuật hay ảnh chụp (Nhóm B): những hình đó giữ nguyên `<img>`.
   - **Đường nối — nguyên tắc chung:** mọi đường nối (connector)/mũi tên trong bản gốc phải là **đường vẽ thật**, đúng chiều, nối đúng hai ô đầu–cuối; không bỏ, không thêm, và **TUYỆT ĐỐI KHÔNG thay đường nối bằng chữ mô tả** (kiểu "(từ ô …)", "(nối sang nhánh bên trái)", "| hai nhánh gộp lại |") hay đặt ký tự `↓ →` lạc chỗ không nối hai ô nào.
   - **Điểm đầu–điểm cuối trung thành với bản gốc:** giữ đúng cách đường nối gặp ô như bản gốc (bản gốc chạm sát ô thì chạm sát; chừa khoảng nhỏ thì chừa tương tự; trỏ vào một nhóm/vùng thì trỏ đúng vùng đó). Độ dài đường nối **co giãn theo bố cục HTML**, không cố định: khi hàng lưới giãn ra vì chữ tiếng Việt dài hơn, đường nối phải dài ra theo để vẫn đi từ đúng điểm đầu đến đúng điểm cuối — không để một đoạn mũi tên ngắn nằm giữa khoảng trống, tách rời cả hai đầu. Tự kiểm: nhìn riêng mỗi đường nối trong HTML phải nhận ra ngay nó đi từ đâu đến đâu, như khi nhìn bản gốc.
   - **Chọn kỹ thuật theo hình dạng đường nối:** nối thẳng giữa hai ô kề nhau (cùng cột hoặc cùng hàng) → phần tử CSS nhỏ (`border` + tam giác CSS). Mọi đường **gấp khúc (elbow/orthogonal), quay lui (feedback loop), hợp nhánh (merge — nhiều ô gộp vào một), rẽ nhánh (fork — một ô tỏa ra nhiều), chéo, vượt qua ô khác hoặc nối xa** → một `<svg>` nội tuyến đặt `position: absolute` phủ đúng vùng sơ đồ (khối bọc `position: relative`), vẽ `path`/`polyline` kèm đầu mũi tên `marker`; hợp/rẽ nhánh vẽ thành đường chung như bản gốc (dạng chữ U hoặc chữ T).
   - **Nhãn trên đường nối** (*Có/Không*, *Cải thiện*, *Xấu đi*…) giữ đúng hình thức gốc (vd nhãn bo tròn hai đầu — pill badge `border-radius: 999px` có viền) và đặt ngay trên đường nối tương ứng.
   - **Chu trình/vòng tròn:** `<svg>` nội tuyến với các cung `path` màu và chữ `text`; danh sách chữ hai bên vòng đặt bằng HTML cạnh `<svg>`.

---

## 5. Pre-flight Checklist (Kiểm tra trước khi Đóng gói)
*(Các lỗi kỹ thuật cơ học như ảnh chưa nhúng, thiếu `alt`, quên MathJax `<script>` hay link `#id` gãy sẽ được `scripts/pack_html.py` kiểm tra tự động; trước khi chạy Bước 4, rà lại 6 điểm mà máy không tự bắt được dưới đây:)*

- **Thuần HTML + CSS (ZERO Script ngoài MathJax):**
  - **TUYỆT ĐỐI KHÔNG** chèn thanh công cụ đọc, lightbox JS, nút chuyển Dark/Light hay bất kỳ `<script>` tự viết nào (chỉ duy nhất thẻ `<script id="MathJax-script" ...>` nếu bài có LaTeX). Không dùng `<iframe>`, `<form>`, `onclick`, `onload`.
- **Rà lại `work/draft.html` trước khi chạy `python3 -B scripts/pack_html.py --html 'work/draft.html' --out 'artifacts/file_generation/ttl=63d/output/<ten_file_goc>_layout_vi.html' --clean-dir 'work'`:**
  1. Đã hoàn chỉnh cấu trúc `<!DOCTYPE html><html><head>...</head><body>...</body></html>`, dùng font `'Inter'` (cỡ thân bài `18px`), mỗi trang nằm gọn trong `<section id="pdf-page-N" class="pdf-page">` có chiều cao `auto` (không bị `overflow: hidden` cắt chữ), và `--page-width` / `--page-pad-x` khớp đúng bố cục chủ đạo theo Mục 2.2 (`760px–780px` cho 1 cột chuẩn, không kéo `>= 840px` vì vài bảng ngắn; `920px–1000px` cho 2–3 cột / slide ngang), và `.page-landscape` chỉ gắn cho trang có bảng in xoay 90° hoặc trang gốc khổ ngang có bảng, và chữ trong ô bảng không bị cắt giữa chữ?
  2. Số cột của **từng trang** khớp ảnh trang gốc và mỗi dải chọn đúng cách chia theo Mục 3.1: dải **chỉ có chữ** dùng `.multi-column-flow` (không dùng lưới); dải có **hình/bảng nằm gọn trong một cột** dùng `.col-grid`, đoạn văn vắt cột được cắt đúng chỗ bản gốc cắt (không dời về đầu câu/đầu mục); vùng 1 cột cùng hình/bảng/tiêu đề vắt ngang nằm ngoài khối cột (hoặc dùng `.span-all`), không bị nhốt vào một cột? Không dùng `<table>` để chia cột trang?
  3. Đã chuyển **đủ 100%** nội dung từ `work/translated.md` (không sót câu/trang, nối mượt những câu vắt trang (`<!-- cont -->`), chú thích chân trang đặt đúng trang, không lọt nhiễu (noise) từ bản scan) và **không còn sót bất kỳ thẻ mở hay thẻ đóng trung gian thô nào** (`[HEADER]`/`[/HEADER]`, `[FOOTER]`/`[/FOOTER]`, `[FIG:]`/`[/FIG]`, `[FIG-LABELS]`/`[/FIG-LABELS]`, `[CALLOUT]`/`[/CALLOUT]`, `[DIAGRAM-A]`/`[/DIAGRAM-A]`, `[FN]`/`[/FN]`, `[TBL-IMG:]`, `<!-- p:... -->`, `<!-- cont -->`...)? Auto-QA trong `scripts/pack_html.py` sẽ từ chối bản còn sót các tag này.
  4. Mọi minh họa trong PDF gốc đều có mặt đúng vùng `box` và **đúng thứ tự trên–dưới trong từng cột như bản gốc** (đối chiếu nhãn/số in trên hình nếu có, không xếp theo tên tệp) (ảnh Nhóm B đã Việt hóa dùng `src="assets/..._vi.png"` + toàn văn `<figcaption>` không lặp thừa `fig-labels`; ảnh giữ gốc có nhãn chữ thì kèm dòng `fig-labels` in nghiêng; không có lớp phủ CSS đè chữ lên ảnh, ảnh ô bảng nằm đúng `<td>`, sơ đồ Nhóm A dựng đẹp bằng HTML/CSS và **không còn sơ đồ nhiều chữ nào (lưu đồ, chu trình…) bị giữ dạng ảnh kèm khối nhãn dịch**; với mỗi sơ đồ đã đếm số ô và số đường nối của bản gốc và HTML (bằng nhau, cùng chiều, không dòng chữ nào thay đường nối), và chỉ trang sơ đồ cần thêm bề ngang mới mang `.page-wide`, link DOI/URL trong `References` bấm được)?
  5. Đã chừa khoảng trắng quanh `<` / `>` trong LaTeX (`\( x < y \)`) và không bọc LaTeX trong `<code>`/`<pre>`?
  6. Mỗi trang được dựng ngay sau khi mở xem lại ảnh trang gốc của cụm đó (không dựng theo trí nhớ), và khớp ảnh về số cột, màu nền, màu chữ, màu ô bảng, đường kẻ, vị trí hình–bảng–hộp?
