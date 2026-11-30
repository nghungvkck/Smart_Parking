# Bài toán nhận diện thẻ không tiếp xúc trong hệ thống bãi đỗ xe

## 1. Mục tiêu của bài toán

Bài toán nhận diện thẻ trong bãi đỗ xe bắt đầu từ một hành động đơn giản: người dùng đưa thẻ đến đầu đọc. Tuy nhiên, kết quả cần đạt không chỉ là hiển thị được một dãy nhận dạng. Hệ thống phải biết sự kiện đó có hợp lệ hay không, thuộc thẻ nào, liên quan lượt gửi xe nào và có được phép chuyển sang bước tiếp theo hay không.

Một lần đọc không ổn định có thể làm người dùng phải quẹt nhiều lần. Ngược lại, một lần đưa thẻ bị hiểu thành nhiều lần quẹt có thể khiến xe vừa vào đã bị ghi ra ngay. Nếu nhiều yêu cầu được xử lý không nhất quán, lịch sử gửi xe và số chỗ trống còn có thể khác với tình trạng ngoài bãi.

Vì vậy, cần nhìn bài toán theo ba lớp: giao tiếp với thẻ, tạo sự kiện nhận thẻ đáng tin và áp dụng sự kiện đó vào nghiệp vụ bãi xe. Mỗi lớp có tiêu chí đúng và cách xử lý lỗi riêng.

## 2. Phân biệt RFID, NFC và RC522

RFID là tên gọi chung cho các hệ thống nhận dạng bằng sóng vô tuyến. Các hệ thống RFID có thể khác nhau về tần số, khoảng cách, loại thẻ và giao thức. Không thể chỉ dựa vào từ “RFID” để kết luận một thẻ sẽ dùng được với một đầu đọc cụ thể.

