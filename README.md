# Bãi đỗ xe thông minh

## 1. Sơ đồ chân

Số GPIO theo chuẩn **BCM**, cột chân vật lý theo đầu nối 40 chân của Raspberry Pi 3B+.

| Thiết bị | Tín hiệu BCM | Chân vật lý |
|---|---|---|
| RC522 | SCK26, MOSI13, MISO22, SS6, RST5; VCC 3,3 V; IRQ để hở | 37, 33, 15, 31, 29 |
| Loa MAX98357 | BCLK18, LRC19, DIN21; VIN 5 V | 12, 35, 40 |
| LCD 16×4, địa chỉ 0x27 | SDA16, SCL20; VCC 3,3 V | 36, 38 |
| Servo quay liên tục 360° | Signal27 | 13 |
| HC-SR04 | TRIG24, ECHO23; VCC 5 V | 18, 16 |
| Camera | Cáp CSI | Cổng CSI |

Các module nối chung GND. ECHO của HC-SR04 đi qua chia áp/chuyển mức về **3,3 V** trước khi nối GPIO23.

## 2. Logic bãi đỗ xe

### 2.1. Luồng xử lý xe vào/ra

1. **Hai loại thẻ:** thẻ đã đăng ký dùng biển số và chủ thẻ đã lưu; thẻ chưa đăng ký được dùng ngay như thẻ khách vãng lai (khi đó hệ thống sẽ lưu lại mã số thẻ và mã số biển số).
2. **Điều kiện nhận thẻ:** khi bật cảm biến khoảng cách, cả vào/ra cần số đo **2 ≤ khoảng cách < 25 cm**, tức khoảng cách của xe và thanh chắn phải dưới 25 cm. Màn hình LCD sẽ hiển thị khoảng cách cho người dùng biết.
3. **Xe vào:** UID chưa có lượt đang đỗ thì tạo lượt vào nếu còn chỗ. Chụp ảnh mới sau khi quẹt và sau đó đưa chính ảnh đó qua model của bài toán OCR. Khách vãng lai dùng biển số/chuỗi dự đoán OCR; không đọc được thì chỉ lưu ảnh và mã số thẻ.
4. **Xe ra:** UID đã có lượt đang đỗ thì kết thúc đúng lượt của thẻ đó và tính phí. Giữ biển số của lượt vào; lưu thêm ảnh ra.
5. **OCR hoặc camera lỗi:** vẫn ghi lượt và xử lý theo thẻ, kèm trạng thái trên web. OCR chỉ cung cấp thông tin trong bản thí nghiệm này.
6. **Lượt thành công:** LCD hiển thị → loa đọc biển số (xe ra đọc thêm phí) → servo mở **1,25 giây**, giữ mở **3 giây**, đóng **1,25 giây** → giữ LCD thêm **2 giây** rồi về chờ. Servo về trung tính và tắt PWM sau mỗi chiều quay. Lỗi LCD/loa chặn bước mở cửa.

Mặc định: **10 chỗ, 5.000 đồng/10 giây, miễn 0 giây**. Có thể đổi trên trang Quản lý. Phí áp dụng theo giá tại lúc ra.

### 2.2. Logic hoạt động của từng ngoại vi

**Đầu đọc thẻ RC522**

- Đọc UID của thẻ để xác định xe vào hoặc xe ra; không ghi dữ liệu lên bộ nhớ thẻ.
- Một lần giữ thẻ trước đầu đọc chỉ tạo một lượt xử lý. Phải rút thẻ khỏi đầu đọc liên tục ít nhất **1 giây** rồi mới quẹt lại.
- Thẻ được xử lý lần lượt để tránh tạo trùng lượt hoặc cho nhiều xe chiếm cùng một chỗ.

**Cảm biến khoảng cách HC-SR04**

