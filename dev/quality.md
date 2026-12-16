# Chất lượng tách hình: PyMuPDF và bộ dự phòng

Đo bằng [`dev/eval_doclaynet.py`](eval_doclaynet.py) trên các trang **bài báo khoa học** (`scientific_articles`) của DocLayNet v1.2. Cả hai bộ xử lý chạy **cùng một mã tách hình** (`scripts/luka/figure_detector`), chỉ khác lớp đọc PDF bên dưới:

- **PyMuPDF**: bộ xử lý chính.
- **Bộ dự phòng** (fallback, `--engine compat`): pypdf + pdfplumber + Pillow + pdftoppm, dùng khi máy không cài được PyMuPDF.

Kết quả tóm tắt của từng lượt đo nằm trong [`dev/results/`](results/), mỗi phiên bản một thư mục.

## Các tập dữ liệu

| Tập | Số trang | Số hình có nhãn | Ghi chú |
|---|---|---|---|
| holdout | 2.349 | 955 | ~20% tài liệu của tập train, chọn cố định theo mã băm; **chỉ dùng để đo, không bao giờ xem từng trang** nên là con số khách quan nhất |
| test | 943 | 359 | bộ tách hình (bên Luka-Loop) từng được tinh chỉnh trên tập này |
| val | 944 | 388 | như trên |

## Kết quả (bản 1.0.11)

**Hình đúng**: hình được cắt trọn, không mất chữ trên trục, chú thích trong hình, và không lẫn chữ ngoài hình. **Trang lỗi nặng**: trang có ít nhất một hình bị cắt nặng, bỏ sót, dính chữ ngoài hoặc gộp sai.

| Chỉ số | holdout: PyMuPDF | holdout: dự phòng | test: PyMuPDF | test: dự phòng | val: PyMuPDF | val: dự phòng |
|---|---|---|---|---|---|---|
| Hình đúng | 842 (88,2%) | **856 (89,6%)** | 324 (90,2%) | **337 (93,9%)** | 351 (90,5%) | **356 (91,8%)** |
| Trang lỗi nặng | 102 | **97** | **30** | 31 | **17** | 18 |
| Hình bị cắt nặng | 81 | **73** | 17 | **11** | 12 | 12 |
| Hình bị cắt nhẹ | 14 | **9** | 15 | **7** | 25 | **20** |
| Hình bỏ sót | 18 | **17** | **3** | 4 | 0 | 0 |
| Ảnh dính chữ ngoài hình | **14** | 15 | **18** | 21 | **7** | 8 |
| Ảnh gộp sai | 3 | 3 | 0 | 0 | 0 | 0 |
| F1 (IoU ≥ 0,5) | 0,833 | **0,844** | **0,916** | 0,913 | **0,991** | 0,972 |

**Cộng cả 3 tập** (4.236 trang, 1.702 hình):

| | PyMuPDF | Bộ dự phòng |
|---|---|---|
| Hình đúng | 1.517 (89,1%) | **1.549 (91,0%)** |
| Trang lỗi nặng | 149 | **146** |
| Hình bị cắt nặng | 110 | **96** |
| Hình bị cắt nhẹ | 54 | **36** |
| Hình bỏ sót | 21 | 21 |
| Ảnh dính chữ ngoài hình | **39** | 44 |

**Nhận xét**
- Bộ dự phòng **không kém** PyMuPDF: tách đúng nhiều hình hơn, ít hình bị cắt hơn, ít trang lỗi nặng hơn. Trên holdout (tập khách quan nhất) nó nhỉnh hơn ở hầu hết chỉ số.
- Trên test, bộ dự phòng có 31 trang lỗi nặng so với 30 của PyMuPDF, F1 cũng thấp hơn chút: một số hình ghép từ nhiều mảnh giờ được tách y như PyMuPDF (cả hai cùng bị tính là tách rời mảnh).
- Trên val, PyMuPDF vẫn ít trang lỗi nặng hơn một chút (17 so với 18) và đạt F1 rất cao (0,991), vì bộ tách hình đã được tinh chỉnh chính trên tập này bằng PyMuPDF.
- Bộ dự phòng hơi hay để lẫn chữ ngoài hình vào ảnh hơn (44 so với 39 ảnh trên cả 3 tập).

