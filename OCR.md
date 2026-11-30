# Bài toán nhận diện biển số xe bằng OCR

## 1. Mục tiêu của bài toán

Nhận diện biển số là quá trình biến thông tin nhìn thấy trong ảnh thành một chuỗi ký tự có thể lưu trữ, tìm kiếm và đối chiếu. Với bãi đỗ xe, đầu vào là hình ảnh phương tiện tại cổng; đầu ra mong muốn là biển số cùng bằng chứng hình ảnh, thời điểm ghi nhận và mức độ đáng tin của kết quả.

Một người có thể nhìn biển số trong khung cảnh phức tạp rồi bỏ qua cây cối, quần áo, đèn và chữ trên thân xe. Máy tính chỉ nhận được các điểm ảnh. Vì vậy, bài toán cần giải quyết cả việc chọn đúng thông tin trong ảnh lẫn việc diễn giải các nét thành chữ và số.

Trong hệ thống bãi xe đang xét, OCR đóng vai trò bổ sung thông tin cho lượt gửi xe. Thẻ xác định lượt vào hoặc ra, còn ảnh và biển số giúp người vận hành theo dõi, kiểm tra và xử lý tình huống không rõ ràng. Kết quả nhận diện không được xem là bằng chứng duy nhất để xác định quyền lấy xe.

## 2. Phân biệt OCR và toàn bộ hệ thống nhận diện biển số

OCR là nhận dạng ký tự quang học. Nhiệm vụ trực tiếp của nó là đọc chữ và số từ hình ảnh. Một hệ thống nhận diện biển số đầy đủ thường có phạm vi rộng hơn: tìm xe, xác định vị trí biển số, điều chỉnh hình học, đọc nội dung và liên kết kết quả với đúng phương tiện.

Việc tìm biển số và việc đọc biển số có thể thất bại độc lập. Một ảnh có thể chứa biển số rõ nét nhưng hệ thống chọn nhầm vùng có chữ quảng cáo. Ngược lại, hệ thống có thể tìm đúng biển số nhưng vẫn đọc sai vì ảnh nhòe hoặc phản sáng.

Trong một mô hình thí nghiệm có vị trí dừng xe tương đối cố định, có thể sử dụng một vùng nhận diện đã xác định trước. Cách này giảm công việc phải xử lý và phù hợp với máy tính nhỏ. Tuy nhiên, vùng cắt cố định không có khả năng tự tìm biển số khi xe dừng lệch nhiều. Đây là sự khác biệt cần trình bày rõ khi đánh giá một bản thử nghiệm và một hệ thống vận hành ngoài thực tế.

## 3. Đầu vào, đầu ra và điều kiện chấp nhận kết quả

Đầu vào không chỉ là một tấm ảnh bất kỳ. Ảnh phải gắn với một sự kiện cụ thể, chẳng hạn một lần quẹt thẻ tại cổng. Cần biết ảnh được chụp vào thời điểm nào, thuộc lượt nào và có phải khung hình mới sau khi người dùng đưa xe tới hay không.

Đầu ra nên bao gồm nội dung OCR thô, biển số đã chuẩn hóa nếu có, điểm tin cậy, trạng thái xử lý và liên kết đến ảnh. Chuỗi thô giúp giải thích vì sao hệ thống dự đoán như vậy. Chuỗi chuẩn hóa giúp tìm kiếm và so sánh. Hai loại dữ liệu này có mục đích khác nhau và không nên bị trộn thành một trường duy nhất.

Một kết quả có thể đọc được ký tự nhưng chưa đủ điều kiện xác nhận biển số. Ví dụ, nội dung có hình thức giống biển số nhưng điểm tin cậy thấp; hoặc OCR đọc rất rõ một dòng chữ nhưng dòng chữ đó không phải biển số. Vì vậy, khả năng đọc, mức tin cậy và tính phù hợp của nội dung là ba tiêu chí cần xem xét riêng.

## 4. Chất lượng ảnh quyết định giới hạn nhận diện

### 4.1. Kích thước biển số trong ảnh