- Đo khoảng cách bằng xung TRIG và thời gian phản hồi ECHO. Mặc định lấy mẫu mỗi **0,25 giây**, dùng trung vị của tối đa **5 mẫu gần nhất** để giảm nhiễu.
- Khi bật cảm biến, chỉ nhận thẻ nếu có số đo hợp lệ **2 ≤ khoảng cách < 25 cm** và số đo đó chưa quá **2 giây**. Điều kiện này áp dụng cho cả xe vào và xe ra.
- Khoảng cách được cập nhật trên web và màn hình chờ LCD. Nếu mất ECHO hoặc số đo ngoài dải hợp lệ, hệ thống bỏ các mẫu cũ; phải có số đo mới hợp lệ mới nhận thẻ.
- Cảm biến chỉ kiểm tra điều kiện trước khi nhận thẻ; thời gian giữ barrier mở vẫn theo cấu hình servo, không tự kéo dài theo khoảng cách.

**Camera CSI và OCR**

- Một luồng camera dùng chung cho hình trực tiếp trên web và ảnh chụp khi quẹt thẻ. Với lệnh chạy ở mục 3, camera hoạt động ở **1280×720, 5 FPS, JPEG 85**.
- Khi quẹt thẻ và bật OCR, hệ thống chờ một frame mới, lưu ảnh rồi đưa chính ảnh đó qua Tesseract offline với model `eng`. Vùng cắt ROI và chế độ PSM lấy từ tham số chạy hoặc cấu hình.
- Thời điểm vào/ra được chốt sau khi chụp ảnh, trước khi đợi OCR, để thời gian nhận diện không cộng thêm vào phí gửi xe.
- OCR chỉ bổ sung thông tin biển số. Nếu OCR khác biển số đã lưu hoặc không nhận diện được, việc vào/ra vẫn xác định theo UID thẻ.
- Nút **Chụp & đọc thử** chỉ nhận diện từ camera dùng chung, không ghi lượt, không phát loa và không mở barrier.

**Màn hình LCD 16×4**

- Khi chờ, hiển thị lời mời quẹt thẻ và khoảng cách nếu cảm biến được bật. Số đo mới không ghi đè nội dung của lượt xe đang xử lý.
- Khi có lượt thành công, hiển thị xe vào/ra, chủ thẻ hoặc UID, biển số và thông tin phí. Xe vào hiển thị chưa thu tiền; xe ra hiển thị phí đã ghi nhận.
- Tiếng Việt được chuyển thành ký tự không dấu để phù hợp LCD. Hệ thống đợi LCD xác nhận đã gửi đầy đủ nội dung trước khi phát loa và mở cửa.
- Nội dung giao dịch được giữ tối thiểu **3 giây** và đến khi chuỗi ngoại vi hoàn tất. Sau chu trình servo thành công, LCD được giữ thêm **2 giây** rồi trở về màn hình chờ.

**Loa MAX98357**

- Sau khi LCD hiển thị thành công, loa đọc biển số của lượt xe. Các chữ và số được đọc riêng để giữ đúng cả số 0 ở đầu.
- Xe ra được đọc thêm số tiền đã tính và lưu trong SQLite; xe vào không đọc tiền. Nếu chưa nhận diện được biển số, loa thông báo tình trạng đó.
- Giọng đọc tiếng Việt được tạo offline bằng `espeak-ng`, chuyển thành WAV stereo **48 kHz** rồi phát qua card ALSA của MAX98357.
- Hệ thống chờ loa đọc xong mới chuyển sang mở barrier.

**Servo quay liên tục 360° và barrier**

- Servo được điều khiển theo chiều quay và thời gian, không phải theo góc tuyệt đối. Khởi tạo chương trình không tự phát lệnh quay servo.
- Mặc định dùng PWM **50 Hz**: xung **1.600 µs** quay chiều mở trong **1,25 giây**, giữ cửa mở **3 giây**, rồi xung **1.400 µs** quay chiều đóng trong **1,25 giây**.
- Sau mỗi chiều quay, servo nhận xung trung tính **1.500 µs** trong **0,1 giây**, sau đó tắt PWM để tránh tiếp tục quay.
- Chỉ mở cửa sau khi lượt xe đã được lưu, LCD hiển thị thành công và loa hoàn tất nếu các thiết bị đó được bật. Một worker riêng xử lý các lệnh servo, không điều khiển đồng thời từ nhiều luồng.

**Xử lý khi ngoại vi gặp lỗi**

