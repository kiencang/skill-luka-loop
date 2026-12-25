# Nhật ký thay đổi

Phiên bản hiện tại của Skill ghi trong tệp [version.txt](./version.txt). Bản phát hành đầy đủ xem tại [GitHub Releases](https://github.com/kiencang/skill-luka-loop/releases).

## [1.0.52] - 2026-12-25
- Dịch chữ trên ảnh (Bước 2.5) xóa chữ gốc chính xác và mượt hơn hẳn trên các sơ đồ phức tạp ngay ở chế độ tự động (`auto`):
  - **Nhãn xoay nghiêng** (như nhãn dọc cạnh tam giác pha, trục nghiêng hay mũi tên chéo) nay chỉ xóa gọn theo đúng dải chữ xoay thay vì xóa cả hình chữ nhật thẳng trục, nên không còn cắt nhầm vào mũi tên hay các con số vạch chia nằm gần góc khung.
  - **Nền chuyển sắc mượt** (bầu trời, vòng hành tinh, nền màu chuyển độ đậm nhạt, thẻ nền bán trong suốt) tự động được vá nền mềm mại thay vì đổ mảng màu phẳng để lại khung chữ nhật rõ viền.
  - **Chữ có bóng đổ đen hoặc viền sáng** (trên ảnh chụp thật, tranh minh họa đa sắc hay nhãn vắt ngang vùng sáng–tối) tự động xóa sạch cả thân chữ lẫn bóng đổ ngay từ lượt đầu, không để lại bóng ma tiếng Anh.
  - **Nhãn xoay dọc nằm sát mép ảnh** (như tên trục tung đồ thị) xóa sạch hoàn toàn, không còn sót lại các vạch xám mảnh do rìa chống răng cưa của chữ gốc, trong khi các đường lưới thực chạy xuyên khung vẫn được giữ nguyên vẹn.
- Kiểm chứng trên toàn bộ 100 sơ đồ khoa học chuẩn (giữ nguyên chỉ số OCR `89,3%` nhãn / `88,7%` từ / `11,5%` dòng rác, 0 ca suy thoái khi xóa–vẽ) và mở rộng thử nghiệm trên 25 sơ đồ độ khó cao cùng lượt dịch mới ngẫu nhiên 40 ảnh (30 ảnh chuẩn + 10 ảnh khó): 40/40 đạt sạch không cảnh báo, 96% nhãn chạy gọn bằng chế độ tự động `auto`.

## [1.0.51] - 2026-12-25
- Dịch chữ trên ảnh (Bước 2.5) đọc đủ nhãn hơn trên các sơ đồ nhiều hình khối và nền màu: các khung rác độ tin cậy thấp do bộ OCR nhận nhầm nét vẽ không còn vô tình che mất chữ thật nằm bên dưới (như nhãn trên dải màu đất đá, trong sơ đồ sinh học hay sát khung đồ thị). Đo lại trên bộ 100 sơ đồ khoa học mẫu: tỷ lệ tìm đúng nhãn tăng từ `88,6%` lên `89,3%` (`1.765/1.977` nhãn, `+14` nhãn ròng và `+17` từ) trong khi tỷ lệ dòng rác giữ nguyên ở mức `11,5%`.
- Bước xóa chữ gốc giữ liền mạch hơn các đường cong đồ thị, dòng chảy màu, tia sáng chéo và nhánh hình vẽ ngay cả khi nét chữ đen đè trực tiếp và cắt nét vẽ thành nhiều đoạn rời bên trong khung xóa. Đối chiếu trên toàn bộ 80 sơ đồ đã dịch (không có ca nào suy thoái) và hoàn tất kiểm chứng dịch thực tế nốt 20 sơ đồ cuối cùng (đủ trọn 100/100 sơ đồ mẫu): 20/20 ảnh cuối đạt sạch không cảnh báo.

## [1.0.50] - 2026-12-22
- Dịch chữ trên ảnh (Bước 2.5) giữ nguyên được các đường cong đồ thị, đường chéo và mũi tên màu mảnh chạy sát hoặc vắt qua phía sau chữ gốc (như đường cong đẳng entropy trên đồ thị nhiệt động lực học, đường phản ứng trên biểu đồ năng lượng hay mũi tên màu trong sơ đồ kỹ thuật), nên xóa sạch chữ ngay trong một khung gọn mà không ăn vào nét vẽ hay phải chia nhiều hộp nhỏ chắp vá. Chữ đen hoặc chữ có viền nằm trên nền nhiều màu (cánh hoa, bản đồ, biểu đồ màu) vẫn được xóa sạch không để lại bóng mờ.
- Bước đọc chữ trên ảnh (OCR) ít bỏ sót nhãn hơn ở các sơ đồ có nhiều dòng sát nhau hoặc có hình khối lớn: khung dòng không còn bị kéo phình bởi ký tự nhiễu hay nét hình kề cạnh làm nuốt mất dòng chữ ngay bên dưới, đồng thời loại bỏ các khối hình vẽ quá khổ bị nhận nhầm thành từ để các nhãn thật nằm bên trong vẫn được nhận diện đầy đủ. Kiểm chứng dịch mới từ đầu trên toàn bộ 26 sơ đồ bị ảnh hưởng trong bộ 60 sơ đồ mẫu: 26/26 đạt sạch không cảnh báo, không có lỗi hồi quy nào.

## [1.0.49] - 2026-12-22
- Dịch chữ trên ảnh (Bước 2.5) xóa chữ gốc sạch hơn trên ảnh nhiều màu và ảnh có hiệu ứng chữ: chữ màu nằm trên nền màu có độ sáng gần bằng nhau (như chữ tím, đỏ, vàng trên bản đồ, đồ họa khí hậu hay biểu đồ màu) nay được nhận diện và xóa sạch mà vẫn giữ nguyên đường bờ, mảng nền nhiều vùng, nền chuyển sắc và các đường kẻ ngang khác màu chạy phía sau; chữ có quầng sáng hoặc viền sáng trên nền phẳng cũng được xóa gọn cùng thân chữ, không còn để lại vầng mờ quanh nhãn mới.
- Nhãn xoay xiên trên hình (như chữ dọc theo mũi tên chéo, đồ thị pha hay sơ đồ kỹ thuật) nay giữ đúng cỡ chữ tự nhiên và ưu tiên nằm gọn trên một dòng thay vì bị co nhỏ bất thường hay tự ngắt dòng khi khung vừa đủ rộng. Kiểm chứng dịch mới lại toàn bộ 40 sơ đồ khoa học mẫu (437 nhãn, gồm cả nhãn xoay và chữ in nghiêng): không có lỗi hồi quy nào, các ca chữ màu đồng độ sáng và nhãn xoay xiên trước đây khó xử lý nay đạt sạch ngay từ lượt đầu.

## [1.0.48] - 2026-12-22
- Dịch chữ trên ảnh ở chế độ tài liệu dài (trên 35 trang, khi người dùng bật dịch ảnh) nay xử lý được cả hình có chữ nhỏ hoặc mờ: mỗi subagent dịch ảnh được cung cấp kèm đường dẫn PDF gốc (chỉ dùng cho lệnh chụp lại trang, không mở trực tiếp cả cuốn) và mã khúc tương ứng, nên khi gặp ảnh mờ có thể tự chụp lại riêng đúng trang đó ở độ phân giải cao và cắt lại cho rõ nét trước khi đọc chữ và ghi đè tiếng Việt.

## [1.0.47] - 2026-12-21
- Siết chặt lớp bảo vệ của bản dịch HTML xuất ra: thẻ bảo mật CSP, lớp chắn liên kết MathJax và kịch bản in theo kích thước trang (`Ctrl+P`) vẫn được gắn đúng ngay cả khi thuộc tính của thẻ `<head>`, `<style>`, `<script>` hay `<section>` có chứa dấu `>` trong ngoặc kép/đơn; đồng thời Auto-QA chặn thêm các thuộc tính SVG (`fill`, `stroke`, `filter`, `clip-path`, `mask`, `marker*`, `cursor`) trỏ `url(...)` ra địa chỉ bên ngoài (vẫn cho phép tham chiếu nội bộ `#id` và ảnh nhúng `data:image/*`).
- Chặn đọc nhầm lối tắt (symlink/junction) ở tệp PDF, tệp HTML bản nháp và tệp đặc tả cắt ảnh đầu vào, kèm giới hạn đuôi `.json`, dung lượng tối đa 10 MB và số mục cắt an toàn cho tệp đặc tả cắt ảnh.
- Tránh nguy cơ treo CPU do biểu thức chính quy quay lui bậc hai khi kiểm định bảng Markdown hoặc quy tắc CSS bất thường, nhắc thoát dấu nháy đơn trong đường dẫn PDF khi điều phối subagent ở chế độ tài liệu dài, và kiểm tra định dạng số phiên bản khi chạy tay quy trình phát hành trên GitHub. Cách sử dụng và kết quả dịch bình thường không thay đổi.

## [1.0.46] - 2026-12-20
- Tiêu đề lặp đầu trang và chân trang (`[HEADER]`/`[FOOTER]`) nay được giữ thống nhất xuyên suốt cả tài liệu dài: khi chia lô hoặc chia khúc bằng subagent, khúc đầu chốt mẫu tiêu đề lặp đầu trang (tên sách, tên tạp chí, tên chương) và mẫu chân trang (kiểu ghi `Trang N`) ngay trong bảng thuật ngữ dùng chung `work/glossary.md`, các khúc sau bám theo và chỉ ghi nối thêm dòng mới khi sang chương mới đổi header. Thử trên tài liệu mẫu 36 trang có header/footer dài và đổi chương vắt ranh giới khúc với Gemini Hydrogen Medium: khớp 100% từng chữ trên cả 36 trang.
- Gói tải về `skill-luka-loop.zip` gọn hơn: loại `README.md` khỏi gói (tài liệu hướng dẫn cùng ảnh minh họa vẫn ở trang GitHub; giữ nguyên `version.txt`, `LICENSE`, `THIRD_PARTY_NOTICES.md` và toàn bộ chỉ dẫn/script của skill).

## [1.0.45] - 2026-12-18
- README: hướng dẫn rõ hơn cho tài khoản Gemini miễn phí: mỗi lượt chỉ nên dịch liên tục tối đa khoảng **100 trang**, và tổng số trang dịch trong một ngày không nên quá khoảng **300 trang**, để tránh hết hạn mức giữa chừng. Bỏ lời khuyên đổi sang tài khoản Gmail khác khi hết hạn mức. Skill không thay đổi.

## [1.0.44] - 2026-12-18
- Chế độ dịch tài liệu dài (trên 35 trang) nhẹ hơn: mỗi subagent dịch nhận một tệp PDF riêng chỉ gồm các trang của khúc mình cộng 1 trang kế tiếp để đọc, không còn phải nạp cả cuốn sách. Thử trên 3 sách thật (83–383 trang): các tệp khúc cộng lại xấp xỉ dung lượng tệp gốc, khúc lớn nhất 2–4 MB, chữ khớp đủ 100% số trang.
- Câu văn vắt qua ranh giới hai khúc được nối như một người dịch viết tiếp bản dở của đồng nghiệp: khúc trước nhìn trang đầu của khúc sau để hiểu trọn câu rồi dịch phần đầu câu; khúc sau đọc trang cuối bản dịch của khúc trước rồi viết nốt câu cho liền mạch, không lặp và không mất chữ. Bảng hay mục đang dở ở ranh giới cũng được nối đúng (trang sau lặp lại hàng tiêu đề bảng đã dịch). Thử với Gemini Hydrogen trên một tài liệu mẫu 50 trang có câu và bảng vắt đúng ranh giới khúc: đạt cả hai.
- Agent chính gửi cho mỗi subagent (dịch, dịch ảnh, dựng bố cục) nguyên văn một bản hướng dẫn mẫu, nên quy tắc đến tay mọi subagent đầy đủ và như nhau: subagent dịch biết cách xử lý trang scan và trang cần cắt hình thủ công, subagent dựng bố cục không sửa khung CSS chung của cả tài liệu. Ảnh cần dịch chữ được chia sẵn thành từng lô tối đa 8 ảnh, mỗi subagent dịch ảnh chỉ đọc lô của mình.
- Khi phiên bị gián đoạn (hết hạn mức, lỗi giữa chừng), Agent làm tiếp từ chỗ dở: giữ các khúc đã dịch xong, chỉ giao lại khúc còn thiếu; lỗi kiểm định ở bước đóng gói được sửa ngay trong tệp của khúc chứa trang lỗi.
- Chia sách khi môi trường không có PyMuPDF (bộ dự phòng) không còn làm phình dung lượng: trước đây mỗi phần có thể kéo theo hình ảnh của cả cuốn sách (một cuốn 995 trang chia ra 346 MB thay vì 48 MB). Thử trên 8 sách: dung lượng các phần nay ngang bản chia bằng PyMuPDF, chữ và mục lục khớp 100%.
- Yêu cầu *"dịch cả hình"* nay cũng được hiểu là bật dịch chữ trên ảnh. Chỉ dẫn được dọn lại: bỏ ghi chú in khổ A4 còn sót, nói rõ cần làm gì khi đọc nhãn trên ảnh quá giờ (giữ ảnh gốc), và với hình mờ thì dựng lại trang ở độ phân giải cao rồi cắt lại.
- README: dung lượng gói cập nhật thành khoảng 300 KB.

## [1.0.43] - 2026-12-18
- Dịch chữ trên ảnh (Bước 2.5) không còn có thể treo cả phiên vì một ảnh khó đọc: mỗi lần đọc nhãn bằng Tesseract dừng sau tối đa 60 giây. Lần đọc quá giờ được bỏ qua kèm cảnh báo để Agent kiểm tra lại ảnh; nếu cả ảnh không đọc được thì Agent giữ ảnh gốc và để nhãn trong chú thích, quy trình dịch vẫn tiếp tục. Với ảnh bình thường, kết quả đọc nhãn không đổi (đo trên 100 sơ đồ mẫu: giống hệt bản trước).
- Siết kiểm tra đầu vào của công cụ dịch ảnh (tên ngôn ngữ OCR) và dọn một khai báo trùng trong phần kiểm định HTML; không ảnh hưởng tới bản dịch.

## [1.0.42] - 2026-12-18
- Bản dịch in ra PDF đẹp như trên màn hình: mở tệp HTML bằng Chrome hoặc Edge, nhấn **Ctrl+P** rồi chọn **Lưu dưới dạng PDF**, mỗi trang của bản dịch thành đúng một trang PDF cùng kích thước, giữ nguyên bố cục, màu nền, bảng, sơ đồ và công thức (không còn bị ép về khổ A4 với chữ nhỏ và lề rộng). Không cần chỉnh khổ giấy hay lề trong hộp thoại in. Thông báo cuối của Agent hướng dẫn luôn cách làm này. Cách hiển thị trên màn hình không thay đổi. Nên in từ máy tính, cửa sổ trình duyệt mở rộng bình thường: nếu cửa sổ hẹp hơn trang (điện thoại, cửa sổ thu nhỏ), trang được in theo khổ tỷ lệ A4 dự phòng. Thử trên 3 bản dịch mẫu (35 trang, có công thức, trang rộng và trang khổ ngang): mỗi trang HTML ra đúng một trang PDF.

## [1.0.41] - 2026-12-17
- Sơ đồ đơn giản (lưu đồ, cây quyết định, sơ đồ tổ chức, chu trình, làn xử lý, sơ đồ kiến trúc…) nay có thể được dựng lại bằng một hình SVG nằm ngay trong trang, thay cho ô HTML kèm lớp đường nối. Đường gấp khúc, vòng lặp, rẽ nhánh và hợp nhánh vì thế nối đúng vào từng ô, chữ được ngắt dòng gọn trong ô. Hình co giãn theo đúng chỗ của nó trong bản gốc (cả bề ngang trang, trang rộng hay một cột của bố cục 2 cột) và chữ trong sơ đồ không nhỏ hơn cỡ 13. Biểu đồ số liệu, hình kỹ thuật và ảnh chụp vẫn giữ nguyên ảnh gốc, không bị vẽ lại. Thử trên một tài liệu mẫu 10 trang có 11 sơ đồ và 4 biểu đồ, ảnh: cả 11 sơ đồ được dựng lại, cả 4 hình số liệu giữ ảnh.

## [1.0.40] - 2026-12-17
- Bước chuẩn bị đầu phiên không còn có thể đứng chờ cả phút khi môi trường không cài được PyMuPDF (thường gặp ở Gemini Task bản miễn phí): lần thử cài chỉ chờ mạng tối đa khoảng 10 giây rồi chuyển ngay sang bộ dự phòng, và không gọi mạng thêm để kiểm tra phiên bản `pip`. Môi trường cài được PyMuPDF vẫn cài như trước.

## [1.0.39] - 2026-12-16
- Trang bản dịch không còn co lại thành một dải mỏng khi trang gốc để trắng hoặc chỉ có vài dòng (trang mở chương, trang chuyển phần, mục lục ngắn): khi xem trên màn hình, mỗi trang cao tối thiểu `800px` (trang bảng khổ ngang `600px`), nên vẫn nhận ra đó là một trang riêng như trong bản gốc. Trang có nội dung đầy vẫn tự giãn theo chữ như trước, và bản in hay PDF không thay đổi. Trang gốc để trắng được giữ lại kèm một dòng chú thích mờ *(Trang này để trống trong bản gốc.)* thay vì bị bỏ đi. Đối chiếu trên 445 trang bản dịch thật: chỉ 2 trang thưa thay đổi chiều cao, mọi trang khác giữ nguyên.

## [1.0.38] - 2026-12-16
- Chế độ dịch tài liệu dài (`si_long_doc.md`) nay chỉ bật khi tài liệu **trên 35 trang** (trước đây trên 30 trang): tài liệu đến 35 trang được dịch trọn trong một phiên, không phải chia khúc.
- Mỗi khúc giao cho subagent dài **tối đa 20 trang** (trước đây 16 trang; `plan-chunks --max-pages`, mặc định `20`), vẫn chia đều nên không có khúc cuối chỉ vài trang: 36 trang thành 2 khúc 18 trang, 60 trang thành 3 khúc 20 trang, 100 trang thành 5 khúc. Ít khúc hơn nghĩa là ít lượt subagent hơn và ít chỗ nối giữa các khúc hơn.

## [1.0.37] - 2026-12-16
- Gọn mã bên trong, không đổi cách dùng: bước kiểm tra đường dẫn (giữ cho các script chỉ đọc, ghi và dọn tệp bên trong thư mục làm việc, chặn mọi lối tắt symlink/junction trỏ ra ngoài) trước đây được chép lại ở 9 nơi, nay dùng chung một chỗ, nên về sau sửa hay siết chặt quy tắc chỉ cần làm một lần. Tên lệnh, tham số, thông báo lỗi và kết quả dịch giữ nguyên; đã đối chiếu trên Debian 12 với symlink thật cho kết quả giống hệt bản trước.

## [1.0.36] - 2026-12-15
- Gói `skill-luka-loop.zip` chỉ còn **6 tệp trong `scripts/`** thay vì 43: toàn bộ thư viện `scripts/luka/` được gộp nguyên văn vào một tệp `scripts/_luka.py`. Ở Bước 0, Agent của Gemini Task tải ít tệp hơn hẳn nên nạp skill nhanh và ổn định hơn, tránh làm máy chủ quá tải. Tên lệnh, tham số và kết quả không đổi: mọi tính năng (chia sách, dịch ảnh, chế độ tài liệu dài với subagent) giữ nguyên, và kết quả của các lệnh trên bản gộp được đối chiếu giống hệt bản gốc. Gói nhẹ hơn một chút (khoảng 280 KB) nhờ nén một tệp lớn hiệu quả hơn nhiều tệp nhỏ.
- README: dung lượng gói cập nhật thành khoảng 280 KB.

## [1.0.35] - 2026-12-15
- Chế độ dịch tài liệu dài (`> 30` trang, `si_long_doc.md`): giảm kích thước mỗi khúc giao cho subagent từ tối đa 25 trang xuống **tối đa 16 trang** (`plan-chunks --max-pages`, mặc định `16`), vì khúc 25 trang dễ làm subagent quá tải. Ngưỡng bật chế độ subagent vẫn là trên 30 trang; tài liệu 31–32 trang vẫn chia 2 khúc, tài liệu dài hơn chia thành nhiều khúc nhỏ hơn (vd 60 trang thành 4 khúc 15 trang, 100 trang thành 7 khúc).

## [1.0.34] - 2026-12-15
- Dịch chữ trên ảnh (Bước 2.5, `translate_figure.py` và `si_figure.md`) nay hỗ trợ đầy đủ **chữ in nghiêng (`italic`)** cho cả nhãn chữ thẳng/xoay lẫn chữ chạy cong:
  - Tự động chọn đúng bản chữ nghiêng của bộ phông tiếng Việt theo đủ 4 độ đậm (`Inter-Italic`, `Inter-MediumItalic`, `Inter-SemiBoldItalic`, `Inter-BoldItalic`, dự phòng `Noto Sans Italic` / `DejaVu Sans Oblique`) để giữ trọn kiểu nhấn in nghiêng như ảnh gốc.
  - Làm khít hợp đồng hướng dẫn và kiểm tra môi trường (`translate_figure.py check` báo đủ 4 phông thường/đậm/nghiêng/đậm-nghiêng; `si_figure.md` ghi khớp đủ 4 mức độ đậm và tùy chọn `italic`). Mã nguồn OCR và tách hình giữ nguyên.

## [1.0.33] - 2026-12-15
- Dịch chữ trên ảnh (Bước 2.5, `translate_figure.py` và `si_figure.md`) giữ cỡ chữ đồng đều giữa các nhãn trong cùng một cụm thay vì bị thu nhỏ lẻ loi một dòng:
  - Hỗ trợ gom cụm đồng cỡ (`group`): công cụ tự đo 2 lượt để đồng bộ cỡ chữ cho toàn bộ các nhãn cùng cấp bậc/cùng cụm (kể cả nhãn xoay góc `angle`), triệt tiêu tình trạng cỡ chữ nhảy lệch theo chiều cao nét chữ gốc hoặc dấu tiếng Việt.
  - Khi một nhãn bị co nhỏ dưới cỡ mục tiêu (hoặc kéo tụt cả cụm), bước `apply` in ngay cảnh báo `WARN` kèm kích thước khung cần nới (`needs WxH px`), giúp Agent biết chính xác cần nới rộng `draw_box` sang khoảng trống xung quanh bao nhiêu để giữ cỡ chữ lớn đều nhau mà không phải đoán mò. Mã nguồn OCR và tách hình giữ nguyên.

## [1.0.32] - 2026-12-15
- Tinh chỉnh chỉ dẫn dịch chữ trên ảnh (`si_figure.md`, `si_translation.md`) giúp lọc sạch nhãn rác OCR và giữ đúng những gì không cần dịch:
  - Khi lập đặc tả Việt hóa ảnh (Bước 2.5), lấy danh sách nhãn `[FIG-LABELS]` đã chốt từ Pha Dịch kết hợp ảnh gốc làm chuẩn (kiểm đủ mọi vị trí nhãn lặp và nhãn nhỏ/nghiêng), chỉ dùng kết quả OCR để tra tọa độ và màu sắc — nhờ đó loại bỏ các dòng rác do OCR nhận nhầm nét vẽ, cắt gọn vùng xóa khi OCR gộp nhầm đường chỉ dẫn hay công thức bên cạnh, và đối chiếu ngược với `[FIG-LABELS]` ở bước kiểm duyệt ảnh cuối.
  - Mở rộng danh sách không cần dịch trên ảnh (đồng bộ giữa `si_figure.md` và `si_translation.md`) gồm **tên riêng sản phẩm, thương hiệu, tổ chức, mã hiệu, URL**, chữ đánh dấu hình con (`(a)`, `(b)`) và ký hiệu/viết tắt chuẩn (`pH`, `ATP`, `mRNA`…). Mã nguồn xử lý ảnh và kết quả OCR giữ nguyên.

## [1.0.31] - 2026-12-14
- Dịch chữ trên ảnh (Bước 2.5, `translate_figure.py`) cải thiện độ sạch ở bước xóa chữ gốc trong các tình huống khó:
  - Xóa sạch nhãn chữ nằm vắt ngang giữa nền trắng và mảng hình màu (cánh hoa, ô màu, vùng tô minh họa…) mà không để sót nét chữ đen trên phần mảng màu, đồng thời giữ nguyên ranh giới màu tự nhiên giữa nền và hình thay vì đục lỗ trắng phẳng.
  - Xóa sạch nhãn chữ đậm hoặc chữ sát mép khung (`pad: 0`–`1`) mà không nhận nhầm nét chữ đứng hay nét chữ đậm là viền hộp hay mảng hình cần bảo vệ, trong khi vẫn giữ nguyên khung viền, trục đồ thị và nền bo tròn bên ngoài vùng chữ.
  - Kết quả nhận dạng nhãn OCR và tách hình giữ nguyên.

## [1.0.30] - 2026-12-14
- Tăng tốc độ dịch và tinh gọn quy trình cho cả tài liệu ngắn lẫn tài liệu dài:
  - Nâng ngưỡng kích hoạt chế độ điều phối subagent từ trên 20 trang lên **trên 30 trang**, và kích thước mỗi khúc mặc định từ tối đa 15 trang lên **tối đa 25 trang** — giúp tài liệu 21–30 trang dịch trực tiếp nhanh gọn hơn mà không tốn lượt chia khúc, còn tài liệu trên 30 trang ít khúc hơn và giảm thời gian chờ chuyển giao giữa các subagent.
  - Tách trọn hướng dẫn dịch chữ trên ảnh (Bước 2.5) sang tệp chuyên biệt `si_figure.md` nạp theo nhu cầu: khi bạn chỉ dịch PDF thông thường (mặc định tắt dịch ảnh), `SKILL.md` nhẹ hơn và không phải nạp phần hướng dẫn dịch ảnh.
  - Khi bật dịch chữ trên ảnh ở tài liệu dài trên 30 trang: hệ thống tự gom danh sách ảnh có nhãn chữ từ các khúc đã dịch (`fig_labels.json`), giao cho các subagent dịch ảnh chạy song song cuốn chiếu (tối đa 3–4 subagent, mỗi lô 6–8 ảnh) đọc trực tiếp `si_figure.md`, rồi tổng hợp một bảng ánh xạ duy nhất (`translated_figs.json`) cho pha dựng bố cục mà không lo ghi đè lẫn nhau. Nếu riêng một hình có chữ quá nhỏ hoặc mờ, công cụ chỉ dựng lại đúng trang đó ở độ phân giải cao rồi cắt lại đúng hình đó thay vì tách lại toàn bộ tệp PDF.

## [1.0.29] - 2026-12-14
- Dịch chữ trên ảnh (Bước 2.5, `translate_figure.py`) được nâng cấp toàn diện ở bước xóa chữ gốc và vẽ chữ tiếng Việt:
  - Hỗ trợ xoay riêng từng nhãn (`angle` từ `-360°` đến `360°`, không cần PyCairo): vẽ sắc nét nhãn trục tung đọc từ dưới lên (`90°`), trục tung phải (`-90°`), và nhãn nghiêng theo phối cảnh sơ đồ (`45°`, `-30°`…).
  - Căn lề dọc theo phần mực chữ thật thay cho khung biên có khoảng trống của phông chữ, giúp chữ tiếng Việt có dấu mũ, dấu nặng hay dấu hỏi cân giữa đẹp mắt và không bị cắt dấu khi nằm trong ô hẹp.
  - Sửa lỗi xóa sót chữ gốc khi nét chữ chạm vào viền hộp, trục đồ thị, lưới logarit hoặc đường viền mảnh màu nhạt, đồng thời thu gọn độ giãn vùng xóa trên thanh/ô rất hẹp để không làm loang nền ra xung quanh; đường viền, trục và nền quanh ô bo tròn vẫn được giữ nguyên vẹn.
  - Bước `ocr` xuất màu nền theo đúng hệ RGB (`bg_rgb`) để Agent dùng trực tiếp cho `bg_color`, và bước `apply` in cảnh báo định lượng ngay khi một nhãn xóa trượt `0` pixel hoặc bị tràn khung vẽ, giúp Agent tự sửa chính xác hơn trong tối đa 3 vòng.
  - `SKILL.md`: ghi rõ thêm các giá trị hợp lệ của `weight` (`"regular"|"bold"`) và mặc định `pad` (`3` px; dùng `0` cho thanh/ô hẹp sát viền). Kết quả nhận dạng nhãn OCR và tách hình giữ nguyên.
- README: đưa liên kết tải `skill-luka-loop.zip` lên đầu trang để dễ tìm hơn.

## [1.0.28] - 2026-12-14
- Chế độ dịch tài liệu dài (`> 20` trang, `si_long_doc.md`): Agent chính nay hiển thị một dòng cập nhật tiến độ ngắn gọn bằng tiếng Việt theo thời gian thực ở mỗi mốc chuyển pha và chuyển khúc (sau khi chia khúc, sau từng khúc dịch, sau khi chốt giao diện chung, khi dựng bố cục song song và khi bắt đầu đóng gói) mà không dừng giữa chừng — giúp bạn luôn theo dõi được quá trình dịch thay vì chỉ thấy thông báo chung `All subagents completed`.

## [1.0.27] - 2026-12-14
- Cải thiện độ ổn định của chế độ dịch tài liệu dài bằng subagent (`si_long_doc.md`):
  - Khúc dài trên 6 trang nay được **ghi nối dần** theo từng lô (5–6 trang khi dịch, 3–4 trang ngay sau khi xem lại trang gốc ở pha dựng bố cục) thay vì ghi một lần cả 15 trang, giúp tránh chạm giới hạn độ dài đầu ra mỗi lượt và tránh phải viết lại khúc.
  - Subagent dịch có sẵn đầy đủ hướng dẫn cắt lại ảnh Nhóm B bị thiếu hoặc cắt hỏng (`crop` kèm cấu trúc tệp đặc tả và nguyên tắc không cắt tay sơ đồ đơn giản Nhóm A) cùng lời nhắc dịch đủ 100% không rút gọn ngay trong `si_long_doc.md`, không phải mở đọc lại `SKILL.md`.
- README: bổ sung ưu điểm dịch chữ trong ảnh, làm rõ lợi thế chạy nền trên máy ảo của Gemini Task (vẫn hoàn thành khi tắt máy), và sắp xếp lại mục Nguồn gốc cùng Tuyên bố từ chối trách nhiệm lên trước phần thông tin kỹ thuật.

## [1.0.26] - 2026-12-13
- Chế độ dịch tài liệu dài (`> 20` trang) bằng subagent (`si_long_doc.md`): với tài liệu trên 20 trang, Agent chính tự chia thành các khúc cân bằng tối đa 15 trang và giao cho các subagent mới xử lý trong ngữ cảnh sạch thay vì dồn toàn bộ vào một phiên dài — nhờ vậy các trang sau (nhất là từ trang 40 trở đi) vẫn tuân thủ đầy đủ cả chỉ dẫn dịch lẫn chỉ dẫn bố cục ngang với tài liệu ngắn chỉ bằng một câu lệnh duy nhất. Tài liệu từ 20 trang trở xuống giữ nguyên luồng trực tiếp và không phải nạp thêm chỉ dẫn tài liệu dài.
- Giữ liền mạch toàn cuốn khi chia khúc: pha dịch chạy tuần tự để nối thông bảng thuật ngữ (`work/glossary.md`) và gối đầu 1 trang ranh giới cho câu hoặc bảng vắt giữa hai khúc (không dịch trùng); pha dựng bố cục tự chọn tối thiểu 10 trang tiêu biểu rải đều trên toàn tài liệu để chốt một bộ giao diện chung trước khi dựng các khúc song song cuốn chiếu, sau đó tự lắp ghép, kiểm tra đủ 100% số trang và chặn trang bị mất phần lớn nội dung trước khi đóng gói HTML.
- Làm rõ các thuật ngữ kỹ thuật trong chỉ dẫn cho Agent (`SKILL.md`, `si_long_doc.md`, `si_translation.md`, `si_layout.md`) bằng cách mở ngoặc kèm thuật ngữ tiếng Anh chuẩn cho những khái niệm dễ hiểu nhầm (bảng xoay 90° dựng nằm ngang theo chiều đọc bình thường, chạy song song cuốn chiếu, không tái sử dụng subagent cũ, các kiểu đường nối sơ đồ).
- README: dung lượng gói cập nhật thành khoảng 300 KB.

## [1.0.25] - 2026-12-13
- Bộ dự phòng tách hình (khi không dùng PyMuPDF): không còn từ chối oan các tệp PDF mở xem bình thường nhưng có đặt mật khẩu hạn chế in/sao chép (*owner password*, rất phổ biến ở sách giáo khoa và bài báo khoa học); vẫn chặn đúng các tệp khóa mật khẩu mở tệp.
- Bộ dự phòng tách hình tiết kiệm bộ nhớ hơn và tránh tràn RAM trên trang khổ lớn hoặc khi tách hình ở độ phân giải cao: chỉ kết xuất đúng vùng hình cần cắt khi cả trang vượt trần 25 triệu điểm ảnh, thu hồi ngay bộ nhớ sau khi đóng tệp PDF, và chặn sớm ảnh nhúng quá lớn trước khi giải mã.
- Dịch chữ trên ảnh (Bước 2.5): tăng cường an toàn đường dẫn (chỉ đọc/ghi trong thư mục làm việc), kiểm tra kích thước ảnh trước khi giải mã để tránh tràn RAM, kiểm tra chặt thông số đầu vào và báo lỗi rõ ràng hơn. Kết quả nhận dạng nhãn giữ nguyên.
- Tách hình song song trên tài liệu nhiều trang: dừng sớm ngay khi vượt giới hạn 1.000 hình và không còn để sót ảnh tạm trong thư mục làm việc khi dừng sớm hoặc chuyển về chạy đơn luồng. Logic tách hình không đổi, kết quả đo DocLayNet giữ nguyên.
- README: dung lượng gói cập nhật thành khoảng 280 KB.

## [1.0.24] - 2026-12-13
- Cập nhật `THIRD_PARTY_NOTICES.md` và `README.md` để bổ sung đầy đủ thông tin giấy phép cho các thư viện và công cụ bên thứ ba dùng trong tùy chọn dịch chữ trên ảnh (Tesseract OCR, `pytesseract`, OpenCV, NumPy, PyCairo tùy chọn, Fontconfig và các phông chữ hệ thống); mã nguồn và chỉ dẫn cho Agent không đổi.

## [1.0.23] - 2026-12-12
- Dịch chữ trên ảnh (Bước 2.5): bước đọc nhãn (`translate_figure.py ocr`) làm lại thành 2 giai đoạn. Đầu tiên quét cả ảnh để tìm các dòng chữ, sau đó cắt riêng từng dòng ra đọc lại. Nhờ vậy đọc được nhãn nằm trên dải màu, ô màu, đọc đủ nhãn trước đây bị cắt cụt, và khung chữ ôm sát chữ hơn nên `apply` ít xóa nhầm mũi tên, vạch chia hay nét hình. Các mẩu hình vẽ (lá cây, cánh quạt, hoa văn) bị đọc nhầm thành chữ giảm mạnh. Đo trên 100 sơ đồ khoa học: tìm được 88,6% nhãn (trước 87,1%), dòng rác giảm từ 37,4% xuống 11,6%.
- `SKILL.md`: Agent chỉ đưa vào bản dịch ảnh những nhãn có chữ cần Việt hóa; số, số trên trục, đơn vị, ký hiệu và công thức toán/lý/hóa được giữ nguyên nét gốc. Mỗi hình được chạy `apply` tối đa 3 lần; nếu sau đó vẫn còn lỗi nặng (sót chữ tiếng Anh cần dịch, mất nét hình hay số liệu) thì giữ ảnh gốc và đặt bản dịch nhãn dưới hình.

## [1.0.22] - 2026-12-12
- Tùy chọn mới **dịch chữ trực tiếp trên ảnh** (Bước 2.5, tắt mặc định, chỉ chạy khi người dùng yêu cầu): với hình Nhóm B có nhãn tiếng Anh (sơ đồ, biểu đồ chụp), Agent dùng `scripts/translate_figure.py` để đọc nhãn bằng OCR (Tesseract), xóa chữ cũ và viết nhãn tiếng Việt vào đúng chỗ trên ảnh, giữ màu chữ và nền gốc; nhãn chữ trắng trên ô màu, nhãn xoay và nhãn uốn cong đều được hỗ trợ. Khi không bật, hình vẫn giữ nguyên và bản dịch nhãn đặt dưới hình như trước.
- Auto-QA (`pack_html.py`) chặn bản dịch dựng sai khung trang hoặc sai chữ: mỗi trang phải là `<section id="pdf-page-N" class="pdf-page">`, cỡ chữ gốc `18px`, thân bài `1rem` bằng font `Inter`, và không khai báo font nào khác (ví dụ font có chân chép từ bản gốc); riêng bảng, chú thích, nhãn vẫn được dùng cỡ nhỏ hơn như `si_layout.md` cho phép. Trước đây Agent đôi khi bỏ qua Base CSS, dựng thân bài bằng font khác cỡ `14.5px` mà vẫn đóng gói được. Danh sách Auto-QA trong `SKILL.md` có thêm mục 9.
- Bản phát hành chỉ được đóng gói sau khi ruff và toàn bộ bộ test chạy đạt trên chính tag đó.
- README: dung lượng gói cập nhật thành khoảng 270 KB.

## [1.0.21] - 2026-12-12
- Bảng mà bản gốc in xoay 90° trên trang dọc (tác giả thiết kế cho khổ ngang), hoặc bảng trên trang gốc khổ ngang, nay được dựng thẳng trên trang khổ ngang `.page-landscape` rộng `1300px` thay vì bị ép vào trần `1000px`: trên màn hình hẹp bảng cuộn ngang thay vì bóp cột, và khi in (Ctrl+P > Lưu thành PDF) riêng các trang này ra khổ A4 ngang, các trang khác vẫn A4 dọc. Quy tắc `.page-wide` cho sơ đồ giữ nguyên.
- Độ rộng cột bảng do trình duyệt tự chia theo nội dung: Agent không còn dùng `table-layout: fixed` kèm `<colgroup>` chia % cho mọi cột, nên cột nhiều chữ tự rộng, cột chỉ có "Có/Không" tự hẹp, và tên riêng, thuật ngữ trong ô bảng không bị cắt giữa chữ. Danh sách tự kiểm trước khi đóng gói có thêm hai mục này.

## [1.0.20] - 2026-12-11
- Thông báo lỗi và cảnh báo của các script dùng đúng tên tham số và lệnh của bản Linux (`--out-dir`, `--pdf`, `--spec`, `--html`, `--out`, `--clean-dir`, `--plan-out`, `--probe-pages`, `--max-chapter-pages`, `--pages`, `--jpeg-quality`; `render`/`crop`) thay cho tên kiểu PowerShell thừa kế từ Luka-Loop (`-OutDir`, `-HtmlPath`, `RenderPages`…), để Agent không phải đoán khi gặp lỗi. Lệnh và tham số dùng để chạy không đổi.
- Auto-QA báo mọi `<img>` có `src` rỗng, bỏ ngoại lệ cho khung lightbox của giao diện đọc (reader shell) mà bản này không còn chèn; thông báo thiếu bộ lọc liên kết MathJax nói rõ do `pack_html.py` chèn. Gỡ thêm phần mã thừa của tính năng transcript và xuất PDF đã bỏ ở bản 1.0.18.
- Logic tách hình không đổi, nên kết quả đo DocLayNet giữ nguyên.

## [1.0.19] - 2026-12-11
- Agent cắt lại ảnh bị cắt hỏng rõ ràng: trước đây chỉ hình bị tách sót mới được cắt thủ công, còn ảnh đã tách nhưng hỏng chỉ được xem rồi vẫn dùng. Nay ảnh Nhóm B thiếu một phần hình, mất nhãn trục (axis labels, tick labels), chú giải (legend) hay chữ trong hình, hoặc dính chữ ngoài hình (đoạn văn, chú thích hình) được `render` trang rồi `crop` lại, dùng `out_name` mới thay ảnh cũ. Hình bị gộp không nằm trong danh sách, vì các hình con (a), (b) thường thuộc cùng một hình. Sơ đồ đơn giản (Nhóm A) bị cắt hỏng vẫn được dựng lại bằng HTML/CSS.
- README: câu giải thích việc Agent cắt lại hình (phần "Về bộ tách hình") nêu đúng các lỗi được cắt lại: thiếu một phần hình, mất nhãn trục, dính chữ ngoài hình.

## [1.0.18] - 2026-12-11
- Chỉ dẫn dựng bố cục (`si_layout.md`, `si_translation.md`) dùng thuật ngữ chuẩn của ngành web thay cho những từ dịch gượng hoặc sai nghĩa: *Typography*, *sans-serif*, `font-weight` (thay cho "trọng số"), `badge`, *Base CSS*, *media query*, *Pre-flight Checklist*, và "nhiễu (noise)" của bản scan (thay cho "tạp âm", vốn là nhiễu âm thanh). Quy tắc không đổi.
- Bộ dự phòng tách hình dùng đường dẫn tuyệt đối khi gọi `pdftoppm`/`pdfimages`, nên PDF có tên bắt đầu bằng dấu `-` (vd `-mono.pdf`) không còn bị hiểu nhầm thành tùy chọn và làm lỗi bước dựng ảnh trang.
- Dọn mã thừa kế từ bản Windows không bao giờ chạy trên Linux: nhánh xuất PDF, chèn giao diện đọc (reader shell) và tùy chọn `--transcript`. Danh sách thông báo của `pack_html.py` trong `SKILL.md` bỏ dòng `PreserveLayout mode…` và thêm dòng báo bộ lọc liên kết MathJax. Bản dịch tạo ra không đổi.

## [1.0.17] - 2026-12-10
- Chỉ cập nhật README đi kèm gói Skill, mã nguồn và chỉ dẫn cho Agent không đổi: hướng dẫn cách đọc bản dịch khi xong (ngay trong Gemini Task, hoặc tải tệp `.html` về mở bằng trình duyệt, hoặc in ra PDF); nhắc đối chiếu với bản gốc khi dịch tài liệu y khoa, pháp lý hoặc có số liệu quan trọng; ghi rõ mức chờ thêm của bộ dự phòng tách hình và mức dùng ngưỡng miễn phí của Gemini Task.

## [1.0.16] - 2026-12-10
- Chỉ dẫn cho Agent rõ nghĩa hơn ở những từ tiếng Việt có nhiều nghĩa, bằng cách thêm thuật ngữ tiếng Anh trong ngoặc: "lượt" (turn), "mở xem song song" (gọi cùng lúc trong 1 lượt, không phải đặt ảnh cạnh nhau), "chú thích hình" (caption), "ô" trong sơ đồ (node), "đường nối" (connector), "dải" ngang (horizontal band) và "vắt ngang các cột" (span all columns). Quy tắc không đổi.
- Thống nhất tên gọi nhóm trang: "lô" chỉ dùng cho nhóm trang khi dịch (5–6 trang), "cụm" cho nhóm trang khi render và dựng bố cục (3–4 trang), để Agent không nhầm hai kích thước.

## [1.0.15] - 2026-12-09
- Sơ đồ nhiều chữ lưu trong PDF dưới dạng ảnh (lưu đồ, cây quyết định, sơ đồ bậc, chu trình, sơ đồ tổ chức) nay được dựng lại bằng HTML/CSS thay vì giữ ảnh kèm khối nhãn dịch dài: chọn giữ ảnh hay dựng lại theo nội dung hình, không theo cách hình được lưu; khối `[DIAGRAM-A]` ghi vị trí hàng–cột từng ô và liệt kê đủ mọi đường nối. Port từ Luka-Loop.
- Luật dựng sơ đồ chung cho mọi loại: giữ lưới hàng–cột của bản gốc; mọi đường nối phải là đường vẽ thật, không thay bằng chữ mô tả; đường gấp khúc, quay lui, hợp/rẽ nhánh hoặc nối xa vẽ bằng một lớp `<svg>`; điểm đầu–điểm cuối trung thành với bản gốc và độ dài co giãn theo bố cục. Trang có sơ đồ cần thêm bề ngang được nới riêng bằng lớp `.page-wide` (960px, tối đa 1000px); mọi trang khác giữ bề rộng chung.

## [1.0.14] - 2026-12-09
- Chia cột theo từng dải khi dựng bố cục: dải chỉ có chữ phải dùng một khối cột liên tục (`.multi-column-flow`) để trình duyệt tự cân hai cột, thay vì giữ chỗ ngắt cột của bản gốc khiến bản tiếng Việt dài hơn làm một cột dài hẳn ra; lớp lưới chuẩn mới `.col-grid` chỉ dành cho dải có hình hoặc bảng nằm gọn trong một cột (hình đứng yên đúng chỗ như bản gốc, đoạn văn vắt cột được cắt đúng chỗ bản gốc cắt). Port từ Luka-Loop.
- Auto-QA trong `scripts/pack_html.py` từ chối khối `.col-grid` không có hình hay bảng nào và liệt kê các trang `pdf-page-N` cần viết lại thành cột liên tục.

## [1.0.13] - 2026-12-09
- Bản vá bảo mật cho bước kiểm định HTML (Auto-QA) trước khi xuất bản dịch: từ chối các khối `<![CDATA[ ... ]]>` / `<![if ...]>` (trình duyệt kết thúc chúng sớm hơn bộ kiểm tra, nên thẻ chuyển trang tự động hay liên kết nguy hiểm giấu bên trong từng lọt qua) và các liên kết dạng `/\máy-khác/...` (trên Windows, mở tệp HTML từ máy rồi bấm vào sẽ kết nối tới thư mục chia sẻ của máy lạ và có thể lộ thông tin đăng nhập). Muốn hiển thị `<![CDATA[` thành chữ thì viết `&lt;![CDATA[`.
- Công thức toán dùng đúng MathJax `3.2.2` (thay cho `mathjax@3` tự nhảy theo bản mới nhất), để một bản MathJax bị chèn mã độc trong tương lai không thể lọt vào các bản dịch. Hiển thị công thức không thay đổi.
- Bộ dự phòng tách hình không còn giải mã các ảnh nhúng quá lớn (trên 60 triệu điểm ảnh, cùng ngưỡng với PyMuPDF) qua `pdfimages`, tránh PDF độc làm treo hay cạn bộ nhớ.
- Mỗi bản phát hành kèm tệp `hashes.sha256` (dấu vân tay SHA-256 của `skill-luka-loop.zip`) để kiểm tra tệp tải về còn nguyên vẹn; đường dẫn tải không đổi.

## [1.0.12] - 2026-12-09
- Khi dựng bố cục, Agent nhìn lại trang gốc thay vì dựa vào trí nhớ từ lúc dịch: xem các trang tiêu biểu trước khi viết CSS chung, và mở lại ảnh các trang của từng cụm (hoặc render lại ở độ phân giải mặc định) trước khi dựng cụm đó. Danh sách tự kiểm cuối cùng thêm bước so số cột, màu và vị trí của từng trang với ảnh gốc. Thay đổi này sửa lỗi tài liệu dài bị đổi số cột và mất màu bảng.
- README khuyên chia sách dài thành từng phần khoảng 50 trang trở xuống trước khi dịch.

## [1.0.11] - 2026-12-08
- Kiểm thử thêm trên 5 cuốn sách điển hình cần dịch: bộ dự phòng tách hình không kém PyMuPDF; các trang hai bộ khác nhau nhiều đều đã được đối chiếu bằng mắt.
- Bộ dự phòng tách hình tốt hơn trên sách: đọc được ảnh nén CCITT, JBIG2, JPX (qua `pdfimages` của Poppler, cài cùng `pdftoppm`) và ảnh dùng bảng màu, tính nền tô chuyển màu của sơ đồ là ảnh như PyMuPDF, tách dòng và đoạn văn chính xác hơn nên khung hình sát hơn. Đo trên 4.236 trang DocLayNet: 1.549 hình đúng (trước đó 1.543; PyMuPDF 1.517), 146 trang lỗi nặng (PyMuPDF 149).
- Bộ dự phòng: ảnh render không còn vượt giới hạn an toàn 25 triệu điểm ảnh (trước đây vượt khoảng 0,3% do làm tròn dpi lên); trang chữ bị mã hóa hỏng cạnh mục lục được nhận ra như ở PyMuPDF.

## [1.0.10] - 2026-12-08
- Bộ dự phòng tách hình chính xác hơn trên biểu đồ có tiêu đề trục dọc: đọc chữ dọc đúng chiều, không còn dính vào các số trên trục, và không bỏ qua ký hiệu của font Symbol không nhúng. Đo trên 4.236 trang DocLayNet: 1.543 hình đúng (trước đó 1.526; PyMuPDF 1.517), không trang nào kém đi.

## [1.0.9] - 2026-12-08
- Bản phát hành mới được tạo tự động ngay khi đẩy tag phiên bản lên GitHub (kèm ghi chú lấy từ nhật ký thay đổi và tệp `skill-luka-loop.zip`), không cần tạo tay trên web nữa.

## [1.0.8] - 2026-12-08
- Làm rõ cách đánh dấu câu vắt qua hai trang (`<!-- cont -->`): đặt một cặp dấu ở cuối trang trước và đầu trang sau, chia câu tiếng Việt ở chỗ ngắt tự nhiên, để bản HTML nối câu liền mạch mà vẫn giữ đúng bố cục từng trang.

## [1.0.7] - 2026-12-08
- Thêm `version.txt` vào gói tải về để biết đang dùng phiên bản nào; nhật ký thay đổi (`CHANGELOG.md`) chỉ có trên GitHub.

## [1.0.6] - 2026-12-07
- Sửa lỗi: bộ dự phòng render cả MediaBox thay vì CropBox, khiến hình cắt bị lệch trên PDF có lề xén (sách in, PDF nhà xuất bản).
- Mỗi lần gọi `pdftoppm` dừng sau tối đa 120 giây, PDF hỏng không còn làm treo quá trình.
- Bộ dự phòng nhanh hơn khoảng 7%, kết quả giống hệt bản trước (kiểm chứng trên 940 trang DocLayNet).
- Gói Skill (`skill-luka-loop.zip`) được tự đính kèm vào mỗi bản phát hành; README trỏ tới bản phát hành mới nhất.

## [1.0.5] - 2026-12-07
- Bộ dự phòng bỏ qua tự tách hình trên trang quá dày nét vẽ (> 2 MB) và trang chạy quá 30 giây, liệt kê chúng trong `manual_crop_pages` để agent tự render và cắt.
- Thêm bộ test và CI (Python 3.11.2, 3.12, 3.13; cả PyMuPDF lẫn bộ dự phòng).
- Báo lỗi rõ ràng khi chạy trên Python cũ hơn 3.11.

## [1.0.4] - 2026-12-07
- Thêm ảnh demo minh họa vào README.

## [1.0.3] - 2026-12-07
- Thêm `THIRD_PARTY_NOTICES.md`: các thư viện đi kèm và giấy phép của chúng.

## [1.0.2] - 2026-12-07
- Tinh chỉnh câu chữ trong `SKILL.md`.

## [1.0.1] - 2026-12-07
- Điều chỉnh `SKILL.md` cho chính xác hơn.

## [1.0.0] - 2026-12-07
- Phiên bản ổn định đầu tiên: cải thiện chia sách, không bỏ sót thẻ còn lại của tệp Markdown trung gian, quy định độ rộng HTML rõ ràng theo bản gốc một cột hay hai cột.

## [0.2.2] - 2026-12-06
- Cải thiện chất lượng bộ tách hình.

## [0.2.1] - 2026-12-05
- Sửa lỗi thẻ `<!-- cont -->` còn sót trong HTML thành phẩm.

## [0.2.0] - 2026-12-05
- Cải thiện hiệu suất và tốc độ.

## [0.1.1] – [0.1.5] - 2026-12-05
- Cải tiến bộ tách hình; tệp HTML tải về gọn hơn.

## [0.1.0] - 2026-12-04
- Bản thử nghiệm đầu tiên.
