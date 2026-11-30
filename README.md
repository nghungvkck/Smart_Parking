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

### 3.1. Cài đặt lần đầu hoặc tạo lại môi trường

Thực hiện trên **Raspberry Pi 3B+**, Raspberry Pi OS/Debian có kho gói Raspberry Pi. Môi trường hiện được kiểm tra trên Debian 13 (Trixie), ARM64. Dùng Python **3.11 trở lên**. Chép hoặc clone toàn bộ dự án vào `~/smart_parking` trước khi làm các bước dưới đây.

**Cài công cụ hệ thống** (cần Internet và quyền `sudo`):

```bash
sudo apt update
sudo apt install -y python3-venv python3-dev build-essential swig \
  libgpiod-dev libjpeg-dev zlib1g-dev \
  tesseract-ocr tesseract-ocr-eng espeak-ng alsa-utils \
  device-tree-compiler rpicam-apps-core
```

`rpicam-vid` cung cấp camera; Tesseract với model `eng` cung cấp OCR offline; `espeak-ng` và `aplay` cung cấp giọng đọc tiếng Việt. Đây là công cụ hệ thống, không cài qua pip. Nếu bản Raspberry Pi OS cũ chỉ có `libcamera-vid`, chương trình cũng hỗ trợ công cụ đó; tên gói camera phụ thuộc phiên bản hệ điều hành.

**Tạo môi trường Python và cài thư viện**:

```bash
cd ~/smart_parking
python3 -m venv ~/nfc_env
source ~/nfc_env/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirement.txt
```

Tên tệp của dự án là **`requirement.txt`**. Tệp này ghi các thư viện cần cho dự án và phiên bản đang dùng trên Pi: Blinka, SPI bitbang/busdevice cho RC522, `gpiod`, `lgpio` và Pillow cho vùng cắt OCR. HTTP server, SQLite và kiểm thử Python dùng thư viện chuẩn. Không cần Flask, OpenCV, `mfrc522` hay thư viện PN532.

Nếu `~/nfc_env` đã tồn tại, chỉ kích hoạt rồi chạy lệnh cài pip ở trên; không cần tạo lại. Khi chuyển sang máy hoặc thẻ nhớ mới, sao lưu và chép riêng thư mục `data/` nếu muốn giữ thẻ, lịch sử, cấu hình, ảnh và tài khoản cũ. Nếu chưa có tài khoản, lần chạy đầu tự tạo `data/admin.json`; xem mật khẩu trực tiếp trên Pi và giữ riêng tệp đó.

**Sinh file native từ cấu hình chung** (không mở GPIO hoặc sửa boot):

```bash
cd ~/smart_parking
source ~/nfc_env/bin/activate
python -m config.settings --export-native
```

Lệnh này sinh `ngoai_vi/native/parking-config.h` và `parking-max98357a-overlay.dts` từ `config/settings.py`. Đây là file phục vụ biên dịch, không chỉnh tham số trực tiếp trong các file được sinh.

**Biên dịch thư viện LCD cho đúng kiến trúc máy**:

```bash
cd ~/smart_parking
cc -O2 -Wall -Wextra -fPIC -shared \
  ngoai_vi/native/parking-lcd-i2c.c \
  -o ngoai_vi/native/parking-lcd-i2c.so
```

Không dùng bản `.so` ARM64 trên hệ điều hành ARM32 hoặc máy x86; biên dịch lại từ mã C như trên.

**Thiết lập ngoại vi trên máy mới**:

- Nối dây theo mục 1. RC522 dùng SPI bằng phần mềm trên GPIO26/13/22, LCD dùng I2C riêng trên GPIO16/20.
- Tài khoản chạy cần quyền truy cập GPIO, camera và âm thanh. Trên Raspberry Pi OS, dùng `sudo usermod -aG gpio,video,audio "$USER"`, rồi đăng xuất và đăng nhập lại.
- Với loa MAX98357, biên dịch và chép overlay tùy chỉnh:

```bash
cd ~/smart_parking
dtc -@ -I dts -O dtb \
  -o ngoai_vi/native/parking-max98357a.dtbo \
  ngoai_vi/native/parking-max98357a-overlay.dts
sudo install -m 644 ngoai_vi/native/parking-max98357a.dtbo \
  /boot/firmware/overlays/parking-max98357a.dtbo
```

Thêm `dtoverlay=parking-max98357a` vào phần `[all]` của `/boot/firmware/config.txt` nếu chưa có; hệ điều hành cũ có thể dùng `/boot/config.txt` và `/boot/overlays/`. Không bật thêm overlay khác chiếm GPIO18/19/21 của loa. Khởi động lại Pi sau khi đổi cấu hình boot, rồi kiểm tra `aplay -l` có card `MAX98357A`. Pi hiện tại đã cấu hình loa nên không cần làm lại bước này khi chỉ tạo lại môi trường Python.

