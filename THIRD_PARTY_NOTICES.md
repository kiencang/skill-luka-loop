# Giấy phép & Thành phần Bên thứ ba (License & Third-Party Notices)

## Giấy phép của dự án

Mã nguồn trong kho `skill-luka-loop` (gồm `SKILL.md`, các tệp `si_*.md` và mã Python trong `scripts/`) do Nguyễn Đức Anh viết, phát hành theo **Giấy phép MIT**. Xem [LICENSE](LICENSE).

## Thành phần bên thứ ba

Kho này **không chứa mã nguồn** của bất kỳ thư viện hay phần mềm bên thứ ba nào. Các thành phần dưới đây chỉ được **cài đặt, gọi hoặc tải về khi chạy** (trên máy ảo Gemini Task hay trình duyệt của người xem). Mỗi thành phần thuộc quyền tác giả và giấy phép riêng của nó; giấy phép MIT của dự án **không** áp dụng cho chúng.

### Thư viện Python và công cụ xử lý PDF

| Thành phần | Cách sử dụng | Giấy phép | Trang chủ |
|---|---|---|---|
| **PyMuPDF** (Artifex Software) | Bộ xử lý PDF chính; cài qua `pip` theo `scripts/requirements.txt` | **GNU AGPL-3.0** hoặc giấy phép thương mại của Artifex | https://github.com/pymupdf/PyMuPDF |
| pypdf | Bộ dự phòng khi không có PyMuPDF | BSD-3-Clause | https://github.com/py-pdf/pypdf |
| pdfplumber | Bộ dự phòng khi không có PyMuPDF | MIT | https://github.com/jsvine/pdfplumber |
| pdfminer.six | Thư viện nền của pdfplumber, được gọi trực tiếp ở bộ dự phòng | MIT | https://github.com/pdfminer/pdfminer.six |
| Pillow | Xử lý ảnh | MIT-CMU (HPND) | https://github.com/python-pillow/Pillow |
| Poppler (`pdftoppm`, `pdfimages`) | Kết xuất trang PDF ra ảnh ở bộ dự phòng, và giải mã ảnh nén CCITT, JBIG2, JPX (khi có `pdfimages`); được gọi như một **chương trình độc lập** (tiến trình riêng), không liên kết vào mã | GPL-2.0 / GPL-3.0 | https://poppler.freedesktop.org/ |

### Tài nguyên được trang HTML bản dịch tải từ Internet

| Thành phần | Cách sử dụng | Giấy phép | Trang chủ |
|---|---|---|---|
| MathJax | Hiển thị công thức toán; tải từ CDN `cdn.jsdelivr.net` | Apache-2.0 | https://www.mathjax.org/ |
| Google Fonts | Phông chữ; tải từ `fonts.googleapis.com` / `fonts.gstatic.com` | Theo từng phông (phần lớn là SIL Open Font License 1.1) | https://fonts.google.com/ |

Khi mở trang HTML bản dịch, trình duyệt của người xem sẽ kết nối tới các máy chủ trên (jsDelivr, Google) và theo đó chịu điều khoản dịch vụ, chính sách quyền riêng tư của các bên này.

## Lưu ý về PyMuPDF (AGPL-3.0)

- PyMuPDF được phát hành theo **GNU Affero General Public License v3.0** hoặc theo giấy phép thương mại của Artifex Software.
- Khi các script trong `scripts/` chạy cùng PyMuPDF, việc sử dụng và phân phối sản phẩm kết hợp phải tuân theo các điều khoản của AGPL-3.0 (trừ khi bạn có giấy phép thương mại từ Artifex).
- Nếu không muốn dùng PyMuPDF, công cụ có thể chạy bằng bộ dự phòng (`pypdf + pdfplumber + Pillow + pdftoppm`) mà không cần đổi tham số: chỉ cần môi trường không có sẵn PyMuPDF.

## Nhãn hiệu

Gemini, Google Fonts là nhãn hiệu của Google LLC. PyMuPDF là nhãn hiệu của Artifex Software, Inc. Các tên khác thuộc về chủ sở hữu tương ứng. Việc nhắc tới chúng chỉ nhằm mô tả, không hàm ý sự liên kết hay bảo trợ.

---

*Tài liệu này chỉ nhằm thông tin, không phải tư vấn pháp lý. Thông tin giấy phép có thể thay đổi theo phiên bản; hãy kiểm tra giấy phép gốc của từng thành phần.*