NFC là công nghệ giao tiếp không tiếp xúc ở khoảng cách gần, sử dụng tần số cơ sở 13,56 MHz và có nhiều chế độ, giao thức liên quan. Phạm vi NFC bao gồm nhiều tình huống ngoài việc đọc số nhận dạng của một thẻ. [Tổng quan kỹ thuật của NFC Forum](https://nfc-forum.org/learn/nfc-technology/).

Trong dự án này, thiết bị được dùng là đầu đọc dựa trên MFRC522, thường gọi là RC522. NXP mô tả MFRC522 là mạch giao tiếp không tiếp xúc 13,56 MHz, hỗ trợ ISO/IEC 14443 Type A, MIFARE và NTAG trong phạm vi được nhà sản xuất công bố. Đây không phải cơ sở để khẳng định nó hỗ trợ mọi loại thẻ hoặc mọi chức năng NFC trên điện thoại. [Tài liệu MFRC522 của NXP](https://www.nxp.com/docs/en/data-sheet/MFRC522.pdf).

Trong tài liệu của bãi xe có thể gọi tắt phần này là NFC. Khi đánh giá kỹ thuật, cần hiểu đúng phạm vi hiện tại: nhận diện thẻ tương thích qua UID bằng RC522, chưa phải một giải pháp đầy đủ cho thanh toán, vé điện tử hoặc xác thực bảo mật của mọi loại thẻ.

## 3. Giao tiếp không tiếp xúc diễn ra như thế nào

Đầu đọc tạo ra một trường điện từ ở vùng anten. Với loại thẻ thụ động phù hợp, cuộn anten của thẻ nhận năng lượng từ trường này để mạch trên thẻ hoạt động và tham gia trao đổi dữ liệu.

Để giao tiếp được, thẻ không chỉ cần ở gần. Anten phải ghép được đủ năng lượng, giao thức hai phía phải tương thích và dữ liệu trao đổi phải được nhận đúng. Kim loại, tư thế thẻ, nguồn cấp và môi trường xung quanh đều có thể ảnh hưởng đến chất lượng đọc.

Khoảng cách đọc thẻ không đồng nhất với khoảng cách phát hiện xe. Trong hệ thống bãi xe, cảm biến khoảng cách kiểm tra xe đã tới vị trí phù hợp, còn đầu đọc thẻ kiểm tra thẻ ở gần anten. Điều kiện xe ở dưới ngưỡng khoảng cách cho phép không có nghĩa thẻ có thể được đọc từ cùng khoảng cách đó.

Do khác nhau về anten và cách lắp đặt, khoảng đọc thực tế cần được đo trên bộ thiết bị sử dụng. Không nên coi một con số khoảng cách quảng cáo là điều kiện bảo đảm cho mọi thẻ và mọi vị trí lắp.

## 4. UID có ý nghĩa gì

UID là dãy nhận dạng được sử dụng trong quá trình nhận diện, lựa chọn thẻ. Nó khác với tên người dùng, biển số, số dư hay lịch sử gửi xe. Những thông tin nghiệp vụ đó có thể được hệ thống lưu riêng và liên kết với thẻ.

Tài liệu NXP mô tả các độ dài UID 4, 7 và 10 byte trong họ giao thức liên quan, đồng thời phân biệt những trường hợp nhận dạng ngẫu nhiên hoặc không duy nhất. Vì vậy, không được mặc định rằng mọi dãy mang tên UID đều là một mã bí mật, luôn cố định và khác mọi thẻ khác. [Hướng dẫn xử lý UID của NXP](https://www.nxp.com/docs/en/application-note/AN10927.pdf).

Với bãi xe đang xét, UID là khóa dùng để liên kết thẻ với dữ liệu. Muốn cách này hoạt động ổn định, hệ thống cần tiếp nhận đầy đủ độ dài nhận dạng của loại thẻ đã chọn và sử dụng một cách biểu diễn nhất quán.

Đặc biệt, không được tùy ý bỏ phần đầu có giá trị bằng không, cắt ngắn nhận dạng dài hoặc gộp những dãy khác nhau thành cùng một giá trị hiển thị. Một phép biến đổi có vẻ giúp dữ liệu ngắn hơn có thể tạo ra nhầm lẫn giữa hai thẻ.

## 5. Đọc UID không đồng nghĩa xác thực an toàn

Đọc UID trả lời câu hỏi đầu đọc đang thấy nhận dạng nào. Xác thực trả lời câu hỏi đối tượng đang giao tiếp có chứng minh được quyền hoặc bí mật cần thiết hay không. Đây là hai yêu cầu khác nhau.

Một UID có thể dùng tốt cho quản lý một tập thẻ trong mô hình thí nghiệm. Tuy nhiên, chỉ dựa vào UID không chứng minh được rằng thẻ không bị sao chép, không bị thay thế hoặc người cầm thẻ là chủ phương tiện.

Trong hệ thống hiện tại, cơ chế chính là nhận dạng theo UID; không có cơ sở để mô tả nó như một hệ thống đã xác thực mật mã chống giả mạo. Điều này cần được hiểu đúng khi báo cáo phạm vi bảo mật của mô hình.

Khi triển khai ở nơi có yêu cầu cao hơn, có thể cần thẻ hỗ trợ xác thực mật mã, đầu đọc phù hợp, quản lý khóa và quy trình xử lý thẻ bị mất. Những bổ sung đó là một bài toán thiết kế riêng, không tự xuất hiện chỉ vì thay đổi cách hiển thị UID.

## 6. Hai đường giao tiếp trong hệ thống

Có hai đường truyền cần phân biệt. Đường thứ nhất là giao tiếp vô tuyến giữa thẻ và RC522. Đường thứ hai là giao tiếp có dây giữa RC522 và Raspberry Pi.

Trong dự án, Pi điều khiển RC522 thông qua SPI bằng phần mềm trên các chân đã bố trí. Đường SPI chuyển yêu cầu và kết quả giữa hai mạch; nó không phải đường sóng vô tuyến mà thẻ sử dụng.

Lỗi trên hai đường có biểu hiện khác nhau. Nếu Pi không trao đổi được với RC522, cần kiểm tra kết nối điều khiển, nguồn và tín hiệu trên mạch. Nếu Pi giao tiếp được với RC522 nhưng không thấy một thẻ cụ thể, cần xem xét loại thẻ, vị trí anten và chất lượng giao tiếp vô tuyến.

Phân biệt hai lớp này giúp tránh tình huống thay thẻ liên tục trong khi đầu đọc chưa thực sự hoạt động, hoặc thay dây điều khiển trong khi vấn đề nằm ở một loại thẻ không tương thích.

## 7. Từ phát hiện thẻ đến nhận dạng hợp lệ

Quá trình nhận diện không nên được hiểu là thu được bất kỳ vài byte nào rồi ghi ngay một lượt xe. Trước hết, đầu đọc cần phát hiện đối tượng có phản hồi, lựa chọn đối tượng phù hợp và nhận được dữ liệu nhất quán.

Với thẻ có nhận dạng dài, thông tin có thể được trao đổi qua nhiều mức lựa chọn. Hệ thống cần ghép đầy đủ phần nhận dạng thực sự của thẻ, đồng thời phân biệt nó với các thông tin điều khiển đi kèm.

Trong thiết kế hiện tại, trình đọc kiểm tra tính hợp lệ của dữ liệu nhận dạng và phản hồi trước khi trả UID cho lớp xử lý bãi xe. Các phản hồi thiếu, có lỗi hoặc không hoàn tất quá trình lựa chọn không được dùng như một thẻ hợp lệ.

Kiểm tra lỗi truyền có ích để tránh dữ liệu bị hỏng do nhiễu. Tuy nhiên, dữ liệu truyền đúng không đồng nghĩa đối tượng đã được xác thực về quyền sử dụng. Tính toàn vẹn của một phản hồi và tính hợp pháp của người dùng là hai vấn đề riêng.

## 8. Nhiều thẻ trong vùng đọc

Khi hai thẻ cùng xuất hiện trước anten, phản hồi có thể chồng lên nhau. Ở mức giao thức, cơ chế chống va chạm và lựa chọn giúp quá trình giao tiếp phân biệt đối tượng để tiếp tục trao đổi.

Đối với bãi đỗ xe, yêu cầu nghiệp vụ vẫn nên là một lần chỉ đưa một thẻ vào vùng đọc. Việc giao thức có cơ chế xử lý nhiều phản hồi không có nghĩa phần mềm bãi xe nên tự chọn ngẫu nhiên một thẻ để tạo lượt.

Nếu ví chứa nhiều thẻ tương thích được đặt sát đầu đọc, người vận hành có thể không biết thẻ nào đã được chọn. Vì vậy, cần thiết kế trải nghiệm đủ rõ để người dùng đưa đúng thẻ, nhìn thấy phản hồi và rút thẻ trước lần tiếp theo.

Trong mô hình hiện tại, phản hồi có lỗi hoặc va chạm không được biến thành một UID có thể dùng để ghi lượt. Cách xử lý này ưu tiên việc không gán nhầm sự kiện cho một thẻ chưa rõ ràng.

## 9. Bài toán chống đọc lặp

Một người giữ thẻ trước đầu đọc trong vài giây có thể khiến phần cứng quan sát cùng thẻ nhiều lần. Về mặt vô tuyến, các lần quan sát đó có thể hoàn toàn đúng. Về mặt nghiệp vụ, người dùng chỉ thực hiện một hành động.

Nếu mỗi lần đọc đều được coi là một sự kiện mới, cùng một thẻ có thể tạo lượt vào rồi ngay lập tức kết thúc lượt đó, hoặc làm hệ thống phát loa và điều khiển cửa nhiều lần. Vì vậy, cần một cơ chế chuyển nhiều lần quan sát thành một lần quẹt có ý nghĩa.

Thiết kế đang xét dùng nguyên tắc giữ chốt sau khi đã nhận một thẻ. Chốt chỉ được mở lại khi thẻ vắng khỏi vùng đọc liên tục đủ lâu. Mặc định, khoảng vắng cần thiết là một giây.

Người dùng cần rút thẻ ra rồi mới quẹt lại. Chỉ đổi từ thẻ này sang thẻ khác trong khi vùng đọc chưa có khoảng vắng rõ ràng không được xem là một cách bảo đảm tạo sự kiện mới.

Đây là cơ chế xử lý trải nghiệm quẹt thẻ và tránh lặp sự kiện. Nó không phải cơ chế chống giả mạo thẻ hoặc chống phát lại ở mức bảo mật.

## 10. Phân biệt không có thẻ với mất tín hiệu tạm thời

Một lần không đọc được phản hồi có thể do người dùng đã rút thẻ, nhưng cũng có thể do tư thế thẻ hoặc nhiễu nhất thời. Nếu mở chốt ngay sau một lần không đọc được, một thẻ vẫn đang nằm trước anten có thể bị tính thành lần quẹt mới.

Yêu cầu có khoảng vắng liên tục giúp giảm vấn đề này. Tuy nhiên, nếu việc đọc chập chờn kéo dài hơn khoảng vắng đã chọn, cơ chế chốt vẫn có thể hiểu sai trạng thái vật lý.

Do đó, thời gian chống lặp cần được lựa chọn cùng với chất lượng đọc thực tế. Tăng thời gian quá nhiều làm người dùng thấy hệ thống phản hồi chậm khi muốn quẹt lại. Giảm quá nhiều làm nguy cơ lặp sự kiện tăng lên.

Cần kiểm thử cả trường hợp thẻ giữ yên, thẻ rung nhẹ, đưa thẻ sát rồi lùi ra một phần và rút hẳn khỏi anten. Chỉ thử bằng những lần quẹt rất rõ ràng chưa đủ để đánh giá cơ chế này.

## 11. Điều kiện nhận thẻ trong bãi xe

Đọc được UID là điều kiện đầu vào, nhưng chưa đủ để ghi một lượt. Hệ thống còn cần kiểm tra tình trạng xử lý hiện tại, dữ liệu của thẻ và những điều kiện nghiệp vụ đang bật.

Khi sử dụng HC-SR04, cả lượt vào và lượt ra đều cần một số đo khoảng cách hợp lệ, còn mới và nằm trong vùng cho phép. Trong cấu hình mặc định, số đo phải từ hai centimét đến dưới hai mươi lăm centimét và chưa quá hai giây.

Nếu điều kiện khoảng cách không đạt, hệ thống từ chối lượt quẹt thay vì âm thầm ghi nhận xe đã vào hoặc đã ra. Người dùng cần đưa xe đến vị trí phù hợp, rút thẻ rồi quẹt lại.

Cảm biến chỉ chứng minh một vật đang ở vùng đo phù hợp với bố trí thí nghiệm; nó không tự xác minh loại phương tiện, biển số hay quyền sở hữu xe. Cần tránh gán cho phép đo khoảng cách một ý nghĩa nhận dạng mà nó không có.

## 12. Hai loại thẻ và dữ liệu được lưu

### 12.1. Thẻ đã đăng ký

Thẻ đã đăng ký liên kết với biển số và thông tin chủ thẻ được lưu trong hệ thống. Khi nhận UID, hệ thống có thể lấy thông tin đó để hiển thị hoặc tạo lượt mới.

Đăng ký thẻ là một thao tác quản lý dữ liệu. Trong mô hình này, thông tin chủ thẻ và biển số nằm ở cơ sở dữ liệu của bãi xe, không được hiểu là đã ghi vào bộ nhớ vật lý của thẻ.

### 12.2. Thẻ khách vãng lai

Thẻ chưa đăng ký vẫn có thể được dùng cho một lượt gửi xe nếu bãi còn chỗ và các điều kiện khác đạt. Ảnh cùng thông tin OCR hỗ trợ mô tả phương tiện của lượt đó.

Một thẻ vãng lai có thể được tái sử dụng cho nhiều phương tiện ở những thời điểm khác nhau. Vì vậy, biển số cần gắn với từng lượt gửi xe, không được giữ một biển số cũ làm thông tin mặc định cho mọi lần dùng sau.

Việc cho phép thẻ chưa đăng ký được sử dụng là lựa chọn nghiệp vụ của bản thí nghiệm. Nó khác với một hệ thống kiểm soát ra vào chỉ cho phép danh sách thẻ đã được cấp quyền.

## 13. Xác định xe vào và xe ra

Trong mô hình một luồng xử lý theo UID, hệ thống xem thẻ đã có lượt đang đỗ hay chưa. Nếu chưa có, lần quẹt hợp lệ được xử lý như xe vào. Nếu đã có, lần quẹt hợp lệ được xử lý như xe ra của chính thẻ đó.

Tại lượt vào, hệ thống cần kiểm tra sức chứa trước khi tạo lượt. Tại lượt ra, hệ thống cần tìm và kết thúc đúng lượt đang mở, lưu thời điểm và tính phí theo quy tắc đã chọn.

Xe đang ở trong bãi vẫn phải được phép ra khi bãi đã đầy. Vì vậy, việc xác định lượt ra phải được xem xét trước khi áp dụng quy tắc từ chối xe vào do hết chỗ.

Cách suy ra hướng từ trạng thái thẻ đơn giản và phù hợp mô hình thí nghiệm, nhưng không trực tiếp đo hướng chuyển động thực tế. Nếu lịch sử bị thao tác sai hoặc người dùng quẹt lại không đúng tình huống, trạng thái suy ra có thể khác với phương tiện ngoài bãi.

Đối với bãi có cổng vào và cổng ra tách biệt, có thể phát triển việc xác định hướng theo vị trí đầu đọc hoặc hệ thống cảm biến. Đây là một hướng mở rộng, chưa phải đặc tính tự có của việc đọc UID.

## 14. Tính nhất quán khi xử lý nhiều sự kiện

Hai người có thể quẹt thẻ gần nhau về thời gian. Nếu cả hai yêu cầu đều đọc thấy còn một chỗ rồi cùng tạo lượt, hệ thống sẽ nhận quá sức chứa dù từng yêu cầu riêng lẻ tưởng như hợp lệ.

Tương tự, hai yêu cầu của cùng một UID có thể cùng tìm thấy một lượt đang mở. Nếu không có cơ chế bảo vệ, cả hai có thể cùng cố gắng kết thúc hoặc tạo dữ liệu không nhất quán.

Vì vậy, cần bảo đảm việc đọc trạng thái, kiểm tra điều kiện và cập nhật lượt xe được thực hiện nhất quán. Thiết kế hiện tại xử lý lượt tuần tự ở lớp điều phối và sử dụng giao dịch cơ sở dữ liệu cho những thay đổi cần đi cùng nhau.

Cơ chế chống đọc lặp và cơ chế bảo vệ dữ liệu giải quyết hai vấn đề khác nhau. Chống đọc lặp giảm số sự kiện không mong muốn từ cùng hành động vật lý; bảo vệ dữ liệu giữ các thay đổi hợp lệ không xung đột khi được xử lý.

## 15. Quan hệ giữa thẻ, OCR và ảnh

Thẻ giúp tìm lượt xe, nhưng bản thân UID không mô tả chiếc xe đang đứng tại cổng. OCR và ảnh bổ sung thông tin về phương tiện, phục vụ quan sát và đối chiếu.

Với thẻ đăng ký, OCR khác biển số đã lưu là một dấu hiệu cần thể hiện rõ. Trong thiết kế đang xét, kết quả khác biệt không làm hệ thống chuyển sang kết thúc lượt của một thẻ khác.

Khi xe ra, việc giữ lại biển số và ảnh vào giúp bảo toàn thông tin của lượt đã bắt đầu. Ảnh ra là bằng chứng bổ sung, không phải lý do để ghi đè toàn bộ thông tin trước đó bằng một dự đoán mới.

Một người cầm đúng thẻ chưa chắc đang đưa ra đúng phương tiện. Vì vậy, nhận dạng theo thẻ trong mô hình này hỗ trợ quản lý lượt, nhưng không đủ để kết luận đã giải quyết hoàn toàn bài toán chống lấy nhầm xe.

## 16. Từ ghi nhận dữ liệu đến điều khiển barrier

Sau khi một lần quẹt được chấp nhận, dữ liệu lượt xe cần được lưu trước khi hệ thống thông báo và điều khiển cửa. Nếu thông báo thành công trước nhưng lưu dữ liệu thất bại sau, người dùng có thể đã đi qua cổng mà lịch sử không phản ánh sự kiện đó.

Trong chuỗi hoạt động hiện tại, LCD hiển thị thông tin, loa đọc nội dung nếu được bật, rồi servo mới mở cửa. Những thiết bị này nhận kết quả nghiệp vụ, không tự quyết định thẻ là xe vào hay xe ra.

Lỗi đầu ra có thể xuất hiện sau khi dữ liệu đã lưu. Khi LCD hoặc loa lỗi, việc mở cửa bị chặn nhưng lượt đã ghi không tự bị xóa. Tình huống này cần được người vận hành nhận biết để tránh quẹt lại một cách không có kiểm soát và vô tình đảo trạng thái lượt.

Tương tự, lệnh servo thực hiện xong không tự chứng minh một xe đã đi qua. Muốn xác nhận hành trình vật lý cần thêm cảm biến hoặc bằng chứng phù hợp. Đây là khoảng cách giữa trạng thái dữ liệu và trạng thái thực tế cần được tính đến khi vận hành.

## 17. Những lỗi thường gặp và hướng phân loại

| Biểu hiện | Nhóm vấn đề cần phân biệt |
|---|---|
| Không giao tiếp được với đầu đọc | Nguồn, dây điều khiển, chân kết nối hoặc đầu đọc |
| Một số thẻ đọc được, một số không | Loại thẻ, giao thức và tình trạng anten/thẻ |
| Chỉ đọc khi đặt ở một góc rất cụ thể | Vị trí lắp, tư thế anten hoặc môi trường xung quanh |
| Giữ thẻ gây nhiều sự kiện | Cơ chế chống lặp hoặc trạng thái đọc chập chờn |
| Đọc UID nhưng không tạo lượt | Điều kiện khoảng cách, sức chứa hoặc quy tắc xử lý |
| Dữ liệu đã thay đổi nhưng cửa chưa mở | Lỗi LCD, loa, servo hoặc chuỗi đầu ra |
| Thẻ dẫn đến thông tin xe không mong muốn | Dữ liệu liên kết, tái sử dụng thẻ hoặc lịch sử lượt |
| Thiết bị có NFC nhưng không dùng được | Không tương thích giao thức/chức năng, chưa thể kết luận đầu đọc hỏng |

Không nên gom mọi biểu hiện thành lỗi NFC. Cách phân loại đúng giúp biết cần xem phần vô tuyến, giao tiếp có dây, dữ liệu hay ngoại vi đầu ra.

## 18. Đánh giá hệ thống nhận thẻ

### 18.1. Đọc đúng trong phạm vi thiết kế

Tập kiểm tra cần có nhiều thẻ thuộc những loại dự kiến sử dụng. Cần đo tỷ lệ đọc đúng, tỷ lệ không đọc được và số tình huống tạo nhận dạng không mong muốn. Không nên chỉ kiểm tra một thẻ ở đúng một vị trí.

### 18.2. Tạo đúng một sự kiện

Cần thử giữ thẻ lâu, rung thẻ, rút ra một phần, rút hẳn rồi đưa lại, đổi thẻ nhanh và đưa hai thẻ gần nhau. Mục tiêu là mỗi hành động được chấp nhận tạo đúng một sự kiện, không bỏ sót và không nhân đôi.

### 18.3. Thời gian phản hồi

Cần tách thời gian phát hiện thẻ khỏi thời gian xử lý toàn bộ lượt. Nếu đầu đọc phản hồi nhanh nhưng OCR hoặc loa mất nhiều thời gian, người dùng vẫn có thể cảm thấy quẹt thẻ chậm.

Nên đo từ lúc thẻ vào vùng đọc đến lúc hệ thống nhận biết, đến lúc có thông báo và đến lúc cửa được điều khiển. Mỗi mốc phản ánh một vấn đề khác nhau.

### 18.4. Đúng nghiệp vụ

Các tình huống quan trọng gồm thẻ đăng ký, thẻ vãng lai, bãi đầy, xe ra khi bãi đầy, OCR sai, mất camera, số đo khoảng cách quá cũ, thiết bị đầu ra lỗi và ứng dụng khởi động lại.

Kết quả cần kiểm tra không chỉ là cửa có mở hay không. Phải xem lượt xe có được tạo hoặc kết thúc đúng, phí có đúng lượt và số chỗ còn lại có nhất quán hay không.

## 19. Mất điện, khởi động lại và khả năng phục hồi

Mất điện có thể xảy ra trước khi lưu lượt, sau khi lưu nhưng trước khi mở cửa, hoặc khi barrier đang chuyển động. Những thời điểm này dẫn đến các tình huống khác nhau.

Dữ liệu đã lưu và trạng thái cơ khí không phải một giao dịch duy nhất. Cơ sở dữ liệu có thể biết một lượt đã bắt đầu, nhưng không tự biết xe đã đi qua cổng hay thanh chắn đã ở vị trí nào sau khi nguồn mất.

Khi khởi động lại, cần khôi phục trạng thái lượt từ dữ liệu bền vững và xử lý tình trạng thực tế theo quy trình vận hành. Không nên tự suy luận rằng mọi lệnh cửa trước khi mất điện đều đã hoàn thành.

Đối với mô hình servo quay liên tục không có phản hồi vị trí, giới hạn này càng rõ. Tự phát một lệnh đóng cửa khi khởi động không phải lúc nào cũng khôi phục đúng vị trí, và có thể tạo chuyển động ngoài dự kiến.

## 20. Quản lý vòng đời thẻ

Một hệ thống dùng lâu dài cần phân biệt cấp thẻ, sử dụng thẻ, thay đổi thông tin, thu hồi và xử lý thất lạc. Nếu một thẻ không còn được phép sử dụng nhưng UID vẫn có liên kết cũ, người vận hành có thể hiểu sai quyền của người cầm thẻ.

Với thẻ vãng lai tái sử dụng, cần bảo đảm lượt trước đã được giải quyết trước khi giao thẻ cho người tiếp theo. Nếu thẻ vẫn còn một lượt đang đỗ, việc đưa cho người mới có thể khiến lần quẹt tiếp theo được hiểu là xe ra của lượt trước.

Không nên xóa hoặc sửa lịch sử chỉ để làm cho một thẻ có vẻ sẵn sàng nếu chưa xác minh tình trạng phương tiện ngoài bãi. Việc quản lý thẻ phải gắn với kiểm tra trạng thái thực tế và trách nhiệm của người vận hành.

Những chức năng như thu hồi theo danh sách, thay thế thẻ bị mất hoặc xác thực nâng cao cần được xác định rõ khi phát triển tiếp. Không được mô tả chúng như khả năng đã có chỉ vì hệ thống hiện đọc được UID và lưu thông tin chủ thẻ.

## 21. Phạm vi áp dụng của mô hình

Bản thí nghiệm giải quyết việc nhận diện một tập thẻ tương thích, tránh lặp sự kiện quẹt, liên kết thẻ với lượt xe và phối hợp với OCR cùng các ngoại vi. Nó giúp thể hiện một quy trình hoàn chỉnh từ nhận biết thẻ đến cập nhật dữ liệu và điều khiển cửa.

Để đánh giá khả năng dùng ngoài thực tế, cần thêm số liệu về độ ổn định đọc, lỗi nghiệp vụ, phục hồi sau sự cố và khả năng xử lý ngoại lệ của người vận hành. Chỉ việc quẹt thẻ và thấy barrier mở chưa đủ để kết luận hệ thống đáp ứng yêu cầu của một bãi đỗ xe thương mại.

Yêu cầu về bảo mật cũng cần được đánh giá đúng với cơ chế đang sử dụng. Một hệ thống nhận dạng theo UID có phạm vi bảo đảm khác với một hệ thống xác thực mật mã và kiểm chứng phương tiện độc lập. Việc nêu rõ giới hạn giúp các kết quả thử nghiệm có ý nghĩa và tạo cơ sở phù hợp cho những bước phát triển tiếp theo.
