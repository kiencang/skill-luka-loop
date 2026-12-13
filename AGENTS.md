# Hướng dẫn cho Agent và dev làm việc trên repo này

Repo này là **Skill Luka-Loop** dành cho Gemini Task: dịch PDF sang HTML tiếng Việt và giữ bố cục. Gói người dùng tải về là `skill-luka-loop.zip`, dựng bằng `git archive`. Tệp này chỉ dành cho người phát triển và nằm ngoài gói đó.

## Cấu trúc

- `SKILL.md`, `si_translation.md`, `si_layout.md`, `si_split.md`: chỉ dẫn cho Agent của Gemini Task, tức sản phẩm chính.
- `scripts/`: công cụ Python chạy trên máy chủ Gemini Task.
  - `extract_assets.py`, `pack_html.py`: tách hình và đóng gói HTML.
  - `translate_figure.py` (gọi vào `scripts/luka/figure_translator.py`): dịch chữ trên ảnh.
  - `scripts/luka/`: thư viện dùng chung.
- `tests/`: unittest, gồm test đơn vị và test end-to-end.
- `dev/`: công cụ đo chất lượng, không nằm trong gói.
- `demo/`, `images/`: ví dụ dùng cho README.
- `no-upload-dev/`: dữ liệu thử nghiệm cục bộ (sách, ảnh có bản quyền), bị `.gitignore` chặn.

## Môi trường đích

Máy chủ Gemini Task chạy Debian 12, Python 3.11.2, Tesseract 5.3.0, OpenCV 4.11.0, Pillow 11.1.0, có font Inter, Noto và DejaVu. Skill gọi mọi script bằng `python3 -B`, vì thư mục skill có thể chỉ đọc được, nên không để lại `__pycache__` trong `scripts/` (có test chặn việc này). Thông báo lỗi dùng tên lệnh và tham số của bản Linux.

## Kiểm tra trước khi commit

```bash
python -m pip install -r scripts/requirements.txt -r tests/requirements-fallback.txt -r tests/requirements-figure.txt
PYTHONUTF8=1 python -B -m unittest discover -s tests -p "test_*.py"
python -m ruff check scripts tests dev
```

- CI (`.github/workflows/ci.yml`) chạy trên Python 3.11.2, 3.12 và 3.13, với `poppler-utils`, `tesseract-ocr` và **chỉ font DejaVu**. Một test dịch ảnh đạt với font Inter vẫn có thể hỏng trên CI.
- Không đặt `LUKA_FORCE_COMPAT=1` cho cả bộ test: mỗi test tự chọn bộ tách hình (PyMuPDF hay bộ dự phòng). CI không chạy theo cách đó.
- Thay đổi ở phần dịch ảnh phải kiểm tra trong môi trường giống Gemini Task và đo lại theo [`dev/figure_ocr.md`](dev/figure_ocr.md).

## Quy tắc

- **`no-upload-dev/` không bao giờ được commit, push hay đăng tải ở bất cứ đâu**, kể cả trích đoạn nội dung. Chỉ được ghi số liệu tổng hợp vào `dev/`. Test trong `tests/` phải dùng dữ liệu tự tạo. Hook cục bộ (`.git/hooks/pre-commit`, `pre-push`) chặn việc này trên máy chính, nhưng hook không đi theo khi clone.
- **Sửa `SKILL.md` hoặc `si_*.md` phải được người dùng duyệt trước**: trình bày nội dung hiện tại và nội dung đề xuất, chờ đồng ý rồi mới sửa. Không thêm quy tắc vá cho từng lỗi lẻ chỉ gặp ở tài liệu rất dài.
- Thay đổi lớn về thiết kế cần bàn trước. Chỉ commit, push hay phát hành khi người dùng yêu cầu.
- Mọi tệp chữ dùng xuống dòng LF (`.gitattributes`). Khi sửa bằng Python, mở tệp với `newline=""`.
- Tập **holdout** của DocLayNet chỉ dùng để đo, không bao giờ xem từng trang (xem [`dev/quality.md`](dev/quality.md)).
- Trả lời người dùng bằng tiếng Việt, thuật ngữ tiếng Anh để trong ngoặc khi cần.

## Phát hành

1. Thêm mục mới vào `CHANGELOG.md` (theo giọng các mục cũ, viết cho người dùng đọc) và ghi số phiên bản vào `version.txt` (một dòng, ví dụ `1.0.24`).
2. Commit "Release x.y.z", gắn tag `x.y.z` vào đúng commit đó, rồi push cả `main` lẫn tag.
3. Workflow `release-asset.yml` chạy ruff và toàn bộ test trên tag, rồi dựng `skill-luka-loop.zip` và `hashes.sha256`. Kiểm tra lại: tải zip về, đối chiếu hash, xem `version.txt` bên trong.

Những gì không vào gói được liệt kê trong `.gitattributes` (`export-ignore`). Khi thêm tệp hay thư mục chỉ dành cho dev, nhớ bổ sung vào danh sách đó.

## Công cụ đo

- [`dev/quality.md`](dev/quality.md) và [`dev/eval_doclaynet.py`](dev/eval_doclaynet.py): chất lượng tách hình trên DocLayNet.
- [`dev/figure_ocr.md`](dev/figure_ocr.md) và [`dev/figure_ocr_bench.py`](dev/figure_ocr_bench.py): chất lượng đọc nhãn trên ảnh (dịch ảnh, Bước 2.5) trên 100 sơ đồ, gồm cách dựng môi trường Debian 12 / Tesseract 5.3.0.
- Kết quả từng phiên bản nằm trong [`dev/results/`](dev/results/).
