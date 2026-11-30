# Bãi đỗ xe thông minh

## 1. Sơ đồ chân

Số GPIO theo chuẩn **BCM**, cột chân vật lý theo đầu nối 40 chân của Raspberry Pi 3B+.

| Thiết bị | Tín hiệu BCM | Chân vật lý |
|---|---|---|
| RC522 | SCK26, MOSI13, MISO22, SS6, RST5; VCC 3,3 V; IRQ để hở | 37, 33, 15, 31, 29; nguồn 1/17 |
| Loa MAX98357 | BCLK18, LRC19, DIN21; VIN 5 V | 12, 35, 40; nguồn 2/4 |
| LCD 16×4, địa chỉ 0x27 | SDA16, SCL20; VCC 3,3 V | 36, 38; nguồn 1/17 |
| Servo quay liên tục 360° | Signal27 | 13 |
| HC-SR04 | TRIG24, ECHO23; VCC 5 V | 18, 16; nguồn 2/4 |
| Camera | Cáp CSI | Cổng CSI |

Các module nối chung GND. ECHO của HC-SR04 đi qua chia áp/chuyển mức về **3,3 V** trước khi nối GPIO23.

## 2. Logic bãi đỗ xe

1. **Hai loại thẻ:** thẻ đã đăng ký dùng biển số và chủ thẻ đã lưu; thẻ chưa đăng ký được dùng ngay như thẻ khách vãng lai.
2. **Điều kiện nhận thẻ:** khi bật cảm biến khoảng cách, cả vào/ra cần số đo **2 ≤ khoảng cách < 25 cm**, mới trong **2 giây**. Rút thẻ khỏi đầu đọc ít nhất **1 giây** giữa hai lần quẹt.
3. **Xe vào:** UID chưa có lượt đang đỗ thì tạo lượt vào nếu còn chỗ. Chụp ảnh mới sau khi quẹt và đưa chính ảnh đó qua OCR. Khách vãng lai dùng biển số/chuỗi dự đoán OCR; không đọc được thì lưu **Chưa nhận diện**. Thẻ đăng ký vẫn dùng thông tin đã lưu.
4. **Xe ra:** UID đã có lượt đang đỗ thì kết thúc đúng lượt của thẻ đó và tính phí. **Không yêu cầu OCR trùng biển số.** Giữ biển số của lượt vào; lưu thêm ảnh ra nếu chụp được. Bãi đầy vẫn cho xe đang đỗ ra.
5. **OCR hoặc camera lỗi:** vẫn ghi lượt và xử lý theo thẻ, kèm trạng thái trên web. OCR chỉ cung cấp thông tin trong bản thí nghiệm này.
6. **Lượt thành công:** LCD hiển thị → loa đọc biển số (xe ra đọc thêm phí) → servo mở **1,25 giây**, giữ mở **3 giây**, đóng **1,25 giây** → giữ LCD thêm **2 giây** rồi về chờ. Servo về trung tính và tắt PWM sau mỗi chiều quay. Lỗi LCD/loa chặn bước mở cửa.

Mặc định: **10 chỗ, 5.000 đồng/10 giây, miễn 0 giây**. Có thể đổi trên trang Quản lý. Phí áp dụng theo giá tại lúc ra:

```text
Phí = ceil(max(0, giờ ra - giờ vào - thời gian miễn phí) / giây mỗi block) × giá mỗi block
```

Giờ vào/ra được chốt sau chụp ảnh, trước khi đợi OCR nên thời gian OCR không cộng thêm vào phí. Tiền hiển thị là khoản ghi nhận, chưa xác nhận thanh toán.

- **Chụp & đọc thử:** chỉ chạy OCR, không ghi lượt, không phát loa hoặc mở cửa.
- **Đăng ký thẻ:** thực hiện ở trang Quản lý; thẻ vãng lai có thể chuyển thành thẻ đăng ký.
- **Xóa lịch sử vào/ra:** xóa các lượt đã kết thúc và ảnh tương ứng, giữ xe đang đỗ và thẻ đăng ký.
- **Reset toàn bộ:** sau khi xác nhận, xóa mọi thẻ, lượt xe (kể cả đang đỗ), tiền và ảnh; trả cấu hình về mặc định. Giữ tài khoản đăng nhập web. Không reset khi đang xử lý xe/OCR.

## 3. Cách chạy chương trình

Thực hiện trên Raspberry Pi, trong dự án `/home/nghung/smart_parking`. Môi trường `nfc_env` đã có các thư viện cần thiết; OCR dùng Tesseract offline với model `eng`.

Kiểm tra trước để tránh chạy trùng ứng dụng:

```bash
pgrep -af '[p]ython.*app.py'
```

Nếu đã có bản chạy, dừng đúng PID bằng `kill <PID>` và chờ nhả camera/cổng 8080 trước khi chạy lại.

```bash
cd ~/smart_parking
source ~/nfc_env/bin/activate
python app.py --lcd --servo --distance --ocr \
  --ocr-roi 0.2,0.05,0.7,0.85 --ocr-psm 11 \
  --camera-fps 5 --camera-quality 85
```

Mở web tại `http://<IP-của-Pi>:8080`, đăng nhập tài khoản **admin** bằng mật khẩu đã thiết lập. Xem IP bằng `hostname -I`. Dừng chương trình chạy trực tiếp bằng **Ctrl+C**.

Camera dùng chung cho xem trực tiếp và chụp ảnh, độ phân giải **1280×720**, **5 FPS**, JPEG **85**. Chương trình chưa tự chạy sau khi khởi động lại Pi.

## 4. Cấu trúc mã nguồn

```text
app.py                 Điểm chạy giữ tương thích lệnh cũ
app/
  runtime.py           Tham số dòng lệnh, khởi tạo và dừng ứng dụng
  web.py               HTTP API, đăng nhập và luồng camera
  static/              HTML, CSS, JavaScript, SVG giao diện
logic/
  core.py              SQLite, thẻ, lượt xe và tính phí
  service.py           Điều phối luồng xe vào/ra
  plate_ocr.py         Nhận diện biển số offline
ngoai_vi/
  hardware.py          Camera dùng chung, đầu đọc NFC và servo
  rc522.py             Driver RC522
  distance.py          Cảm biến HC-SR04
  lcd.py, lcd_bus.py    LCD và giao tiếp I2C
  audio.py, gate.py     Loa và điều khiển barrier
  native/              Thư viện I2C C và overlay âm thanh
tests/                 Kiểm tra hồi quy bằng dữ liệu tạm, giả lập phần cứng
data/                  Dữ liệu thật, tài khoản và ảnh; không đưa vào Git
```

Lệnh chạy ở mục 3 vẫn dùng được; cũng có thể dùng `python -m app` với cùng tham số.
Đường dẫn mặc định `data/` luôn tính từ gốc dự án, không phụ thuộc thư mục chạy lệnh.

Kiểm tra khi sửa mã (không mở phần cứng hoặc sửa dữ liệu thật):

```bash
python -m unittest discover -s tests -v
node tests/test_ui_ocr.js
cc -Wall -Wextra tests/native/test-parking-lcd-i2c.c -o /tmp/parking-lcd-test
/tmp/parking-lcd-test
```
