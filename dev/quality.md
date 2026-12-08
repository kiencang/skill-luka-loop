# Chất lượng tách hình: PyMuPDF và bộ dự phòng

Đo bằng [`dev/eval_doclaynet.py`](eval_doclaynet.py) trên các trang **bài báo khoa học** (`scientific_articles`) của DocLayNet v1.2. Cả hai bộ xử lý chạy **cùng một mã tách hình** (`scripts/luka/figure_detector`), chỉ khác lớp đọc PDF bên dưới:

- **PyMuPDF**: bộ xử lý chính.
- **Bộ dự phòng** (fallback, `--engine compat`): pypdf + pdfplumber + Pillow + pdftoppm, dùng khi máy không cài được PyMuPDF.

Kết quả tóm tắt của từng lượt đo nằm trong [`dev/results/`](results/).

## Các tập dữ liệu

| Tập | Số trang | Số hình có nhãn | Ghi chú |
|---|---|---|---|
| holdout | 2.349 | 955 | ~20% tài liệu của tập train, chọn cố định theo mã băm; **chỉ dùng để đo, không bao giờ xem từng trang** nên là con số khách quan nhất |
| test | 943 | 359 | bộ tách hình (bên Luka-Loop) từng được tinh chỉnh trên tập này |
| val | 944 | 388 | như trên |

## Kết quả (mã tại commit `e24ae9c`, bản 1.0.7)

**Hình đúng**: hình được cắt trọn, không mất chữ trên trục, chú thích trong hình, và không lẫn chữ ngoài hình. **Trang lỗi nặng**: trang có ít nhất một hình bị cắt nặng, bỏ sót, dính chữ ngoài hoặc gộp sai.

| Chỉ số | holdout: PyMuPDF | holdout: dự phòng | test: PyMuPDF | test: dự phòng | val: PyMuPDF | val: dự phòng |
|---|---|---|---|---|---|---|
| Hình đúng | 842 (88,2%) | **847 (88,7%)** | 324 (90,2%) | **337 (93,9%)** | **351 (90,5%)** | 342 (88,1%) |
| Trang lỗi nặng | 102 | **101** | 30 | **28** | **17** | 25 |
| Hình bị cắt nặng | 81 | **77** | 17 | **9** | **12** | 17 |
| Hình bị cắt nhẹ | 14 | **13** | 15 | **9** | **25** | 29 |
| Hình bỏ sót | 18 | 18 | **3** | 4 | 0 | 0 |
| Ảnh dính chữ ngoài hình | **14** | 15 | **18** | 20 | **7** | 10 |
| Ảnh gộp sai | 3 | 3 | 0 | 0 | **0** | 1 |
| F1 (IoU ≥ 0,5) | 0,833 | **0,845** | 0,916 | **0,931** | **0,991** | 0,966 |

**Cộng cả 3 tập** (4.236 trang, 1.702 hình):

| | PyMuPDF | Bộ dự phòng |
|---|---|---|
| Hình đúng | 1.517 (89,1%) | **1.526 (89,7%)** |
| Trang lỗi nặng | **149** | 154 |
| Hình bị cắt nặng | 110 | **103** |
| Hình bỏ sót | **21** | 22 |
| Ảnh dính chữ ngoài hình | **39** | 45 |

**Nhận xét**
- Hai bộ xử lý **tương đương** về chất lượng. Bộ dự phòng nhỉnh hơn trên holdout và test (cắt hình trọn hơn, ít mảnh vụn hơn), nhưng kém hơn trên val. Trên val, PyMuPDF đạt mức rất cao (F1 0,991) vì bộ tách hình đã được tinh chỉnh chính trên tập này bằng PyMuPDF.
- Bộ dự phòng hơi hay để lẫn chữ ngoài hình vào ảnh hơn (45 so với 39 ảnh trên cả 3 tập).

## Tốc độ (giây/trang, 7 tiến trình chạy song song)

| Tập | PyMuPDF: trung vị / p99 | Bộ dự phòng: trung vị / p99 | Trang > 30 giây (dự phòng) |
|---|---|---|---|
| holdout | 0,13 / 5,2 | 0,65 / 21,2 | 19 |
| test | 0,12 / 2,4 | 0,54 / 11,2 | 2 |
| val | 0,10 / 6,7 | 0,59 / 22,3 | 7 |

Bộ dự phòng chậm hơn khoảng **5 lần** ở trang trung bình. Khi dùng thật, trang có hơn 2 MB nét vẽ, hoặc chạy quá 30 giây, được bỏ qua bước tách tự động và ghi vào `manual_crop_pages` để agent tự render rồi cắt. Trên holdout, ngưỡng 2 MB bắt được 16/19 trang chậm và không đánh dấu nhầm trang nào trong 2.349 trang. Công cụ đo bỏ qua giới hạn thời gian, nên hình trên các trang này vẫn được tính trong bảng trên.

## Cách đo lại

Cần Python có `pyarrow` + PyMuPDF; bộ dự phòng cần thêm pypdf, pdfplumber và `pdftoppm`. DocLayNet v1.2 dạng parquet (~37 GB) để ngoài repo.

```
python dev/eval_doclaynet.py --data D:/PdfSamples --subset holdout --engine pymupdf
python dev/eval_doclaynet.py --data D:/PdfSamples --subset holdout --engine compat
```

Kết quả từng trang được lưu trong `.eval-cache/<engine>/` (git bỏ qua). Lần chạy sau chỉ tính lại những gì đã đổi: thay mã tách hình hoặc mã bộ dự phòng sẽ đổi mã nhận dạng (fingerprint) và chạy lại từ đầu. Mã nhận dạng của PyMuPDF trùng với Luka-Loop khi mã tách hình giống nhau, nên số liệu PyMuPDF so được trực tiếp với `dev/quality_history.md` bên Luka-Loop (holdout bản v1.1.76: 842 hình đúng · 102 trang lỗi nặng, trùng khớp).
