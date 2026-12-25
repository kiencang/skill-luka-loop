# Chất lượng đọc nhãn trên ảnh (dịch ảnh, Bước 2.5)

Đo bước `python3 scripts/translate_figure.py ocr` bằng [`dev/figure_ocr_bench.py`](figure_ocr_bench.py) trên 100 sơ đồ khoa học có đáp án. Tóm tắt từng phiên bản nằm trong [`dev/results/figure-ocr/`](results/figure-ocr/).

## Bộ ảnh (không có trong repo)

- 100 sơ đồ PNG từ Wikimedia Commons (CC BY-SA / CC0 / PD), rộng 765–1280 px, cao từ 503 px trở lên. Lĩnh vực gồm sinh học, y học, hóa, lý, địa chất, kỹ thuật; có cả biểu đồ, ảnh minh họa 3D, nhãn trên dải màu và chữ trắng trên ô màu.
- Bộ ảnh nằm ở `no-upload-dev/images_translation_test/`. Thư mục này bị `.gitignore` chặn, và hook cục bộ từ chối commit hoặc push bất cứ thứ gì trong `no-upload-dev/`. **Không đưa ảnh, SVG, đáp án hay ảnh khung (overlay) lên repo**; chỉ số liệu tổng hợp được ghi vào đây. Test hồi quy trong `tests/` chỉ dùng ảnh tự vẽ.
- Cấu trúc thư mục dữ liệu ghi ở đầu `figure_ocr_bench.py`:
  - `<tập>/manifest.csv`: các cột `id`, `filename`, `sample_ocr_words`;
  - `_svg/<id>.svg`: SVG gốc của ảnh, nếu có;
  - `manual_gt.json`: đáp án chép tay;
  - `_gt/`: đáp án do lệnh `gt` dựng;
  - `<lượt chạy>/`: kết quả của từng lần `run`.
- Đáp án: 73 ảnh lấy chữ từ SVG gốc (`<text>`, `<tspan>`, `flowRoot`, chọn bản tiếng Anh trong `<switch>`, bỏ phần ẩn). 27 ảnh còn lại là PNG gốc hoặc SVG đã chuyển chữ thành nét vẽ, nên được chép tay bằng cách nhìn ảnh. Đáp án có nhiễu nhỏ: ảnh 02 có lớp chữ ẩn, ảnh 31 chỉ có đáp án một phần.
- **Bộ 25 sơ đồ độ khó cao** (bổ sung từ `1.0.52`, nằm ở `no-upload-dev/images_translation_hard_25/`, không đưa lên repo): 25 ảnh PNG riêng biệt (CC BY / CC BY-SA / Public Domain từ Wikimedia Commons, chủ yếu rộng 1920 px, không trùng bộ 100 ảnh trên), chia đều 5 nhóm thử thách (5 ảnh/nhóm): (1) chữ xoay xiên/dọc/cong, (2) nền tối vũ trụ & chuyển sắc hành tinh, (3) chữ đè dày lên lưới & đường cong màu, (4) chữ có bóng đổ/viền sáng đè lên ảnh chụp và tranh minh họa đa sắc, (5) mật độ nhãn rất dày (>35–50 nhãn) & thẻ nền bán trong suốt. Bộ này dùng để thử tải thực chiến bước dịch ảnh (`ocr` + `apply` bằng Gemini Helium) nhằm tìm các điểm nghẽn tổng quát mà bộ 100 sơ đồ tiêu chuẩn ít gặp.

## Môi trường đo

Số liệu chỉ so sánh được khi đo trong môi trường giống Gemini Task: Debian 12 (bookworm), Tesseract 5.3.0 với `eng.traineddata` bản tessdata_fast, Python 3.11.2, OpenCV 4.11.0, numpy 2.1.3, Pillow 11.1.0, font Inter (gói `fonts-inter`), Noto và DejaVu. Phiên bản Tesseract hoặc font khác cho kết quả khác.

Trên Windows, dựng một bản WSL như vậy:

```powershell
# rootfs Debian 12 chính thức: github.com/debuerreotype/docker-debian-artifacts, nhánh dist-amd64, bookworm/oci/blobs (đối chiếu sha256 với manifest)
wsl --import debian12-ocr C:\Users\<user>\wsl\debian12-ocr rootfs.tar.gz
```

```bash
# trong WSL (root)
apt-get update && apt-get install -y tesseract-ocr tesseract-ocr-eng fonts-dejavu-core fonts-dejavu fonts-noto-core fonts-inter fontconfig python3 python3-venv poppler-utils
python3 -m venv /opt/ocr
/opt/ocr/bin/pip install opencv-python-headless==4.11.0.86 numpy==2.1.3 pillow==11.1.0 pytesseract -r scripts/requirements.txt
```