- Không có số đo khoảng cách hợp lệ khi cảm biến đang bật: từ chối lượt quẹt, không ghi lượt xe và không mở barrier.
- Camera hoặc OCR lỗi: vẫn xử lý theo thẻ, ghi thông tin có được và hiển thị cảnh báo trên web; có thể không có ảnh hoặc biển số nhận diện.
- LCD hoặc loa lỗi: lượt đã lưu không bị hoàn tác, nhưng bước mở barrier bị chặn. Servo lỗi cũng được ghi cảnh báo, không xóa lượt đã lưu.
- Các worker tự thử kết nối lại sau sự cố: mặc định **5 giây** với RC522, LCD và cảm biến; **3 giây** với camera.

Các giá trị trên là cấu hình mặc định hoặc giá trị của lệnh chạy ở mục 3. Có thể điều chỉnh tham số tương ứng trong **`config/settings.py`**.

## 3. Cách chạy chương trình

### 3.1. Cài đặt lần đầu hoặc tạo lại môi trường

Thực hiện trên **Raspberry Pi 3B+**. Clone toàn bộ dự án vào `~/smart_parking` trước khi làm các bước dưới đây.

**Cài công cụ hệ thống**

```bash
sudo apt update
sudo apt install -y python3-venv python3-dev build-essential swig \
  libgpiod-dev libjpeg-dev zlib1g-dev \
  tesseract-ocr tesseract-ocr-eng espeak-ng alsa-utils \
  device-tree-compiler rpicam-apps-core
```

**Tạo môi trường Python và cài thư viện**

```bash
cd ~/smart_parking
python3 -m venv ~/nfc_env
source ~/nfc_env/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirement.txt
```

**Chạy chương trình**

```bash
cd ~/smart_parking
source ~/nfc_env/bin/activate
python app.py --lcd --servo --distance --ocr \
  --ocr-roi 0.2,0.05,0.7,0.85 --ocr-psm 11 \
  --camera-fps 5 --camera-quality 85
```

Mở web tại `http://<IP-của-Pi>:8080`, đăng nhập tài khoản **admin** bằng mật khẩu đã thiết lập.

## 4. Cấu trúc mã nguồn

```text
OCR.md                              Phân tích chi tiết bài toán nhận diện biển số
NFC.md                              Phân tích chi tiết bài toán nhận diện thẻ
app.py                              Điểm chạy chương trình
requirement.txt                     Danh sách thư viện Python cần cài
config/
  settings.py                       File duy nhất chứa mọi tham số, có chú thích
app/
  __main__.py                       Hỗ trợ chạy bằng python -m app
  runtime.py                        Tham số dòng lệnh, khởi tạo và dừng ứng dụng
  web.py                            HTTP API, đăng nhập và luồng camera
  static/
    index.html                      Giao diện web
    style.css                       Định dạng và bố cục giao diện
    ui.js                           Xử lý tương tác, cập nhật trạng thái và hiển thị OCR
    demo-paper.svg                  Hình minh họa biển số dùng thử
logic/
  core.py                           SQLite, thẻ, lượt xe và tính phí
  service.py                        Điều phối luồng xe vào/ra
  plate_ocr.py                      Nhận diện biển số offline
ngoai_vi/
  hardware.py                       Camera dùng chung, đầu đọc NFC và servo
  rc522.py                          Driver RC522
  distance.py                       Cảm biến HC-SR04
  lcd.py, lcd_bus.py                 LCD và giao tiếp I2C
  audio.py, gate.py                  Loa và điều khiển barrier
  native/
    parking-lcd-i2c.c               Mã C giao tiếp I2C LCD
    parking-lcd-i2c.so              Thư viện LCD đã biên dịch
    parking-config.h                Header C sinh từ config/settings.py
    parking-max98357a-overlay.dts    Nguồn overlay loa sinh từ config/settings.py
    parking-max98357a.dtbo          Overlay loa đã biên dịch
tests/                              Kiểm tra hồi quy Python và JavaScript
  native/                           Kiểm tra giao thức I2C của thư viện C
data/                               Dữ liệu thật, tài khoản và ảnh; không đưa vào Git
```

Tài liệu chuyên đề: [Bài toán OCR](OCR.md) và [Bài toán NFC/RFID](NFC.md).