Độ phân giải toàn ảnh không phản ánh đầy đủ lượng thông tin của biển số. Một ảnh lớn nhưng xe ở quá xa vẫn có thể chỉ dành vài điểm ảnh cho mỗi ký tự. Khi nét chữ đã biến mất trong lúc chụp, phóng to ảnh không thể khôi phục chính xác thông tin ban đầu.

Vì vậy, cần quan tâm chiều cao ký tự trong vùng biển số, độ rõ của nét mảnh và khoảng cách giữa các ký tự. Vị trí camera và vị trí dừng xe phải tạo được một vùng chữ đủ lớn, thay vì chỉ tạo ra một khung cảnh nhìn tổng thể đẹp mắt.

### 4.2. Ánh sáng và phản xạ

Biển số thường có bề mặt dễ phản xạ. Ánh đèn chiếu thẳng có thể làm một vùng trắng hoàn toàn, che mất nét chữ. Ở chiều ngược lại, vùng quá tối có thể khiến nền và ký tự gần như hòa vào nhau.

Cần phân biệt thiếu sáng với thiếu tương phản. Một ảnh nhìn sáng vẫn có thể khó đọc nếu nét chữ không nổi khỏi nền. Ánh sáng không đều cũng có thể làm nửa đầu biển số rõ nhưng nửa sau bị mất chi tiết.

### 4.3. Chuyển động và rung

Xe đang di chuyển, camera rung hoặc thời gian phơi sáng dài đều có thể làm nhòe ký tự. Nhòe thường biến các nét riêng thành một khối, khiến nhiều chữ và số trở nên giống nhau.

Do đó, một vị trí dừng xe rõ ràng có giá trị trực tiếp đối với OCR. Tăng số khung hình mỗi giây có thể tạo thêm cơ hội chọn ảnh tốt, nhưng không tự bảo đảm từng ảnh đều nét.

### 4.4. Góc nhìn và che khuất

Khi camera đặt lệch, hình chữ nhật của biển số trở thành một hình bị biến dạng. Các ký tự ở xa có thể nhỏ và dày hơn các ký tự gần. Bùn đất, khung giữ biển, móc khóa hoặc đồ vật phía trước xe còn có thể che mất một phần nội dung.

Đây không chỉ là vấn đề của bộ nhận diện. Cần xem xét cách bố trí camera và tư thế phương tiện trước khi kết luận rằng phải thay mô hình OCR.

## 5. Thu nhận ảnh trong bãi đỗ xe

Một hệ thống có xem camera trực tiếp thường lưu lại khung hình gần nhất. Tuy nhiên, khung hình gần nhất tại một thời điểm chưa chắc đã là ảnh của đúng lượt vừa quẹt thẻ. Nó có thể được tạo trước khi xe vào vị trí hoặc trước khi người dùng thay biển số thử nghiệm.

Để tránh nhầm lẫn, ảnh dùng cho OCR tự động nên là một khung hình mới xuất hiện sau sự kiện nhận thẻ. Sau khi chọn ảnh, cần lưu đúng ảnh đó và đưa chính nó qua nhận diện. Nếu ảnh hiển thị cho người vận hành khác ảnh đã nhận diện, việc kiểm tra sai số sẽ mất cơ sở.

Camera trực tiếp và ảnh chụp cũng cần chia sẻ nguồn hình một cách hợp lý. Việc nhiều thành phần cùng tranh quyền mở camera có thể gây mất kết nối hoặc tăng độ trễ. Về mặt bài toán, cần bảo đảm một nguồn ảnh nhất quán trước khi tối ưu bộ nhận diện.

## 6. Xác định vùng quan tâm

Vùng quan tâm là phần ảnh được chọn để nhận diện. Mục đích là loại bớt các khu vực không liên quan và dành khả năng xử lý cho vị trí có biển số.

Vùng quá rộng làm OCR phải nhìn cả nền, bánh xe, chữ trên áo và các chi tiết khác. Vùng quá hẹp lại có thể cắt mất ký tự đầu hoặc cuối. Do đó, vùng nhận diện cần có khoảng đệm vừa đủ và được đánh giá trên nhiều cách dừng xe.