Gỡ bản WSL này bằng `wsl --unregister debian12-ocr`.

CI trên GitHub cài font Inter (giống Gemini Task) trên nhánh Python 3.11.2, 3.13 và workflow phát hành, còn nhánh Python 3.12 giữ nguyên chỉ có DejaVu để kiểm tra nhánh dự phòng. Một thay đổi qua được với Inter trong `debian12-ocr` vẫn có thể hỏng trên nhánh DejaVu của CI: chạy lại `tests.test_figure_translator` sau khi tạm ẩn `/usr/share/fonts/opentype/inter` và `/usr/share/fonts/truetype/noto` (rồi `fc-cache -f`) để thử trường hợp đó. Nhớ trả font về chỗ cũ sau khi thử.

## Cách đo

```bash
# chạy từ gốc repo, bằng Python của môi trường trên (ví dụ /opt/ocr/bin/python trong debian12-ocr)
python dev/figure_ocr_bench.py gt                  # dựng _gt/ từ _svg/ và manual_gt.json (chạy được cả trên Windows)
python dev/figure_ocr_bench.py run _ocr10          # chạy ocr trên mọi ảnh bằng mã hiện tại, 6 tiến trình song song
python dev/figure_ocr_bench.py score _ocr10 -v     # chấm; -v in từng ảnh, --ids 16 052 chỉ chấm vài ảnh
python dev/figure_ocr_bench.py score _ocr10 --save 1.0.24   # ghi tóm tắt vào dev/results/figure-ocr/1.0.24.json
python dev/figure_ocr_bench.py overlay _ocr10 16 052        # vẽ khung lên ảnh: _ocr10/overlay/<id>.png
```

Gọi WSL từ Git Bash trên Windows bằng `MSYS_NO_PATHCONV=1 wsl.exe -d debian12-ocr -- bash -c "cd /mnt/c/.../skill-luka-loop-main && /opt/ocr/bin/python -B dev/figure_ocr_bench.py run _ocr10"`. Nên viết lệnh phức tạp vào một tệp `.sh` rồi chạy tệp đó, vì dấu `$` truyền qua `wsl.exe` dễ bị hiểu sai.

Lệnh `run` tự đặt `OMP_THREAD_LIMIT=1`. Nếu chạy nhiều Tesseract song song mà mỗi tiến trình mở nhiều luồng OpenMP, CPU bị quá tải và mỗi ảnh chậm khoảng 20 lần (khoảng 115 s thay vì 5 s). Mã sản phẩm cũng tự đặt biến này.

**Chỉ số:**
- *Nhãn tìm được*: dòng nhãn trong đáp án có ít nhất 60% từ xuất hiện trong kết quả OCR.
- *Từ tìm được*: số từ khác nhau trong đáp án được OCR tìm thấy.
- *Dòng rác*: dòng OCR không chứa từ nào của đáp án, ví dụ hình vẽ bị đọc thành chữ hoặc nhãn bị đọc sai lệch. Mỗi dòng rác là một chỗ `apply` có thể xóa nhầm vào hình.
- *Từ mẫu*: các từ trong cột `sample_ocr_words` của `manifest.csv`.

"Từ" ở đây là chuỗi dài ít nhất 2 ký tự có chữ cái. Số không được tính, vì số không cần dịch nên không bắt buộc phải đọc được và cũng không bị coi là rác. Từ dài từ 5 ký tự trở lên được tính là khớp nếu chỉ sai 1 ký tự.

Số liệu không đo được chất lượng khung chữ: khung lấn sang mũi tên, vạch chia hay nét hình. Sau mỗi thay đổi, mở vài ảnh khung (overlay) bằng lệnh `overlay` để xem tận mắt; khung hồng là dòng đọc lại, khung xanh là dòng từ lần quét cả ảnh.

## Kết quả

| Phiên bản | Nhãn tìm được | Từ tìm được | Dòng rác | Từ mẫu | Giây/ảnh (6 song song) |
|---|---|---|---|---|---|
| [1.0.22](results/figure-ocr/1.0.22.json): psm 3, 11, 12, 6 × (ảnh thường, ảnh đảo màu) | 87,1% (1722/1977) | 85,1% | 37,4% (1079/2882) | 96,7% | 15,0 |
| [1.0.23](results/figure-ocr/1.0.23.json): hai giai đoạn (dưới đây) | 88,6% (1751/1977) | 87,9% | 11,6% (246/2129) | 97,3% | **11,1** |
| [1.0.51](results/figure-ocr/1.0.51.json): chỉ chặn cụm nét bằng kết quả Giai đoạn 1 đạt `_keep_reading`, chống phình khung dòng | **89,3%** (1765/1977) | **88,7%** | **11,5%** (251/2179) | **97,5%** | 14,3* |
| [1.0.52](results/figure-ocr/1.0.52.json): tách gói `figure_translator/` 6 module; nâng cấp `apply` (dải xóa nghiêng theo `angle`, lọc rìa AA trục dọc, `auto` cho nền chuyển sắc mượt & chữ bóng đổ/hai cực) | **89,3%** (1765/1977) | **88,7%** | **11,5%** (251/2179) | **97,5%** | 12,2 |