**Kiểm tra cài đặt trước khi chạy**:

```bash
source ~/nfc_env/bin/activate
cd ~/smart_parking
python -m pip check
python app.py --help
tesseract --list-langs
command -v rpicam-vid || command -v libcamera-vid
command -v espeak-ng
command -v aplay
```

Danh sách ngôn ngữ Tesseract cần có `eng`. Các lệnh trên không khởi động barrier. Có thể kiểm tra web bằng dữ liệu tạm, không mở phần cứng:

```bash
python app.py --simulate --host 127.0.0.1 --port 8081 --data "$(mktemp -d)"
```

Mở `http://127.0.0.1:8081` trên Pi; mật khẩu nằm trong `admin.json` của thư mục tạm vừa tạo. Dừng bằng Ctrl+C. Để chạy phần cứng thật, làm theo mục 3.2.

### 3.2. Chạy chương trình hằng ngày

Thực hiện trên Raspberry Pi, trong dự án `/home/nghung/smart_parking`. Cài môi trường theo mục 3.1 nếu chưa có; OCR dùng Tesseract offline với model `eng`.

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
  native/              Thư viện I2C C và DTBO đã biên dịch
config/settings.py     File duy nhất chứa mọi tham số, có chú thích tiếng Việt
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

## 5. Chỉnh tham số trong một file duy nhất

Tất cả tham số vận hành nằm trong **`config/settings.py`**, có chú thích ý nghĩa và đơn vị. Mở bằng:

```bash
nano ~/smart_parking/config/settings.py
```

Các `class` trong file chỉ để chia nhóm, không phải thiết bị và không cần tạo đối tượng. Giữ nguyên tên nhóm/tham số, sửa giá trị bên phải dấu `=`:

| Nhóm trong `settings.py` | Tham số |
|---|---|
| `paths` | Đường dẫn dữ liệu, giao diện, SQLite, tài khoản và thư viện native |
| `system` | Cổng web, bật/tắt thiết bị, mô phỏng, timeout chung và log |
| `parking` | Sức chứa/giá phí mặc định, giới hạn form, lịch sử, ngưỡng khoảng cách và timeout chuỗi ngoại vi |
| `peripherals` | GPIO BCM, SPI RC522, thời gian rút thẻ, xung/thời gian servo và HC-SR04 |
| `camera` | Độ phân giải, FPS, JPEG quality, thời hạn frame và nối lại camera |
| `ocr` | ROI, PSM, timeout, độ tin cậy, model ngôn ngữ và giới hạn ảnh |
| `audio` | Card ALSA, tốc độ/âm lượng đọc, WAV và chân I2S của MAX98357A |
| `lcd` | Kích thước LCD, địa chỉ PCF8574, GPIO I2C và timing Python/native |
| `ui` | Chu kỳ cập nhật trình duyệt và locale |

Ví dụ trong nhóm `camera`, đặt `FPS = 5` và `JPEG_QUALITY = 85`. Trong nhóm `peripherals`, `SERVO_OPEN_SECONDS`/`SERVO_CLOSE_SECONDS` là thời gian quay, `GATE_HOLD_SECONDS` là thời gian giữ cửa mở; đều tính bằng giây.

Sau khi sửa, dừng đúng tiến trình rồi chạy lại để nạp cấu hình mới; không mở bản thứ hai đang giữ camera/GPIO. Cờ CLI được truyền rõ ràng vẫn ưu tiên hơn mặc định: `--camera-fps`, `--port`, `--lcd`/`--no-lcd`, `--servo`/`--no-servo`, `--distance`/`--no-distance`, `--ocr`/`--no-ocr`, `--audio`/`--no-audio`.

**Giá phí và sức chứa đã lưu** tiếp tục đổi trên trang Quản lý. `parking.DEFAULT_SETTINGS` chỉ áp dụng cho SQLite mới hoặc Reset toàn bộ; sửa mặc định không tự ghi đè dữ liệu đang dùng. Mật khẩu vẫn ở `data/admin.json`, không đưa vào file cấu hình.

**GPIO/timing native LCD hoặc chân I2S:** sửa tham số trong `settings.py`, chạy `python -m config.settings --export-native`, rồi làm lại bước biên dịch LCD/cài overlay ở mục 3.1. Đổi overlay cần reboot Pi. File header/DTS được sinh nằm trong `ngoai_vi/native/`; không chỉnh chúng trực tiếp. Các mã thanh ghi/bit cố định của giao thức RC522 và HD44780 vẫn nằm trong driver.

Giao diện nạp `/config.js` từ cùng cấu hình Python, dùng chung giới hạn nhập và thông tin reset với backend. Các hàm Python có docstring; xử lý khóa, SQLite, OCR, Future giữ LCD, servo, ECHO, SPI, I2C và các hàm JavaScript khó đọc có chú thích tại chỗ.