Có thể mô tả vị trí vùng quan tâm theo tỷ lệ của toàn ảnh để giữ được ý nghĩa khi kích thước hình thay đổi. Tuy nhiên, cùng một tỷ lệ không đồng nghĩa cùng một vị trí trong thế giới thật nếu camera bị xoay hoặc dịch chuyển.

Trong bãi xe thật, việc xác định biển số tự động là một hướng phát triển phù hợp khi vị trí phương tiện thay đổi nhiều. Với bản thí nghiệm sử dụng vùng cố định, cần giới hạn kết luận trong phạm vi bố trí đã thử nghiệm.

## 7. Tiền xử lý ảnh và giới hạn của nó

Tiền xử lý nhằm làm nội dung chữ dễ đọc hơn, chẳng hạn chuyển sang ảnh xám, điều chỉnh tương phản, giảm nhiễu, sửa góc nghiêng hoặc thêm khoảng nền quanh chữ. Không có một chuỗi biến đổi duy nhất luôn tốt cho mọi ảnh.

Lọc quá mạnh có thể xóa nét mảnh. Làm sắc quá mức có thể tạo cạnh giả. Chuyển trắng đen không phù hợp có thể làm mất những vùng chữ vốn còn đọc được. Vì vậy, hiệu quả cần được kiểm tra bằng tập ảnh đại diện, không chỉ bằng cảm giác nhìn một ảnh sau xử lý.