Chạy đơn lẻ, bản 1.0.23 mất 4–13 giây mỗi ảnh. Ở lượt đo `1.0.51`, thời gian `14,3 s/ảnh` (`*`) bị nhỉnh nhẹ do chạy đồng thời với lượt đối chiếu `apply` 80 ảnh trên cùng máy WSL; tăng **+14 nhãn ròng** (+15 nhãn trên 10 ảnh, chỉ 1 ảnh giảm 1 nhãn) và **+17 từ** mà tỷ lệ dòng rác không tăng (`11,5%`). Bản `1.0.52` giữ nguyên toàn bộ chỉ số OCR (`89,3%` nhãn, `88,7%` từ, `11,5%` dòng rác, `97,5%` từ mẫu, `12,2 s/ảnh`).

Kiểm chứng đầu–cuối (end-to-end) bằng **Gemini Helium (Medium)** trong môi trường `debian12-ocr` (font Inter) đã phủ tròn **100/100 sơ đồ chuẩn** (đến `1.0.51`, riêng 20 ảnh cuối đợt 7 đạt `20/20` không cảnh báo, 19/20 Xuất sắc) và mở rộng thêm **25 sơ đồ độ khó cao** ở `1.0.52`:
- Đối chiếu `apply` trên toàn bộ 100 sơ đồ chuẩn so với `1.0.51`: **92/100** trùng tuyệt đối từng điểm ảnh, 8 ảnh có thay đổi đã kiểm tra cận cảnh xác nhận 0 suy thoái.
- Dịch thực chiến trên **bản gộp 6 tệp (`_luka.py`)**: `40/40` ảnh ngẫu nhiên sau tái cấu trúc (444 nhãn, `0 WARN`), `25/25` ảnh độ khó cao (22/25 đạt tốt–xuất sắc, giúp phát hiện 3 cải tiến `apply`), và đợt xác nhận cuối `40/40` ảnh ngẫu nhiên (**30 ảnh chuẩn + 10 ảnh khó**, 523 nhãn, **`0 WARN`**, `96,0%` nhãn dùng thuần `erase_mode="auto"`, 0 nhãn phải chuyển tay sang `inpaint_both`; 30/30 ảnh chuẩn và 8/10 ảnh khó đạt rất tốt–xuất sắc, 1 ảnh khó đạt khá, 1 ca cực hạn chữ nghiêng đè 4 lớp lưới cong màu giữ đúng khuyến nghị fallback `<span class="fig-labels">`).

## Thiết kế OCR (bản 1.0.23)

1. **Quét cả ảnh:**
   - Tesseract chế độ phân đoạn (psm) 3 và 11 trên ảnh xám và ảnh đảo màu.
   - psm 11 trên ảnh nhị phân hóa cục bộ (adaptive Gaussian, khối 31, C 12), cho cả chữ tối và chữ sáng.
   - Mọi khung từ được gom thành ứng viên dòng: hai khung nối với nhau khi chồng dọc ≥ 0,5, chênh chiều cao ≤ 1,6 lần và khe ≤ 0,9 lần chiều cao chữ. Chuỗi khung nối xéo qua hình vẽ, cao hơn 1,8 lần trung vị, được tách lại.
   - Chỗ không có từ nào thì dò cụm nét có dáng chữ: cao từ 6 px đến max(32 px, 8% chiều cao ảnh), ít nhất 3 ký tự, rộng ≥ 1,5 lần cao.
2. **Đọc lại từng dòng:**
   - Cắt dòng kèm lề 0,35 lần chiều cao chữ, phóng để chữ cao khoảng 36 px, nhị phân hóa Otsu ngay trong vùng cắt (đảo màu nếu viền tối).
   - Ghép các vùng cắt thành tấm lớn để Tesseract psm 6 chạy ít lần.
   - Giữ các từ nằm trong ứng viên, cắt bỏ token rời ở hai đầu, và tách nhãn ở khoảng trống lớn hơn 1,5 lần chiều cao chữ (token yếu không được nối hai nhãn).
