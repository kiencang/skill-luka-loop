# Hướng dẫn cho Agent và dev làm việc trên repo này

Repo này là **skill-luka-loop**: một Skill cho Gemini Task, chuyển thể từ dự án gốc Luka-Loop, dùng để dịch PDF sang HTML tiếng Việt mà vẫn giữ bố cục. Người dùng tải về gói `skill-luka-loop.zip`, dựng bằng `git archive`. Tệp này chỉ dành cho người phát triển và không có trong gói đó.

## Dự án anh em

Cả ba dự án đều thuộc tài khoản GitHub `kiencang`. Trên máy chính, chúng nằm cạnh nhau trong `Downloads/`.

| Dự án | Chạy ở đâu | Ghi chú |
|---|---|---|
| **skill-luka-loop** (repo này) | Máy chủ Linux của Gemini Task. Agent của Gemini đọc `SKILL.md` | Chỉ có Python; phát hành dạng zip |
| [Luka-Loop](https://github.com/kiencang/Luka-Loop) | Windows, cùng các Agent desktop (Antigravity…) | Dự án gốc, dùng PowerShell; cho PDF tiêu chuẩn |
| [Max-Luka-Loop](https://github.com/kiencang/Max-Luka-Loop) | Windows | Bản đầy đủ của Luka-Loop, đọc được cả PDF scan; gói `max-luka-loop-win-x64.zip` có kèm `extract_assets.exe` |

- **Phần dùng chung**:
  - bộ tách hình `scripts/luka/figure_detector`, có nguồn gốc từ Luka-Loop;
  - quy trình dịch tách pha (dịch ra Markdown trước, dựng HTML sau);
  - phần lớn quy tắc trong `si_*.md`.

  Khi sửa một lỗi ở phần dùng chung, hỏi người dùng có cần sửa theo ở hai dự án kia không. Đừng tự sửa sang repo khác.
- **Chỉ có ở repo này**:
  - **dịch chữ trên ảnh** (Bước 2.5, `translate_figure.py`), không đưa sang Luka-Loop hay Max-Luka-Loop;
  - bộ dự phòng không cần PyMuPDF (`scripts/luka/_pymupdf_compat.py`);
  - các ràng buộc riêng của Gemini Task (`get_skill_resources`, thư mục chỉ đọc, `python3 -B`).
- Bộ tách hình ở đây chạy trên Linux, nên thông báo lỗi dùng tên tham số của bản Linux (`--out-dir`…), không dùng tên kiểu PowerShell của Luka-Loop (`-OutDir`).

## Cấu trúc

- `SKILL.md`, `si_translation.md`, `si_layout.md`, `si_split.md`: chỉ dẫn cho Agent của Gemini Task. Đây là sản phẩm chính.
- `scripts/`: các công cụ Python chạy trên máy chủ Gemini Task.
  - `extract_pdf_assets.py`: tách ảnh khỏi PDF (lệnh con `render`, `crop`).
  - `pack_html.py`: đóng gói HTML và chạy Auto-QA.
  - `split_pdf_book.py`: chia sách theo chương.
  - `translate_figure.py`: dịch chữ trên ảnh, các lệnh con `check`, `ocr`, `apply`; mã chính nằm trong `scripts/luka/figure_translator.py`.
  - `scripts/luka/`: thư viện dùng chung, gồm `figure_detector/`, `path_guards.py`, `html_qa.py`, `layout_typography.py`…
- `tests/`: test unittest, xem phần "Bản đồ test" bên dưới.
- `dev/`: công cụ đo chất lượng; không nằm trong gói.
- `demo/`, `images/`: ví dụ minh họa cho README.
- `no-upload-dev/`: dữ liệu thử nghiệm cục bộ (sách, ảnh có bản quyền); `.gitignore` đã chặn thư mục này.

## Skill chạy thế nào trong Gemini Task

Người dùng tải gói zip lên Gemini Task, đính kèm một PDF rồi yêu cầu dịch. Agent của Gemini đọc `SKILL.md` và làm theo từng bước. Mọi tệp trung gian nằm trong `work/` của phiên làm việc.

- **Bước 0**: gọi `get_skill_resources` một lần để lấy đủ `scripts/`, tạo liên kết `scripts` tới `skills/user/skill-luka-loop/scripts`, rồi kiểm tra có PyMuPDF không. Nếu không cài được PyMuPDF, các script tự chuyển sang bộ dự phòng (pypdf + pdfplumber + Pillow + pdftoppm).
- **Luồng A** (chỉ khi được yêu cầu chia sách, hoặc tài liệu vượt 500 trang hay 1.000 hình): đọc `si_split.md`, chạy `split_pdf_book.py`.
- **Luồng B**: dịch PDF.
  - **Bước 1**: chạy `extract_pdf_assets.py` để tách ảnh vào `work/assets/` và ghi `manifest.json`; đọc `si_translation.md` đúng một lần.
  - **Bước 2**: dịch toàn văn ra `work/translated.md` (Markdown có thẻ trung gian như `[FIG:]`, `[FIG-LABELS]`, `<!-- p:N -->`). Tài liệu dài được chia lô, kèm `work/glossary.md`.
  - **Bước 2.5** (tắt mặc định; chỉ chạy khi người dùng muốn dịch cả chữ trên ảnh): `translate_figure.py ocr`, rồi Agent tự viết `spec.json`, rồi `apply` (tối đa 3 lần cho mỗi hình).
  - **Bước 3**: đọc `si_layout.md` đúng một lần, nhìn trang gốc, dựng `work/draft.html`.
  - **Bước 4**: `pack_html.py` nhúng ảnh, chạy Auto-QA (có danh sách lỗi đánh số 1–9 trong `SKILL.md`), xuất tệp HTML cuối cùng và dọn `work/`.

Vì Agent của Gemini gọi các script đúng theo lệnh ghi trong `SKILL.md`, test `test_skill_contracts` kiểm tra rằng mọi script, lệnh con, tham số và giá trị mặc định được nhắc trong tài liệu đều thật sự tồn tại. Đổi tên một tham số thì phải sửa cả `SKILL.md` (nhớ xin người dùng duyệt trước) và ngược lại.

## Môi trường đích

Máy chủ Gemini Task chạy Debian 12, Python 3.11.2, Tesseract 5.3.0, OpenCV 4.11.0, Pillow 11.1.0, có font Inter, Noto và DejaVu; hai tài khoản Gemini khác nhau đã kiểm tra cho kết quả giống hệt. Skill gọi mọi script bằng `python3 -B` vì thư mục skill có thể chỉ cho đọc. Vì vậy không được để lại `__pycache__` trong `scripts/`; có test chặn việc này. Đừng mặc định là môi trường thiếu Tesseract hay OpenCV: cả hai đều có sẵn.

## Kiểm tra trước khi commit

```bash
python -m pip install -r scripts/requirements.txt -r tests/requirements-fallback.txt -r tests/requirements-figure.txt
PYTHONUTF8=1 python -B -m unittest discover -s tests -p "test_*.py"
python -m ruff check scripts tests dev
```

- Trên Windows chưa cài Tesseract, khoảng 43 test bị bỏ qua (skipped). Đó là các test cần Tesseract hoặc một bộ tách hình chưa cài, và là chuyện bình thường. Chạy chúng trong môi trường giống Gemini Task, xem [`dev/figure_ocr.md`](dev/figure_ocr.md).
- CI (`.github/workflows/ci.yml`) chạy trên Python 3.11.2, 3.12 và 3.13, cài `poppler-utils`, `tesseract-ocr` và **chỉ có font DejaVu**. Một test dịch ảnh đạt khi có font Inter vẫn có thể hỏng trên CI. CI còn chạy lại `test_skill_cli`, `test_compat_render`, `test_figure_translator` và báo lỗi nếu test nào trong đó bị bỏ qua.
- **Khi push lên `main`, CI chỉ chạy nếu thay đổi chạm tới** `scripts/`, `tests/`, `SKILL.md`, `si_*.md`, `version.txt`, `ruff.toml` hoặc tệp workflow. Sửa README, CHANGELOG, `dev/` hay tệp này thì CI không chạy; đó không phải lỗi. CI luôn chạy cho mọi pull request, và có thể chạy tay bằng nút *Run workflow* (`workflow_dispatch`) trên GitHub.
- CI và workflow phát hành chỉ chạy ruff trên `scripts tests`. Lỗi ruff trong `dev/` không bị bắt tự động, nên phải tự kiểm trên máy.
- Không đặt `LUKA_FORCE_COMPAT=1` cho cả bộ test, vì mỗi test tự chọn bộ tách hình và CI không chạy theo cách đó. Đặt biến này cho cả bộ thì khoảng 37 test PyMuPDF thất bại hoặc bị bỏ qua; đó không phải lỗi hồi quy.
- Thay đổi ở phần dịch ảnh phải được kiểm tra trong môi trường giống Gemini Task và đo lại theo [`dev/figure_ocr.md`](dev/figure_ocr.md). Thay đổi ở bộ tách hình phải đo lại theo [`dev/quality.md`](dev/quality.md).

## Bản đồ test

| Tệp test | Kiểm tra |
|---|---|
| `test_skill_contracts` | `SKILL.md` khớp với mã: front matter, liên kết, lệnh/tham số/mặc định, `version.txt` và mục đầu `CHANGELOG.md`, nội dung gói zip, không có bytecode |
| `test_skill_cli`, `test_compat_*`, `test_heavy_page_guard` | Bộ dự phòng (không dùng PyMuPDF): tách ảnh, render, xử lý văn bản, đường dẫn bắt đầu bằng `-`, giới hạn trang nặng |
| `test_golden_extraction`, `test_detector_fixes`, `test_vector_rules` | Bộ tách hình với PyMuPDF; tệp golden nằm trong `tests/golden/` |
| `test_extract_assets`, `test_cli`, `test_clean_dir_scope` | Tách ảnh và đóng gói từ đầu đến cuối (`scripts/luka/extract_assets.py`, `packager.py`), tham số dòng lệnh, phạm vi dọn `work/` |
| `test_book_*` | Chia sách (`split_pdf_book.py`): mục lục, bookmark, kế hoạch chia, bảo mật |
| `test_layout_typography` | Auto-QA mục 9: khung trang, cỡ chữ 18px, font Inter |
| `test_figure_translator` | Dịch ảnh: luật đọc nhãn (không cần Tesseract) và test end-to-end bằng ảnh tự vẽ |

## Quyết định người dùng đã chốt: không đề xuất lại

Nếu một lỗi mới thật sự khiến cần xem lại các quyết định này, hãy nêu lỗi và hỏi người dùng. Đừng tự đề xuất lại như ý tưởng mới.

- Không thêm Auto-QA bắt dấu `\` hay `&nbsp;` (trừ khi lỗi này lặp lại nhiều lần).
- Không dùng SRI, hash cho pip hay ghim SHA cho GitHub Actions.
- Không viết bản `SKILL.md` tiếng Anh, không thêm quy tắc hỏi phiên bản, không bắt Agent đọc lại chỉ dẫn theo định kỳ.
- Không vá chỉ dẫn cho những lỗi chỉ xuất hiện ở tài liệu rất dài: đó là giới hạn năng lực của mô hình, không phải thiếu quy tắc.
- Không hạ độ phân giải render hay bỏ bước nhìn trang gốc để tiết kiệm token: chất lượng bố cục được ưu tiên hàng đầu.
- Dịch chữ trên ảnh chỉ có ở skill này.
- Khi dịch ảnh, chỉ dịch nhãn có chữ cần Việt hóa; số, đơn vị, ký hiệu và công thức giữ nguyên.

## Quy tắc

- **Giữ tệp này luôn đúng.** Bộ nhớ riêng của từng Agent (ví dụ memory của Claude Code) chỉ có trên một máy, Agent khác không đọc được. Khi người dùng chốt một quyết định mới, hoặc khi gặp một cái bẫy mới, ghi ngay vào tệp này (mục "Quyết định người dùng đã chốt" hoặc "Những cái bẫy đã gặp") và commit cùng thay đổi liên quan.
- **Không bao giờ commit, push hay đăng tải `no-upload-dev/` ở bất cứ đâu**, kể cả trích đoạn nội dung. Trong `dev/` chỉ ghi số liệu tổng hợp. Test trong `tests/` phải dùng dữ liệu tự tạo. Hook cục bộ (`.git/hooks/pre-commit`, `pre-push`) chặn việc này trên máy chính, nhưng hook không đi theo khi clone repo.
- **Sửa `SKILL.md` hay `si_*.md` phải được người dùng duyệt trước**: trình bày nội dung hiện tại và nội dung đề xuất, chờ đồng ý rồi mới sửa. Chỉ sửa đúng phần đã được duyệt.
- Thêm một kiểm tra Auto-QA vào `pack_html.py` (`scripts/luka/html_qa.py`…) thì danh sách lỗi đánh số trong Bước 4 của `SKILL.md` phải được cập nhật theo, và việc sửa đó cũng cần người dùng duyệt.
- Thêm thư viện hay thành phần bên thứ ba thì cập nhật `THIRD_PARTY_NOTICES.md`. PyMuPDF phải giữ ghim đúng phiên bản (`PyMuPDF==1.28.2` trong `scripts/requirements.txt`); có test kiểm tra điều này.
- Thay đổi lớn về thiết kế thì bàn trước. Chỉ commit, push hay phát hành khi người dùng yêu cầu.
- Mọi tệp văn bản dùng xuống dòng LF (theo `.gitattributes`).
- Tập **holdout** của DocLayNet chỉ dùng để đo, không bao giờ mở xem từng trang (xem [`dev/quality.md`](dev/quality.md)).
- Không đưa thông tin cá nhân của người dùng (email…) vào yêu cầu gửi ra dịch vụ bên ngoài, kể cả User-Agent.

## Làm việc với người dùng

- Trả lời bằng tiếng Việt; thuật ngữ tiếng Anh để trong ngoặc khi cần.
- Báo kết quả rõ ràng bằng số liệu tổng hợp: test đạt hay hỏng và vì sao, phần nào đã kiểm tra, phần nào chưa.
- Đừng chạy lại cả bộ test chỉ để tìm lại điều đã ghi trong tệp này (ví dụ chuyện bỏ qua test hay `LUKA_FORCE_COMPAT`).
- Mục mới trong `CHANGELOG.md` viết cho người dùng skill đọc: nói thay đổi mang lại gì, theo giọng các mục cũ, không kể chi tiết mã.

## Cho người dùng test trên Gemini Task

Agent không tự chạy được Gemini Task. Muốn người dùng thử một thay đổi trước khi phát hành, hãy dựng gói zip từ commit hiện tại, giống hệt cách workflow phát hành làm:

```bash
git archive --format=zip --prefix=skill-luka-loop/ -o ../skill-luka-loop-test-$(git rev-parse --short HEAD).zip HEAD
```

Sau đó kiểm tra trong zip không có `tests/`, `dev/`, `demo/`, `images/`, `.github/`, `AGENTS.md` hay `no-upload-dev/`, rồi gửi tệp cho người dùng tải lên Gemini Task. Thay đổi phải được commit trước, vì `git archive` chỉ lấy những gì đã có trong commit. Xóa gói test cũ khi đã có gói mới, để người dùng khỏi nhầm.

## Phát hành

1. Thêm mục `## [x.y.z] - YYYY-MM-DD` lên đầu `CHANGELOG.md` và ghi số phiên bản vào `version.txt` (một dòng). Test bắt buộc mục đầu của CHANGELOG phải trùng `version.txt`.
2. **Kiểm tra lại `version.txt` trong commit** (`git show HEAD:version.txt`) trước khi gắn tag: bản 1.0.22 từng phát hành với tệp này rỗng, do đoạn script mở tệp để ghi trước khi đọc.
3. Commit "Release x.y.z", gắn tag `x.y.z` vào đúng commit đó, rồi push cả `main` lẫn tag.
4. Workflow `release-asset.yml` chạy ruff và toàn bộ test trên tag, rồi dựng `skill-luka-loop.zip` và `hashes.sha256`. Kiểm tra lại: tải zip về, đối chiếu hash, xem `version.txt` bên trong.
5. Nếu gói zip lớn lên đáng kể, cập nhật con số dung lượng trong README (hiện ghi khoảng 270 KB).

Những gì không vào gói được liệt kê trong `.gitattributes` (`export-ignore`). Khi thêm tệp hay thư mục chỉ dành cho dev, nhớ bổ sung vào danh sách đó.

## Những cái bẫy đã gặp

- **Xuống dòng trên Windows**: Python ghi tệp kiểu CRLF nếu không truyền `newline="\n"` (với `open` hay `Path.write_text`). Khi sửa một tệp có sẵn, đọc và ghi với `newline=""` để giữ nguyên.
- **Tesseract chạy song song**: mỗi tiến trình mở nhiều luồng OpenMP làm CPU quá tải, chậm khoảng 20 lần. Phải đặt `OMP_THREAD_LIMIT=1`; `figure_translator` đã tự đặt biến này.
- **Font**: máy dev có Inter nhưng CI chỉ có DejaVu. Kết quả OCR và test vẽ chữ có thể khác nhau giữa hai nơi.
- **Đường dẫn**: các script chỉ đọc và ghi bên dưới thư mục làm việc (`path_guards`). Chạy bằng đường dẫn tương đối từ thư mục chứa dữ liệu, không dùng đường dẫn tuyệt đối trỏ ra ngoài.
- **Gọi WSL từ Git Bash**: đặt `MSYS_NO_PATHCONV=1`, và viết lệnh phức tạp vào tệp `.sh` thay vì truyền thẳng qua `wsl.exe`, vì dấu `$` và xuống dòng dễ bị hiểu sai.

## Công cụ đo

- [`dev/quality.md`](dev/quality.md) và [`dev/eval_doclaynet.py`](dev/eval_doclaynet.py): chất lượng tách hình trên DocLayNet.
- [`dev/figure_ocr.md`](dev/figure_ocr.md) và [`dev/figure_ocr_bench.py`](dev/figure_ocr_bench.py): chất lượng đọc nhãn trên ảnh (dịch ảnh, Bước 2.5) trên 100 sơ đồ, kèm cách dựng môi trường Debian 12 / Tesseract 5.3.0.
- Kết quả của từng phiên bản nằm trong [`dev/results/`](dev/results/).

Dữ liệu đo không nằm trong repo; clone sang máy khác sẽ không có, cần hỏi người dùng:

- Tách hình: bộ DocLayNet v1.2 (trên máy chính ở `D:/PdfSamples`, gồm `DocLayNet-train`, `-val`, `-test`), cần thêm thư viện `pyarrow`. Kết quả trung gian được lưu trong `.eval-cache/` (`.gitignore` đã chặn).
- Dịch ảnh: `no-upload-dev/images_translation_test/`, gồm 100 sơ đồ, SVG gốc và đáp án.
