# Kết quả đo DocLayNet theo phiên bản

Mỗi thư mục là một lượt đo, đặt tên theo phiên bản phát hành có mã đó. Tệp `doclaynet-<tập>-<bộ>.json` là `summary.json` của lượt đo, chép từ `.eval-cache/<bộ>/runs/<tập>-<fingerprint>/`. Mã nhận dạng (fingerprint) ghi trong `detector_fingerprint` của tệp.

| Thư mục | Bộ dự phòng (fingerprint) | PyMuPDF |
|---|---|---|
| [1.0.7](1.0.7/) | `fbab0fc0e56485e5` (mã giống 1.0.8 và 1.0.9) | đo ở đây, `d5e17f17f0b3e787` |
| [1.0.10](1.0.10/) | `aa3fd3738d3ac803` | không đổi, xem 1.0.7 |
| [1.0.11](1.0.11/) | `c103582558a57200` | không đổi, xem 1.0.7 |

Kết quả PyMuPDF chỉ đo lại khi mã tách hình (`scripts/luka/figure_detector`) đổi, vì khi đó fingerprint của PyMuPDF đổi theo; các bản sửa chỉ nằm trong bộ dự phòng không đổi nó. Không ghi đè thư mục của bản cũ.

## Đọc nhãn trên ảnh (`figure-ocr/`)

Tệp `figure-ocr/<phiên bản>.json` là tóm tắt do `python dev/figure_ocr_bench.py score <lượt chạy> --save <phiên bản>` ghi ra: tỉ lệ nhãn, từ, dòng rác, từ mẫu và giây mỗi ảnh trên 100 sơ đồ. Cách đo và bảng so sánh xem [`dev/figure_ocr.md`](../figure_ocr.md). Không ghi đè tệp của bản cũ.
