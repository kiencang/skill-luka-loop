# skill-luka-loop

Skill cho **Gemini Task**: dịch tài liệu PDF tiếng Anh sang trang HTML tiếng Việt, giữ nguyên bố cục, hình ảnh và công thức toán học. Lưu ý: sử dụng skill không phải là điều bắt buộc khi làm việc với Gemini Task, nhưng có nó thường cho chất lượng cao & ổn định hơn.

<p align="center">
  <img src="demo/demo-2.png" alt="Bản gốc tiếng Anh (trái) và bản dịch tiếng Việt giữ bố cục (phải)">
   <br><em>Bản gốc tiếng Anh (trái) và bản dịch tiếng Việt giữ nguyên bố cục do skill-luka-loop tạo ra (phải).</em>
</p>

> [!TIP]
> ### ⬇️ Tải Skill Luka Loop: [skill-luka-loop.zip](https://github.com/kiencang/skill-luka-loop/releases/latest/download/skill-luka-loop.zip)
> ![Tổng lượt tải](https://img.shields.io/github/downloads/kiencang/skill-luka-loop/total?label=L%C6%B0%E1%BB%A3t%20t%E1%BA%A3i&color=brightgreen)<br>
> Luôn là bản mới nhất. Tải tệp này về máy, **không cần giải nén**, rồi tải lên Gemini Task theo [hướng dẫn cài đặt](#cài-đặt-skill) bên dưới.

> [!IMPORTANT]
> Người dùng không nên tải lên nội dung vi phạm bản quyền hoặc các chính sách khác của Google. Xem thêm chính sách của Google tại đây: [https://policies.google.com/terms/generative-ai/use-policy](https://policies.google.com/terms/generative-ai/use-policy)

## Ưu điểm chính
- Giúp **cải thiện chất lượng**, bao gồm cả bản dịch & cách trình bày;
- Rất **nhỏ gọn**, chỉ khoảng 300 KB, dễ dùng với cả người không rành về công nghệ;
- Tận dụng được **ngưỡng miễn phí cao** của Gemini, tài khoản trả phí hay miễn phí đều dùng được;
- Bảo toàn **định dạng tốt**, bao gồm bố cục, hình ảnh & công thức toán học phức tạp;
- Có thể **dịch liền mạch** nguyên một cuốn lên đến 500 trang(*), giữ thuật ngữ ngầm xuyên suốt trong quá trình dịch;
- Có khả năng **dịch được chữ nằm trong ảnh** khi được yêu cầu (xem thêm [Câu lệnh cần biết](#câu-lệnh-cần-biết) bên dưới);
- Có thể **chia cuốn sách lớn thành các chương** nhỏ hơn khi được yêu cầu (xem thêm [Câu lệnh cần biết](#câu-lệnh-cần-biết) bên dưới);
- **Xuất file PDF** giữ nguyên cấu trúc như file HTML (nên xuất bằng trình duyệt Chrome để cho chất lượng tốt nhất).

> [!NOTE]
> (*) Việc dịch dài trong một lượt cả 500 trang không được khuyến nghị trên tài khoản miễn phí do giới hạn về tài nguyên. Với kiểu tài khoản này bạn chỉ nên dịch dài liên tục trong một lượt tối đa **100 trang** & tổng số trang dịch trong một ngày cũng không nên quá **300 trang**. Ngoài ra nếu muốn sớm có tài liệu để đọc, bạn nên chia cuốn sách thành các chương để dịch dần.

## Thông tin thêm
- Tốc độ dịch dao động trong khoảng 20 - 40s / trang, con số thực tế còn tùy thuộc mức độ phức tạp của nội dung, có dịch cả hình hay không;
- Với cuốn sách dài, người dùng có thể giao nhiệm vụ cho Gemini Task sau đó tắt máy làm việc khác, vài tiếng sau vào lại nhận kết quả;
- Ở thời điểm hiện tại, dịch 100 trang hết khoảng 5% ngưỡng tuần trên tài khoản miễn phí. Con số có thể thay đổi tùy theo chính sách của Gemini;
- Khi dịch các file ngắn, bản dịch thường xuất hiện ngay trong luồng làm việc để bạn đọc được ngay. Đối với các file dài, ví dụ trên 40 trang, Gemini có thể trả về luôn file tải về, khi click vào sẽ thấy mã HTML, mọi người cần tải file về ở góc bên phải & mở bằng bất kỳ trình duyệt nào (Chrome, FireFox, v.v..) đều được để đọc nó;
- Ảnh hưởng của model có tác động đáng kể đến chất lượng đầu ra của bản dịch, đặc biệt là trên các tài liệu khó, nhiều hình & hình phức tạp. Hãy sử dụng model tốt nhất trong khả năng của bạn.

## Câu lệnh cần biết
Bấm nút sao chép ở góc mỗi khung rồi dán vào ô nhập của Gemini Task (hoặc bạn tự gõ vào khung làm việc theo nội dung bên dưới).

### Dịch giữ nguyên định dạng
```text
Dịch sang tiếng Việt.
```
Mặc định công cụ sẽ dịch giữ định dạng như bản gốc cho bạn, ví dụ hình đại diện ở trên là sử dụng câu lệnh này.

### Chia sách thành các chương
```text
Chia cuốn sách này thành các chương.
```
Để chia tài liệu lớn thành các phần nhỏ hơn, và dịch dần thay vì dịch luôn cả cuốn (xem thêm [Cách chia một cuốn sách lớn thành các chương](#cách-chia-một-cuốn-sách-lớn-thành-các-chương)).

### Dịch cả chữ trong hình
```text
Dịch sang tiếng Việt, dịch cả hình.
```
Một số tài liệu có nhiều nhãn (label) trên hình ảnh, nếu bạn muốn vừa giữ định dạng gốc vừa _dịch cả chữ nằm bên trong hình_ thì sử dụng câu lệnh này. Một lưu ý nhỏ là dịch cả hình sẽ tốn thời gian hơn (tùy thuộc vào mức độ phức tạp của hình & số lượng hình), ngoài ra nếu AI thấy hình đã dịch chưa được tốt thì nó sẽ quay về dùng hình gốc để đảm bảo chất lượng.

<p align="center">
  <img src="images/09.png" alt="Ví dụ về một hình được dịch">
   <br><em>Ví dụ về việc một hình được dịch.</em>
</p>

## Task là cái gì vậy?
Ngày 04/12/2026, Gemini Task mở rộng quy mô cho tất cả các kiểu tài khoản (bao gồm cả miễn phí), mà trước đây chỉ gói từ Gemini Pro (20$/tháng) trở lên mới có.

Và một việc mà bạn có thể làm với Task (Nhiệm vụ) đó là dịch.

Task cung cấp một máy tính ảo để người dùng có thể thực thi các công việc phức tạp gần tương tự trên chính máy cá nhân, do vậy chúng ta được cung cấp **sức mạnh lớn hơn** & **an toàn hơn**.

Một khác biệt đáng kể nữa giữa Gemini Task và khung chat thông thường đó là khả năng hoàn thành nhiệm vụ ngay cả khi bạn tắt máy, vì nhiệm vụ được thực hiện riêng trên máy ảo của Gemini cho đến khi hoàn thành, không phụ thuộc vào việc chờ đợi câu trả lời như khung chat thông thường.

Tiếp theo là các bước cần thao tác để nhập Skill cho Gemini, giúp bạn dịch các tài liệu khoa học từ Anh sang Việt dễ dàng hơn.

## Cài đặt Skill

### Video hướng dẫn
Bạn có thể xem video ngắn dưới đây, hoặc đọc hướng dẫn từng bước bên dưới.

<p align="center">
  <a href="https://www.youtube.com/watch?v=Wzdwne1zf5I">
    <img src="https://img.youtube.com/vi/Wzdwne1zf5I/maxresdefault.jpg" alt="Video hướng dẫn cài và dùng skill-luka-loop" width="640">
  </a>
   <br><em>Bấm vào ảnh để xem video hướng dẫn trên YouTube.</em>
</p>

### Bước 1: Truy cập trang chính thức
Địa chỉ: [https://gemini.google.com/](https://gemini.google.com/)

Bấm chọn **Tùy chỉnh** > **Kỹ năng** > **Tạo**.

<p align="center">
  <img src="images/01.png" alt="Bước 1: Tùy chỉnh > Kỹ năng > Tạo">
</p>

### Bước 2: Bấm Tải lên > Chọn tệp
Ở bước này bạn chọn tệp `skill-luka-loop.zip` vừa tải xuống khi nãy.

<p align="center">
  <img src="images/02.png" alt="Bước 2: Tải lên > Chọn tệp">
</p>

### Bước 3: Cuối cùng bấm `Tạo` để nhập Skill vào Gemini

<p align="center">
  <img src="images/03-01.png" alt="Bước 3: bấm Tạo">
</p>

Bạn thấy thông báo: `Đã tạo kỹ năng` là OK. F5 lại trang bạn sẽ thấy Skill đã được cài đặt.

## Dịch tài liệu

<p align="center">
  <img src="images/04.png" alt="Dịch với Skill đã nạp">
</p>

Bây giờ bạn vào mục `Nhiệm vụ` (Task) trên Gemini tải lên một file PDF và gõ: `Dịch sang tiếng Việt.` là nó sẽ tạo trang HTML bản dịch cho bạn. HTML là định dạng web, mở được bằng bất kỳ trình duyệt nào (Chrome, Safari, Cốc Cốc, Firefox, v.v..).

Khi xong, bạn có thể đọc bản dịch ngay trong luồng làm việc của Gemini Task, hoặc tải file `.html` về và mở bằng trình duyệt. Nếu cần bản PDF, mở file bằng Chrome hoặc Edge, nhấn Ctrl+P rồi chọn **Lưu dưới dạng PDF**: mỗi trang của bản dịch thành đúng một trang PDF, cùng kích thước như trên màn hình.

> [!TIP]
> Để Skill nạp nhanh hơn bạn có thể chỉ đích danh Skill cần dùng (vì một tài khoản có thể có nhiều Skill) bằng cách gõ `@` rồi chọn `skill-luka-loop`.

<details>
<summary><b>Dùng tài khoản Gemini trả phí?</b></summary>
<br>
  
- Đối với tài khoản Gemini trả phí, ở **giao diện mới nhất**, Google gộp chung cả tính năng Chat và Task nên bạn không cần thực hiện việc chuyển, cứ thế dùng luôn. Chỉ việc tải file lên, gõ `@` để gọi Skill, và nhập câu lệnh.
- Ở một số tài khoản trả phí vẫn còn giao diện cũ, cách gọi Skill lại hơi khác, bạn có khu vực Task (hoặc tên cũ là Spark) riêng, phải bấm vào đó mới vào được (tài khoản miễn phí thì nút Chat (Trò chuyện) và Task (Nhiệm vụ) nằm ngay giao diện chính). Sau khi vào Task, Skill được gọi bằng dấu `/` chứ không phải `@`.

<p align="center">
  <img src="images/08.png" alt="Cách vào Task ở Gemini trả phí">
   <br><em>Cách vào Task ở Gemini trả phí.</em>
</p>

</details>

## Cách chia một cuốn sách lớn thành các chương
Nếu muốn chia một cuốn sách lớn thành các phần nhỏ hơn, bạn hãy gửi yêu cầu: `Chia cuốn sách này thành các chương.`

<p align="center">
  <img src="images/05.png" alt="Cuốn Algorithms của Giáo sư Jeff Erickson">
   <br><em>Ví dụ chia cuốn Algorithms của Giáo sư Jeff Erickson thành các chương.</em>
</p>

Tính năng này đặc biệt hữu ích nếu bạn chỉ muốn dịch một hoặc vài chương cụ thể trong cuốn sách.

Giới hạn dung lượng file PDF tải lên qua giao diện của Gemini Task ở thời điểm hiện tại là **45MB** (đây là giới hạn của bản thân Gemini Task không phải giới hạn của `skill-luka-loop`). Nếu sách của mọi người lớn hơn dung lượng này, cách tốt nhất là chia nó ra, cách chia đơn giản nhất là bật file PDF bằng trình duyệt, nhấn Ctrl + P, rồi chọn khoảng trang muốn lấy.

> [!NOTE]
> Lượt đầu tiên xử lý, máy ảo của Gemini sẽ phải tải file Skill về nên sẽ hơi chậm, các lượt sau cùng phiên đó sẽ nhanh hơn.

## Ngưỡng hay hạn mức sử dụng là gì?
Mỗi tài khoản Gemini đều có ngưỡng sử dụng nhất định, bất kể là miễn phí hay trả phí. Mọi người có thể vào mục này để biết mình đã sử dụng bao nhiêu, và còn lại bao nhiêu:

<p align="center">
  <img src="images/07.png" alt="Ngưỡng hay hạn mức sử dụng là gì?">
   <br><em>Xem hạn mức sử dụng của bạn.</em>
</p>

Có 2 thông tin:
- **Hạn mức sử dụng hiện tại**: mỗi 5h nó lại làm mới, con số % cho biết bạn đang dùng bao nhiêu, và thời điểm nào thì được cấp lại;
- **Hạn mức hàng tuần**: cái này thì phải một tuần Gemini mới reset lại, con số cho biết bạn đã dùng bao nhiêu so với hạn mức tuần của bạn & có cả thông tin ngày cấp mới;

Để dễ hiểu thì hạn mức sử dụng giống như kiểu hồi sinh viên mọi người được bố mẹ cho bao nhiêu tiền để dùng vậy, và trong khoảng thời gian nhất định chỉ được phép dùng ngần ấy thôi.

## Quản lý Skill

### Xóa Skill
Nếu muốn xóa Skill, bạn vào mục `Tùy chỉnh` > `Kỹ năng` và xóa nó đi. Khi xóa Skill các tính năng của skill-luka-loop sẽ không áp dụng cho tài khoản của bạn nữa. Nôm na thì nó giống như mình gỡ một phần mềm khỏi máy tính vậy.

<p align="center">
  <img src="images/06.png" alt="Xóa Skill">
   <br><em>Xóa Skill.</em>
</p>

### Cập nhật Skill
> [!TIP]
> Skill không tự động cập nhật, nếu bạn muốn cập nhật lên phiên bản mới nhất của `skill-luka-loop`, đầu tiên bạn hãy xóa phiên bản cũ trước, rồi [tải](https://github.com/kiencang/skill-luka-loop/releases/latest/download/skill-luka-loop.zip) và tải lên phiên bản mới là được.

### Phiên bản
Phiên bản của Skill ghi trong tệp `version.txt` nằm ngay trong gói tải về; các thay đổi của từng phiên bản xem ở [CHANGELOG.md trên GitHub](https://github.com/kiencang/skill-luka-loop/blob/main/CHANGELOG.md).

## Một số lỗi, câu hỏi thường gặp
<details>
<summary><b>Dưới đây là các thắc mắc mà tôi rất hay nhận được, có thể bạn cũng có câu hỏi tương tự</b></summary>
<br>

a. `Xuất bản dịch ra file PDF thế nào?`. 

Trả lời: Từ bản dịch HTML, trên trình duyệt Chrome, nhấn Ctrl + P là bạn xuất được.

b. `HTML là định dạng gì vậy? Nghe lạ tai quá.` 

Trả lời: HTML là định dạng mà hầu hết các trang web mà bạn truy cập hàng ngày đang sử dụng, nó mở được trên bất kỳ trình duyệt nào.

c. `Gemini Task từ chối dịch vì vấn đề bản quyền thì làm thế nào?`.

Trả lời: Gemini tương đối chặt chẽ về vấn đề này. Cách tốt nhất là bạn dịch cuốn khác.

d. `Tôi thấy thông báo là chạy script gì đó và không dịch được`. 

Trả lời: Ở tài khoản Gemini miễn phí, Gemini phân biệt giữa Chat (Trò chuyện) và Task (Nhiệm vụ). Công cụ chỉ chạy được ở phần Task, nếu bạn chạy nó ở phần Chat sẽ không dịch được, hoặc chỉ dịch chữ, không có hình.

Với Gemini trả phí, Chat & Task hiện gộp làm một.

e. `Tôi thấy không dùng skill vẫn cứ dịch ngon.`

Trả lời: Trên các tài liệu ngắn hoặc/và không quá phức tạp, việc dùng hay không dùng skill không tạo ra khác biệt đáng kể. Skill chỉ bắt đầu phát huy tác dụng trên các tài liệu dài và khó.

Ngoài ra nếu cách làm không skill bạn thấy chất lượng vẫn ổn thì cứ áp dụng cách làm ấy cũng không sao cả.

f. `Dùng skill có tốn token hơn không?`

Trả lời: Ở chất lượng đầu ra gần tương đương nhau, việc dùng skill có thể giúp tiết kiệm từ 1,5 đến 2 lần lượng token tiêu thụ và cũng tương tự con số ấy về mặt thời gian.

g. `Tôi thấy bạn có 2 phiên bản, bản "Luka-Loop" cho máy bàn & bản "skill-luka-loop" cho Gemini Task, vậy chúng khác gì nhau?`

Trả lời: Bản cho máy bàn bạn dùng được với nhiều AI hơn, ngoài Gemini còn có Claude & OpenCode. Tuy nhiên bản cho Gemini Task lại có lợi thế về ngưỡng miễn phí cao hơn đáng kể.

Tôi chưa đo chính xác, nhưng ước chừng khoảng cách phải 4 - 5 lần hoặc hơn. Do vậy dịch nhiều thì dịch trên Gemini Task lợi hơn, bất kể là bạn dùng tài khoản trả phí hay miễn phí.

h. `Tại sao lại có giới hạn 45 MB file PDF tải lên?`

Trả lời: Đây là giới hạn của Gemini Task, công cụ không đặt giới hạn này.

Nếu file PDF của bạn lớn quá, nên tách ra trước khi up lên. Có rất nhiều cách tách, đơn giản nhất là mở file PDF bằng trình duyệt, nhấn tổ hợp phím Ctrl + P rồi chọn khoảng trang muốn lấy.

i. `Giới hạn dịch liền mạch 500 trang và 1000 hình là thế nào?`

Trả lời: Đây là giới hạn do công cụ đặt ra, mục đích là để tránh mọi người dịch quá nhiệt tình, vì trên tài khoản miễn phí có vẻ Gemini có dấu hiệu quá tải nếu người dùng dịch quá 400 - 500 trang một ngày.

Đây chỉ là giới hạn dịch liền mạch, không phải giới hạn dịch cứng. Sách 1000 trang vẫn dịch hết được nếu mọi người chia ra dịch dần trong 2, 3 ngày.

j. `Tại sao nên gọi (chỉ định) skill cụ thể bằng @ khi dịch`

Trả lời: Một tài khoản có thể có nhiều skill, khi bạn chỉ định cụ thể skill bằng cách gọi nó bằng @ sẽ giúp AI biết chính xác skill cần áp dụng, đỡ phải lần mò tìm kiếm mất thời gian hoặc bị nhầm lẫn.

k. `Bạn có định thương mại hóa công cụ này không? (tức là bán nó).`

Trả lời: Không. Công cụ này sử dụng một số thư viện khiến nó rất khó để thương mại hóa. Ngoài ra bất kỳ lập trình viên tầm trung nào chỉ cần độ tập trung trong khoảng 2-3 tuần cũng tạo ra được công cụ tương tự, kể cả khi họ bắt đầu từ con số 0 (tự xây dựng từ đầu).

l. `Công cụ có tạo bảng thuật ngữ trong khi dịch không?`

Trả lời: Có. Trong một phiên dịch liền (bất cứ lượt dịch nào dưới 500 trang), công cụ đều tạo bảng thuật ngữ ngầm.

Tuy nhiên nếu bạn chia thành các chương để dịch thì bảng thuật ngữ ngầm này sẽ chỉ có ở từng chương, giữa các chương chưa liên kết.

Nếu vấn đề thuật ngữ rất quan trọng, bạn hãy dịch liền một mạch tài liệu đó.

m. `Tôi có thể chỉnh lại skill theo ý mình không, chẳng hạn tôi có kiểu tài liệu khác, hoặc ngôn ngữ khác.`

Trả lời: Hoàn toàn được, miễn là bạn test kỹ để xác nhận các chỉnh sửa đó là phù hợp. Nếu không tự tin, hãy cứ giữ nguyên nó.

n. `Tôi dịch cuốn hơn 300 trang, đợi lâu quá!`

Trả lời: Gemini Task là môi trường làm việc độc lập với máy tính của bạn. Bạn cứ giao nhiệm vụ cho nó, tắt máy đi làm việc khác, vài tiếng sau quay lại là có kết quả.

o. `Công thức toán không hiển thị, nó bị làm sao vậy?`
  
Trả lời: Công thức toán được Gemini xử lý rất tốt, rất hiếm trường hợp bị lỗi. Nếu lỗi hiển thị xảy ra khả năng cao là môi trường thiếu kết nối mạng, ví dụ khi bạn bật file bản dịch HTML ở nơi không có mạng internet... Nếu bạn muốn đọc trong môi trường offline thì nên chuyển bản dịch HTML sang PDF trước (khi đang ở môi trường online), file PDF đó sẽ hiển thị công thức toán bình thường kể cả khi không có mạng.

</details>

## Nguồn gốc
`skill-luka-loop` là bản chuyển sang Gemini Task của [Luka-Loop](https://github.com/kiencang/Luka-Loop), ứng dụng dịch PDF giữ bố cục chạy trên Windows cùng Antigravity; hai dự án dùng chung bộ tách hình và quy trình dịch.

## Tuyên bố từ chối trách nhiệm
Công cụ này có thể được sử dụng cho mục đích nghiên cứu và học tập cá nhân.

> [!CAUTION]
> Bản dịch do AI tạo nên có thể có sai sót; với tài liệu y khoa, pháp lý hoặc có số liệu quan trọng, hãy đối chiếu với bản gốc trước khi sử dụng.

`skill-luka-loop` cũng như người phát triển nó không đưa ra bất kỳ bảo đảm rõ ràng hay ngụ ý nào, cũng như không tuyên bố rằng công cụ sẽ vận hành hoàn hảo, chính xác hoặc cập nhật. Người phát triển sẽ không chịu trách nhiệm cho bất kỳ tổn thất hay thiệt hại nào phát sinh trực tiếp hoặc gián tiếp liên quan đến hoặc phát sinh từ việc sử dụng công cụ này.

Nếu bản tiếng Anh của bạn đã có bản dịch tiếng Việt, hãy luôn ưu tiên tìm mua bản dịch do con người thực hiện thay vì sử dụng bản dịch của AI.

---

## Thông tin kỹ thuật & giấy phép

<details>
<summary><b>Về bộ tách hình</b></summary>
<br>

Công cụ dùng PyMuPDF trước, vì đó là thư viện gốc bên Luka-Loop và đã được tối ưu để tách hình chính xác. Nếu máy ảo không cài được PyMuPDF, công cụ tự chuyển sang **bộ dự phòng** (pypdf + pdfplumber + Pillow + pdftoppm) mà bạn không phải làm gì thêm.

Hai bộ dùng chung một mã tách hình. Đo trên 4.236 trang bài báo khoa học của bộ dữ liệu DocLayNet (1.702 hình có nhãn), bộ dự phòng **không kém** PyMuPDF, nhưng **chậm hơn khoảng 5 lần** (tuy nhiên việc chậm hơn này KHÔNG gây chờ đợi lâu thêm đáng kể về mặt giá trị tuyệt đối, với 30 hình trong tài liệu, bạn chỉ phải chờ thêm khoảng 15 giây):

| | PyMuPDF | Bộ dự phòng |
|---|---|---|
| Hình tách đúng | 89,1% | 91,0% |
| Trang có lỗi nặng | 3,5% | 3,4% |
| Thời gian trung vị mỗi trang | ~0,1 giây | ~0,6 giây |

*Trang có lỗi nặng*: trang có ít nhất một hình bị cắt mất nhiều, bị bỏ sót, dính chữ ngoài hình hoặc bị gộp sai với hình khác.

Bảng trên đo riêng bước tách hình tự động. Trong quá trình dịch, Agent còn mở xem từng hình đã tách và đối chiếu với trang gốc; nếu thấy hình bị sót hoặc cắt hỏng rõ ràng (thiếu một phần hình, mất nhãn trục, dính chữ ngoài hình), Agent tự cắt lại từ ảnh trang. Vì vậy lỗi trong bản dịch cuối thường ít hơn con số trong bảng.

Với những trang có biểu đồ cực dày nét vẽ, bộ dự phòng không tự tách mà để Agent chụp trang rồi tự cắt hình, nên không bị treo. Chi tiết theo từng tập dữ liệu xem ở [báo cáo chất lượng](https://github.com/kiencang/skill-luka-loop/blob/main/dev/quality.md).

</details>

<details>
<summary><b>Giấy phép & Thành phần bên thứ ba</b></summary>
<br>

Mã nguồn của `skill-luka-loop` phát hành theo [Giấy phép MIT](LICENSE). Kho này không chứa mã của thư viện bên thứ ba nào; các thư viện chỉ được cài hoặc gọi khi chạy và thuộc giấy phép riêng của chúng:

- **PyMuPDF** (bộ xử lý PDF chính): **GNU AGPL-3.0** hoặc giấy phép thương mại của Artifex. Khi chạy cùng PyMuPDF, việc sử dụng tuân theo điều khoản AGPL-3.0.
- Bộ dự phòng: pypdf (BSD-3-Clause), pdfplumber và pdfminer.six (MIT), Pillow (MIT-CMU), Poppler `pdftoppm` và `pdfimages` (GPL, gọi như chương trình độc lập).
- Dịch chữ trên ảnh (tùy chọn): Tesseract OCR và `pytesseract` (Apache-2.0), OpenCV (Apache-2.0), NumPy (BSD-3-Clause), Pillow (MIT-CMU), PyCairo (LGPL-2.1 / MPL-1.1, tùy chọn cho chữ uốn cong) cùng phông chữ cài sẵn trên máy chủ (Inter, Noto Sans, DejaVu Sans).
- Trang HTML bản dịch tải MathJax (Apache-2.0) từ jsDelivr và phông chữ từ Google Fonts.

Chi tiết xem tại [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

</details>