Tài liệu Tesseract đề cập chất lượng ảnh, phân ngưỡng, góc nghiêng, đường viền và lựa chọn phân đoạn là những yếu tố ảnh hưởng đến kết quả. Tesseract cũng có các bước xử lý ảnh nội bộ, nên không thể mặc định rằng thêm nhiều bước bên ngoài luôn làm nhận diện tốt hơn. [Hướng dẫn chất lượng ảnh của Tesseract](https://tesseract-ocr.github.io/tessdoc/ImproveQuality.html).

Tiền xử lý không tạo lại thông tin đã mất. Một ký tự bị che hoàn toàn hoặc một vùng phản sáng trắng xóa không thể được xác nhận chỉ bằng việc làm ảnh đẹp hơn.

## 8. Nhận diện ký tự và mô hình đã học

Bộ nhận diện học mối quan hệ giữa các đặc trưng hình ảnh và chuỗi ký tự từ dữ liệu huấn luyện. Khi gặp ảnh mới, nó đưa ra cách diễn giải phù hợp với những gì đã học, thay vì nhìn và hiểu phương tiện như con người.

Tesseract là một công cụ OCR mã nguồn mở. Các phiên bản hiện đại có bộ nhận diện dựa trên mạng LSTM, một dạng mạng xử lý chuỗi. Việc sử dụng mô hình có sẵn không đồng nghĩa dự án đã tự huấn luyện một mô hình nhận diện biển số riêng. [Tài liệu chính thức Tesseract](https://tesseract-ocr.github.io/tessdoc/).

Trong hệ thống đang xét, mục tiêu là tận dụng bộ OCR có sẵn để đọc ảnh biển số hoặc mẫu biển số trong môi trường thử nghiệm. Khả năng đạt được trên giấy in rõ nét không thể tự suy rộng thành độ chính xác tương đương trên biển số thật ngoài trời.

## 9. Phân đoạn dòng chữ và thứ tự đọc

Biển số có thể trình bày nội dung trên một dòng hoặc nhiều dòng. Trước khi nhận diện đầy đủ, hệ thống cần hiểu phần nào là một dòng chữ và nên đọc theo thứ tự nào.

Tesseract có các chế độ phân đoạn khác nhau, trong đó có cách xử lý một khối chữ, một dòng hoặc chữ phân bố rời rạc. Việc chọn chế độ cần phù hợp với ảnh đầu vào. Một lựa chọn tốt cho mẫu một dòng chưa chắc phù hợp với mẫu hai dòng. [Các chế độ xử lý của Tesseract](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html).

Với biển số nhiều dòng, một lỗi đáng chú ý là đọc đúng từng ký tự nhưng ghép sai thứ tự. Nếu chỉ nhìn số lượng ký tự đúng, lỗi này có thể bị đánh giá nhẹ trong khi chuỗi biển số cuối cùng đã sai hoàn toàn.

## 10. Chuẩn hóa và kiểm tra tính hợp lý

Chuẩn hóa là đưa các cách biểu diễn tương đương về cùng một dạng để thuận tiện lưu trữ và đối chiếu. Những thao tác thường có ý nghĩa là thống nhất chữ hoa, xử lý khoảng trắng và chuẩn hóa dấu phân cách khi quy tắc đã rõ ràng.

Cần tách chuẩn hóa khỏi việc tự đoán ký tự. Chuyển một chữ có hình dáng giống số sang số tương ứng có thể sửa đúng một trường hợp nhưng làm sai trường hợp khác. Nếu hệ thống không có bằng chứng đủ mạnh, nên giữ chuỗi dự đoán và báo chưa xác nhận.

Quy tắc hình thức giúp loại bớt kết quả không giống biển số, nhưng không chứng minh nội dung là đúng. Một chuỗi sai vẫn có thể đúng hình thức. Ngược lại, một tập quy tắc quá hẹp có thể loại những biển số hợp lệ nằm ngoài phạm vi thử nghiệm.

Không nên tự chọn biển số gần nhất trong danh sách thẻ đã đăng ký rồi coi đó là kết quả OCR. Cách làm này dễ biến kỳ vọng của hệ thống thành kết quả nhận diện, đặc biệt khi nhiều biển số chỉ khác nhau một ký tự.

## 11. Điểm tin cậy và quyết định xác nhận

Điểm tin cậy là một tín hiệu do bộ nhận diện cung cấp về kết quả của nó. Một điểm cao không tự có nghĩa xác suất đúng ngoài thực tế cũng cao tương ứng. Muốn diễn giải điểm như xác suất, cần kiểm chứng và hiệu chuẩn trên dữ liệu đại diện của chính môi trường sử dụng.

Khi một biển số gồm nhiều phần được nhận diện riêng, điểm tổng hợp có thể che khuất một ký tự khó. Phần lớn nội dung rõ nét có thể kéo điểm trung bình lên dù ký tự quyết định vẫn bị đọc nhầm.

Vì vậy, cần kết hợp điểm tin cậy với hình thức chuỗi, chất lượng ảnh và khả năng đối chiếu. Ngưỡng cao thường làm tăng số trường hợp phải kiểm tra lại; ngưỡng thấp thường làm tăng số dự đoán sai được chấp nhận.

Không tồn tại một ngưỡng có thể tuyên bố tối ưu cho mọi camera và mọi điều kiện. Ngưỡng cần được chọn dựa trên hậu quả của nhận sai, tỷ lệ phải xử lý thủ công và kết quả thực nghiệm.

## 12. Các trạng thái kết quả cần phân biệt

| Trạng thái | Ý nghĩa nghiệp vụ |
|---|---|
| Nhận diện đủ điều kiện | Có nội dung phù hợp với quy tắc và ngưỡng xác nhận của hệ thống |
| Có dự đoán nhưng tin cậy thấp | Có chuỗi để người vận hành tham khảo, chưa xác nhận là biển số đúng |
| Nội dung không phù hợp | OCR có thể đã đọc chữ, nhưng chưa tạo được biển số thuộc phạm vi chấp nhận |
| Không có nội dung | Chưa đọc được ký tự có ích từ ảnh |
| Quá thời gian | Không có kết quả trong khoảng thời gian cho phép |
| Lỗi xử lý | Camera, dữ liệu ảnh hoặc bộ nhận diện gặp sự cố |

Không nên gom mọi trạng thái vào một kết luận “OCR sai”. Chúng có nguyên nhân và cách khắc phục khác nhau. Mất camera cần xử lý nguồn hình, còn nhận dạng kém trên ảnh rõ cần xem lại vùng cắt, phân đoạn hoặc khả năng của mô hình.

## 13. Vai trò của OCR trong lượt xe vào và xe ra

Với thẻ đã đăng ký, biển số và chủ thẻ được lấy từ thông tin đã lưu. Kết quả OCR khác biệt là thông tin cần chú ý, nhưng không được âm thầm thay đổi dữ liệu đăng ký.

Với khách vãng lai, OCR có thể cung cấp biển số cho lượt vào khi chưa có dữ liệu đăng ký trước. Nếu chưa nhận diện được, hệ thống cần giữ UID và ảnh nếu có, đồng thời thể hiện rõ phần thông tin còn thiếu.

Khi xe ra, lượt đang đỗ phải được xác định theo thẻ trong thiết kế hiện tại. Biển số của lượt vào được giữ để bảo toàn lịch sử; ảnh ra được bổ sung nếu chụp thành công. Không được dùng một dự đoán OCR khác để kết thúc lượt của phương tiện khác.

Thiết kế này giúp hệ thống vẫn hoạt động khi ảnh chưa tốt, nhưng cũng có giới hạn: nó không phải một cơ chế kiểm chứng độc lập rằng người cầm thẻ đang lấy đúng chiếc xe. Muốn bổ sung điều kiện đối chiếu bắt buộc cần có quy trình xử lý ngoại lệ riêng, thay vì chỉ siết một ngưỡng OCR.

## 14. Độ trễ và thời điểm tính phí

Độ trễ tổng thể gồm thời gian đợi ảnh mới, lưu ảnh, chuẩn bị ảnh, nhận diện và xử lý kết quả. Chỉ đo thời gian riêng của bộ OCR sẽ bỏ qua những khoảng chờ mà người dùng vẫn phải trải qua.

Trong bài toán tính phí, cần xác định một mốc sự kiện rõ ràng. Nếu lấy giờ ra sau khi OCR hoàn tất, hai xe được chụp cùng lúc nhưng có thời gian nhận diện khác nhau có thể bị tính phí khác nhau.

Thiết kế đang xét chốt thời điểm sau khi chụp và trước khi chờ OCR. Như vậy, độ trễ OCR không cộng thêm vào khoảng thời gian gửi xe đã chốt. Đây là quy tắc nghiệp vụ về thời gian, tách biệt với chất lượng nhận diện.

Máy tính nhỏ còn phải phục vụ web, camera và các ngoại vi. Giới hạn thời gian nhận diện và tài nguyên xử lý giúp một ảnh khó không giữ toàn bộ luồng xe quá lâu. Hết thời gian cần tạo ra trạng thái rõ ràng để hệ thống chuyển sang cách xử lý đã định.

## 15. Xây dựng dữ liệu đánh giá

Tập đánh giá cần chứa ảnh thật của điều kiện dự kiến vận hành, kèm nội dung biển số đã được người kiểm tra xác nhận. Cần giữ ảnh gốc để có thể kiểm tra lại nhãn khi xảy ra bất đồng.

Dữ liệu nên bao phủ các nhóm: đủ sáng, thiếu sáng, phản sáng, xe dừng lệch, biển số nghiêng, ảnh nhòe, một dòng, nhiều dòng và có che khuất. Tỷ lệ ảnh đẹp quá cao sẽ làm kết quả đánh giá không phản ánh những tình huống gây tắc cổng.

Không nên chia các frame gần nhau của cùng một lượt xe vào cả tập dùng để lựa chọn phương án và tập kiểm tra cuối cùng. Những ảnh này gần như trùng nhau, dễ tạo cảm giác hệ thống nhận diện tốt với dữ liệu mới trong khi thực chất đã thấy điều kiện rất tương tự.

Ảnh không đọc được ngay cả với người cũng cần được ghi nhận. Cần phân biệt lỗi do thiếu thông tin đầu vào với lỗi do bộ nhận diện không tận dụng được thông tin vốn có.

## 16. Các thước đo cần báo cáo

### 16.1. Đúng toàn bộ biển số

Đây là tỷ lệ mẫu mà toàn bộ chuỗi biển số đúng sau những chuẩn hóa đã thống nhất trước. Chỉ một ký tự sai cũng làm mẫu không đạt. Thước đo này gần với nhu cầu tra cứu một phương tiện cụ thể.

### 16.2. Lỗi ở mức ký tự

Có thể đếm số ký tự bị thay sai, bị thiếu và bị chèn thêm để mô tả mức sai lệch so với nhãn chuẩn. Tỷ lệ lỗi ký tự được tính từ tổng số thao tác sửa tối thiểu chia cho tổng số ký tự chuẩn trong tập đánh giá.

Chỉ số này giúp phân biệt sai một ký tự với sai gần như toàn bộ nội dung. Tuy nhiên, nó không thay thế tỷ lệ đúng toàn bộ biển số trong quyết định nghiệp vụ.

### 16.3. Chấp nhận sai và phải kiểm tra lại

Cần biết trong số kết quả được xác nhận có bao nhiêu kết quả thực sự sai. Đồng thời, cần biết bao nhiêu lượt không được xác nhận và phải chuyển sang người vận hành. Một hệ thống ít nhận sai nhưng yêu cầu kiểm tra lại phần lớn lượt xe vẫn có thể khó sử dụng.

Không nên chỉ công bố độ chính xác trên những mẫu đã được nhận diện thành công mà bỏ toàn bộ mẫu thất bại khỏi mẫu số. Cách báo cáo đó che giấu mức độ bao phủ thực tế.

### 16.4. Thời gian và tài nguyên

Nên báo thời gian trung vị, thời gian của nhóm lượt chậm và thời gian tối đa cho phép. Cần theo dõi thêm mức sử dụng bộ nhớ, CPU và tỷ lệ mất hình khi OCR chạy cùng web và các thiết bị khác.

## 17. Phân tích lỗi có hệ thống

Với mỗi lượt sai, nên xem lại ảnh gốc, vùng nhận diện, chuỗi thô, kết quả chuẩn hóa và trạng thái cuối. Mục đích là xác định lỗi nằm ở đâu, thay vì thay nhiều tham số cùng lúc rồi không biết yếu tố nào tạo ra khác biệt.

| Biểu hiện | Nhóm nguyên nhân nên kiểm tra |
|---|---|
| Luôn mất ký tự đầu hoặc cuối | Vùng cắt, vị trí dừng xe và khoảng đệm |
| Ảnh rõ nhưng ghép sai thứ tự | Bố cục nhiều dòng và cách phân đoạn |
| Ban ngày tốt, buổi tối kém | Chiếu sáng, phơi sáng và phản xạ |
| Đọc chữ trên thân xe | Chọn sai vùng hoặc chưa có bước tìm biển số |
| Điểm cao nhưng chuỗi sai | Giới hạn của điểm tin cậy, hình ảnh hoặc mô hình |
| Kết quả của xe trước | Đồng bộ sự kiện với frame, không chỉ chất lượng OCR |
| Có nhiều lượt quá thời gian | Tải hệ thống, kích thước ảnh và giới hạn tài nguyên |

Sau khi phân loại, nên thay đổi một nhóm nguyên nhân tại một thời điểm và đánh giá lại bằng cùng tập dữ liệu. Cần giữ riêng một tập kiểm tra cuối không dùng để lựa chọn các thay đổi.

## 18. Hướng phát triển và giới hạn kết luận

Các hướng mở rộng có thể gồm tìm biển số tự động, chỉnh phối cảnh, chọn frame theo chất lượng, tổng hợp nhiều frame và sử dụng mô hình chuyên cho biển số. Đây là những khả năng phát triển, không phải các tính năng mặc nhiên đã có trong bản thí nghiệm.

Khi dùng nhiều frame, cần bảo đảm chúng thuộc cùng phương tiện và cùng sự kiện. Nếu trộn ảnh của hai xe liên tiếp, một cơ chế tổng hợp kết quả có thể làm sai dữ liệu ngay cả khi từng bộ nhận diện riêng lẻ hoạt động bình thường.

Trước khi thay mô hình, cần biết phần sai số nào đến từ vị trí camera, ánh sáng, vùng cắt và đồng bộ thời gian. Một mô hình phức tạp hơn cũng không giải quyết được việc nhận nhầm ảnh của lượt xe khác.

Kết quả đánh giá cần gắn với điều kiện cụ thể: thiết bị, cách bố trí, loại ảnh, cách lấy mẫu và tiêu chí xác nhận. Khi chưa có thực nghiệm đủ rộng, không nên công bố một tỷ lệ chính xác chung cho mọi bãi xe hoặc khẳng định hệ thống có thể vận hành tự động hoàn toàn.