3. **Chọn kết quả:**
   - Giữ một dòng khi có ≥ 2 chữ hoặc số, và độ tin cậy ≥ 85 (hoặc ≥ 70 nếu có từ 4 ký tự trở lên).
   - Dòng ngắn ≤ 3 ký tự phải được ít nhất 2 lần đọc xác nhận. Bỏ chuỗi một ký tự lặp lại ("444444") và dòng ngắn cao bất thường.
   - Các lần đọc cùng chỗ thì giữ lần có điểm cao nhất (độ tin cậy × số ký tự).

Test hồi quy bằng ảnh tự vẽ nằm trong `tests/test_figure_translator.py`: nhãn trên dải màu giữa hình vẽ, hình vẽ không chữ thì không ra nhãn, cùng các test luật (`_keep_reading`, `_split_at_gaps`, `_strip_line_glyphs`, `_group_into_lines`, `_same_place`).

## Thử nghiệm đã bỏ

- **Bỏ khung hẹp mà cao** (rộng < 0,2 × số ký tự × chiều cao): mất chữ dọc thật ("GAUGE BOSONS", "LEPTONS").
- **Tách nhãn ở khe 0,8 lần chiều cao chữ** thay vì 1,5: tách được nhãn dính ("Combustion Low-pressure Nozzle") nhưng cắt đôi câu thật ("Titration of a Weak Acid with a", "Learning rate 19%").
- **Quét psm 6 trên cả ảnh**: gộp nhiều hàng chữ thành một dòng.
- **Cắt mọi token dưới 2 ký tự ở đầu và cuối nhãn**: mất "W" trong "W boson". Nay chỉ cắt token đơn có độ tin cậy dưới 80.

## Điểm yếu còn lại

- Chữ xoay hoặc nghiêng ("Water: 9.1 ton", nhãn trục dọc): cần `--rotate`, hoặc Agent tự bổ sung khi lập `spec.json`.
- Chữ rất nhạt trên nền nhạt.
- Nhãn đứng sát nhau trên cùng một hàng vẫn bị đọc dính: Agent tách lại khi lập `spec.json`.
- Số, đơn vị và công thức ngắn đôi khi bị bỏ sót. Chấp nhận được, vì `SKILL.md` dặn không dịch những thứ này.
- Lỗi của `apply` (đã sửa bằng `_structural_edge_mask` và các cải tiến ở `1.0.50`–`1.0.52`): trước đây `_erase_rect_region` bỏ qua toàn bộ mảng liên thông chạm mép khung để giữ viền ô màu/nền trang quanh hộp pill, khiến chữ dính liền đường viền hộp hoặc trục đồ thị bị xóa sót; sau đó phép mở hình thái vẫn có thể bảo vệ nhầm nét chữ đè lên lưới logarit/viền màu nhạt, nét chữ đậm sát mép khi `pad=0` (do `BORDER_REPLICATE` phóng đại biên hoặc nhánh `k_vline`), hoặc chữ tối nằm đè lên mảng hình tô màu khác. Nay `_structural_edge_mask` dùng vòng kiểm tra tiếp nối 2 pixel ngoài khung (`ext_mask`), yêu cầu mảng nền đặc có hạt giống bên trong ảnh (`BORDER_CONSTANT=0`), lọc màu theo `fg_bgr` cho cả đường kẻ lẫn mảng tô `keep_blob`, tự chuyển sang `TELEA inpaint` khi khung vắt qua 2 bề mặt màu khác nhau, thu gọn nhân giãn `dilate` xuống `3×3` cho dải hẹp `<= 18 px`, bổ sung Nhánh 3 (bản `1.0.50`–`1.0.51`) bảo toàn các đường cong/chéo/mũi tên màu mảnh (kể cả khi bị chữ đen cắt thành nhiều đoạn rời) nhờ bảng màu ngoại biên `ext_palette`, và từ `1.0.52` bổ sung: (a) lọc hàng/cột rìa chống răng cưa trên đoạn `[bg, fg]` ở Nhánh 2 khi không tiếp diễn ra ngoài ảnh thực (`real_edges`) để xóa sạch trục dọc sát mép ảnh, (b) dải xóa xoay nghiêng `_oriented_band_mask` theo góc `angle` để không cắt vào mũi tên và số vạch chia ở góc thừa, (c) phát hiện nền chuyển sắc mượt (`p90 - p10`, độ lệch hai nửa hộp) và chữ có bóng đổ/hai cực (`dual_polarity`) ngay trong `erase_mode="auto"`. Các ca cực hạn như chữ uốn cong phối cảnh 3D trên tranh vẽ tay hoặc chữ nghiêng gần 45° cắt ngang 4 lớp lưới cong đa màu vẫn thuộc diện nên giữ ảnh gốc kèm `<span class="fig-labels">`.