**Lịch sử bộ dự phòng** (cộng 3 tập, 1.702 hình; số liệu từng tập ở [`dev/results/<phiên bản>/`](results/)):

| Phiên bản | Hình đúng | Trang lỗi nặng | Hình bị cắt nặng | Hình bị cắt nhẹ | Hình bỏ sót | Ảnh dính chữ ngoài hình | Ảnh gộp sai |
|---|---|---|---|---|---|---|---|
| PyMuPDF (để so) | 1.517 | 149 | 110 | 54 | 21 | 39 | 3 |
| 1.0.7 (cả 1.0.8, 1.0.9) | 1.526 | 154 | 103 | 51 | 22 | 45 | 4 |
| 1.0.10 | 1.543 | 149 | 99 | 39 | 21 | 44 | 4 |
| 1.0.11 | **1.549** | **146** | **96** | **36** | 21 | 44 | 3 |

- **1.0.10**: đọc chữ dọc (tiêu đề trục y) đúng chiều, thành khối riêng và xếp theo vị trí như PyMuPDF; sửa ký tự không có độ rộng (font Symbol không nhúng). Không trang nào kém đi.
- **1.0.11**: đọc được ảnh nén CCITT/JBIG2/JPX (qua `pdfimages` của Poppler) và ảnh dùng bảng màu (Indexed); tính nền tô chuyển màu (shading) là ảnh như PyMuPDF; tách dòng, tách đoạn văn chính xác hơn. Ba trang test bị tính là kém đi đều đã xem lại: hai trang nay cho kết quả y hệt PyMuPDF, trang còn lại khung ảnh gần đúng hơn trước nhưng vẫn lấn vào công thức phía trên (PyMuPDF cũng vậy). Kiểm thử thêm trên 5 cuốn sách điển hình: bộ dự phòng không kém PyMuPDF.

## Tốc độ (giây/trang, 7 tiến trình chạy song song, đo ở bản 1.0.7)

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

Kết quả từng trang được lưu trong `.eval-cache/<engine>/` (git bỏ qua). Khi ra phiên bản mới có đổi kết quả, chép `summary.json` của từng tập vào thư mục mới `dev/results/<phiên bản>/` (không ghi đè thư mục cũ) và thêm một dòng vào bảng lịch sử ở trên. Lần chạy sau chỉ tính lại những gì đã đổi: thay mã tách hình hoặc mã bộ dự phòng sẽ đổi mã nhận dạng (fingerprint) và chạy lại từ đầu. Số liệu ở trên do dự án này tự đo. Ở bản 1.0.11, số liệu PyMuPDF đã được đối chiếu và trùng khớp với `dev/quality_history.md` bên Luka-Loop (holdout bản v1.1.76: 842 hình đúng · 102 trang lỗi nặng), vì khi đó mã tách hình giống hệt nhau. Các thay đổi sau đó chỉ đổi chữ trong thông báo (tên lệnh, tên tham số của bản Linux) hoặc cách gọi chương trình ngoài (đường dẫn tuyệt đối cho `pdftoppm`/`pdfimages`, bản 1.0.18), không đụng logic tách hình, nên kết quả ở trên vẫn đúng dù mã nhận dạng đã khác và không còn trùng với Luka-Loop. Chỉ khi sửa logic tách hình mới cần đo lại và thêm dòng vào bảng lịch sử. Bản 1.0.39 đã đo lại cả 3 tập với cả hai bộ xử lý (sau 8 commit chống quá tải và tăng độ bền kể từ 1.0.11; mã nhận dạng PyMuPDF `0d39efcf86174e3f`, bộ dự phòng `c524a2094bdfc066`): khung hình của từng trang trùng khớp với lượt đo cũ trên cả 4.236 trang, nên không thêm thư mục kết quả mới; chỉ thời gian chạy khác (số trang vượt 30 giây của bộ dự phòng: val 5, test 3, holdout 16). Khi chuyển mã tách hình từ Luka-Loop sang, giữ các thông báo dùng tên lệnh của bản này (`render`/`crop`, `--out-dir`) thay vì `RenderPages`/`-OutDir`.
