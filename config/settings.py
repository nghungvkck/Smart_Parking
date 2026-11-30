"""TẤT CẢ tham số hệ thống bãi đỗ xe — chỉ sửa file này.

Các class bên dưới chỉ để chia nhóm, không phải thiết bị hoặc worker.
Giữ nguyên tên nhóm/tham số và sửa giá trị bên phải dấu =.
Sửa Python: khởi động lại ứng dụng. Cờ CLI được truyền rõ ràng sẽ ghi đè
mặc định tương ứng. Giá phí/sức chứa đã lưu trong SQLite vẫn đổi trên web.
Với GPIO LCD/I2S: chạy --export-native, biên dịch lại và làm theo README.
"""
from pathlib import Path

class paths:
    """Đường dẫn tuyệt đối, luôn tính từ gốc dự án thay vì thư mục terminal."""

    # Gốc dự án; tự tính từ vị trí settings.py, không phụ thuộc thư mục terminal.
    ROOT = Path(__file__).resolve().parent.parent

    # Thư mục chứa dữ liệu thật và tài khoản; --data có thể ghi đè đường dẫn này.
    DATA_DIR = ROOT / 'data'

    # Thư mục HTML, CSS, JavaScript và hình ảnh giao diện.
    STATIC_DIR = ROOT / 'app' / 'static'

    # Thư mục mã C, thư viện LCD và các file biên dịch cho ngoại vi.
    NATIVE_DIR = ROOT / 'ngoai_vi' / 'native'

    # Thư viện LCD đúng kiến trúc Pi, được Python nạp bằng ctypes.
    LCD_LIBRARY = NATIVE_DIR / 'parking-lcd-i2c.so'

    # Tên cơ sở dữ liệu SQLite bên trong DATA_DIR.
    DATABASE_FILENAME = 'parking.sqlite3'

    # Tên file tài khoản bên trong DATA_DIR; không lưu mật khẩu trong settings.py.
    AUTH_FILENAME = 'admin.json'

    # Thư mục con lưu ảnh xe, bên trong DATA_DIR.
    PHOTOS_DIRNAME = 'photos'


class system:
    """Web server, bật/tắt thiết bị và thời gian chờ chung; đơn vị là giây."""

    # Địa chỉ lắng nghe web; 0.0.0.0 cho phép các máy trong mạng truy cập.
    HOST = '0.0.0.0'

    # Cổng HTTP; ghi đè bằng --port.
    PORT = 8080

    # True: mô phỏng, không mở phần cứng; ghi đè bằng --simulate/--no-simulate.
    SIMULATE = False

    # Bật LCD mặc định; ghi đè bằng --lcd/--no-lcd.
    LCD_ENABLED = False

    # Bật barrier mặc định; ghi đè bằng --servo/--no-servo.
    SERVO_ENABLED = False

    # Bật HC-SR04 và điều kiện xe tới gần; --distance/--no-distance.
    DISTANCE_ENABLED = False

    # Bật OCR mặc định; ghi đè bằng --ocr/--no-ocr.
    OCR_ENABLED = False

    # Bật loa mặc định; ghi đè bằng --audio/--no-audio.
    AUDIO_ENABLED = True

    # Tên đăng nhập Basic Auth; mật khẩu nằm riêng trong data/admin.json.
    ADMIN_USERNAME = 'admin'

    # Số byte ngẫu nhiên khi tạo mật khẩu cho tài khoản mới.
    PASSWORD_TOKEN_BYTES = 12

    # Giới hạn kích thước JSON gửi lên API, đơn vị byte.
    MAX_REQUEST_BYTES = 8192

    # Số giây tối đa web đợi một frame camera mới.
    STREAM_FRAME_TIMEOUT = 3

    # Số giây tối đa ghi frame tới client trước khi ngắt kết nối chậm.
    STREAM_SOCKET_TIMEOUT = 10

    # Nhịp kiểm tra Future/hàng đợi, giây; giúp phản hồi tín hiệu dừng.
    WORKER_POLL_SECONDS = 0.1

    # Thời gian chờ trước khi nối lại NFC/LCD/cảm biến sau lỗi, giây.
    DEVICE_RETRY_SECONDS = 5

    # Số giây tối đa chờ một worker dừng.
    THREAD_JOIN_SECONDS = 2

    # Mức ghi log: DEBUG, INFO, WARNING hoặc ERROR.
    LOG_LEVEL = 'INFO'

    # Định dạng một dòng log theo chuẩn logging của Python.
    LOG_FORMAT = '%(asctime)s %(levelname)s %(message)s'


class parking:
    """Nghiệp vụ bãi xe và giới hạn đầu vào."""

    # Giá trị cho SQLite mới/reset toàn bộ; không ghi đè cấu hình bãi đang dùng.
    DEFAULT_SETTINGS = {
        'capacity': 10,           # Tổng số chỗ của bãi mới hoặc sau reset.
        'fee_per_block': 5000,    # Giá mỗi block, đơn vị đồng.
        'billing_seconds': 10,   # Độ dài một block tính phí, giây; phần lẻ làm tròn lên.
        'free_seconds': 0,        # Thời gian miễn phí ở đầu lượt, giây.
    }

    # Cặp (nhỏ nhất, lớn nhất) cho mỗi trường trên trang Quản lý và API.
    SETTING_LIMITS = {
        'capacity': (1, 10000),
        'fee_per_block': (0, 10000000),
        'billing_seconds': (1, 86400),
        'free_seconds': (0, 86400),
    }

    # Số giây SQLite chờ khóa ghi của thao tác khác.
    DB_TIMEOUT_SECONDS = 10

    # Số lượt gần nhất được trả cho bảng lịch sử.
    HISTORY_LIMIT = 100

    # Số ký tự tối đa của biển số lưu trong hệ thống.
    PLATE_MAX_LENGTH = 24

    # Số ký tự tối đa của tên chủ thẻ.
    OWNER_MAX_LENGTH = 100

    # Độ dài UID tối thiểu sau khi bỏ dấu phân cách, đơn vị byte.
    UID_MIN_BYTES = 4

    # Độ dài UID tối đa, đơn vị byte; RC522 hỗ trợ UID 4/7/10 byte.
    UID_MAX_BYTES = 10

    # Độ dài ô nhập UID, tính cả dấu cách/dấu phân cách.
    UID_INPUT_MAX_LENGTH = 30  # Cho phép thêm dấu cách hoặc dấu phân tách UID.

    # Chỉ cho quẹt khi khoảng cách nhỏ hơn giá trị này, đơn vị cm.
    DISTANCE_THRESHOLD_CM = 25.0  # Cận trên loại trừ: đúng 25 cm chưa cho quẹt.

    # Số giây tối đa một số đo được xem là còn mới.
    DISTANCE_MAX_AGE_SECONDS = 2.0

    # Khoảng cách giữa hai lần cập nhật số đo trên LCD, giây.
    LCD_DISTANCE_INTERVAL = 1

    # Số giây tối đa đợi LCD xác nhận đã hiển thị lượt xe.
    LCD_COMPLETION_TIMEOUT = 10

    # Số giây tối đa đợi loa đọc xong biển số/phí.
    AUDIO_COMPLETION_TIMEOUT = 90

    # Số giây tối đa đợi chu trình mở-giữ-đóng barrier hoàn tất.
    GATE_COMPLETION_TIMEOUT = 10

    # Giữ nội dung LCD thêm từng này giây sau khi servo đóng xong.
    SERVO_TO_IDLE_SECONDS = 2.0


class peripherals:
    """GPIO theo BCM và thời gian lấy mẫu RC522, servo, HC-SR04."""

    # Chỉ số gpiochip Linux; 0 tương ứng /dev/gpiochip0.
    GPIO_CHIP = 0

    # Chân xung SPI mềm của RC522, số GPIO BCM.
    RC522_SCK = 26

    # Chân dữ liệu Pi → RC522, số GPIO BCM.
    RC522_MOSI = 13

    # Chân dữ liệu RC522 → Pi, số GPIO BCM.
    RC522_MISO = 22

    # Chân chọn chip RC522 (SS), số GPIO BCM.
    RC522_CS = 6

    # Chân reset RC522, số GPIO BCM.
    RC522_RST = 5

    # Tốc độ SPI mềm, bit/giây.
    RC522_BAUDRATE = 50000

    # Thời gian giữ reset ở mức thấp, giây.
    RC522_RESET_LOW_SECONDS = 0.01

    # Chờ RC522 ổn định sau reset, giây.
    RC522_RESET_SETTLE_SECONDS = 0.05

    # Số giây tối đa đợi thanh ghi reset hoàn tất.
    RC522_RESET_TIMEOUT = 0.3

    # Nhịp kiểm tra trạng thái reset, giây.
    RC522_RESET_POLL_SECONDS = 0.005

    # Deadline một lần trao đổi RF, giây.
    RC522_EXCHANGE_TIMEOUT = 0.15

    # Nhịp đọc cờ IRQ khi chờ phản hồi RF, giây.
    RC522_EXCHANGE_POLL_SECONDS = 0.001

    # Khoảng chờ giữa hai lần đọc đầu thẻ, giây.
    NFC_POLL_SECONDS = 0.05

    # Phải rút thẻ liên tục ít nhất từng này giây để quẹt lại.
    CARD_ABSENT_SECONDS = 1.0

    # Chân tín hiệu servo 360 độ, số GPIO BCM.
    SERVO_PIN = 27

    # Tần số PWM của servo, đơn vị Hz.
    SERVO_FREQUENCY = 50

    # Độ rộng xung trung tính để dừng quay, microsecond.
    SERVO_STOP_US = 1500

    # Độ rộng xung quay theo chiều mở, microsecond.
    SERVO_OPEN_US = 1600

    # Độ rộng xung quay theo chiều đóng, microsecond.
    SERVO_CLOSE_US = 1400

    # Thời gian quay chiều mở, giây; cần hiệu chỉnh theo barrier thật.
    SERVO_OPEN_SECONDS = 1.25

    # Thời gian quay chiều đóng, giây.
    SERVO_CLOSE_SECONDS = 1.25

    # Thời gian giữ xung trung tính trước khi tắt PWM, giây.
    SERVO_STOP_SECONDS = 0.1

    # Thời gian giữ cửa mở để xe đi qua, giây.
    GATE_HOLD_SECONDS = 3.0

    # Chân TRIG HC-SR04, số GPIO BCM.
    DISTANCE_TRIG = 24

    # Chân ECHO HC-SR04, số GPIO BCM; tín hiệu vào Pi phải về 3,3 V.
    DISTANCE_ECHO = 23

    # Số giây tối đa đợi phản hồi ECHO.
    DISTANCE_TIMEOUT = 0.12

    # Độ dài xung TRIG, giây; HC-SR04 cần ít nhất 10 microsecond.
    DISTANCE_TRIGGER_SECONDS = 0.00002  # HC-SR04 cần xung TRIG ít nhất 10 µs.

    # Nhịp kiểm tra dừng trong lúc đợi ECHO, giây.
    DISTANCE_WAIT_SECONDS = 0.01

    # Cận dưới khoảng đo hợp lệ, đơn vị cm.
    DISTANCE_MIN_CM = 2

    # Cận trên khoảng đo hợp lệ, đơn vị cm.
    DISTANCE_MAX_CM = 400

    # Vận tốc âm dùng đổi thời gian ECHO thành khoảng cách, cm/giây.
    SOUND_SPEED_CM_PER_SECOND = 34300

    # Số mẫu gần nhất dùng lọc trung vị chống nhiễu.
    DISTANCE_SAMPLE_COUNT = 5  # Lọc trung vị để giảm số đo nhiễu.

    # Khoảng cách giữa hai lần đo cảm biến, giây.
    DISTANCE_SAMPLE_INTERVAL = 0.25


class camera:
    """Camera CSI dùng chung giữa MJPEG trực tiếp và ảnh chụp OCR."""

    # Chiều rộng frame camera, pixel.
    WIDTH = 1280

    # Chiều cao frame camera, pixel.
    HEIGHT = 720

    # Số frame/giây mặc định; --camera-fps ghi đè, có thể dùng 5 trên Pi 3B+.
    FPS = 8

    # Chất lượng JPEG mặc định; --camera-quality ghi đè.
    JPEG_QUALITY = 75

    # Cặp (min, max) của FPS được CLI cho phép.
    FPS_RANGE = (1, 10)

    # Cặp (min, max) chất lượng JPEG được CLI cho phép.
    QUALITY_RANGE = (50, 95)

    # Tên công cụ camera, thử từ trái sang phải.
    COMMANDS = ('rpicam-vid', 'libcamera-vid')

    # Frame cũ hơn từng này giây không được dùng.
    FRAME_MAX_AGE_SECONDS = 3

    # Số giây tối đa chờ một frame khi chụp ảnh.
    FRAME_TIMEOUT = 5

    # Không có frame mới trong từng này giây thì khởi động lại luồng camera.
    STALL_TIMEOUT = 10

    # Chờ trước khi thử mở lại camera, giây.
    RETRY_SECONDS = 3

    # Số giây đợi tiến trình camera thoát sau terminate trước khi kill.
    STOP_TIMEOUT = 3

    # Nhịp kiểm tra dữ liệu pipe camera, giây.
    SELECT_TIMEOUT = 0.5

    # Số byte tối đa mỗi lần đọc pipe MJPEG.
    READ_CHUNK_BYTES = 65536

    # Giới hạn buffer JPEG chưa hoàn chỉnh để không tăng RAM vô hạn.
    MAX_JPEG_BUFFER_BYTES = 4 * 1024 * 1024


class ocr:
    """Tesseract offline; ROI là tỉ lệ x,y,rộng,cao trong ảnh 0..1."""

    # Vùng OCR chuẩn hóa (x, y, rộng, cao), 0..1; (0,0,1,1) là toàn ảnh.
    ROI = (0, 0, 1, 1)

    # Chế độ phân đoạn Tesseract; 7: một dòng, 6: khối chữ, 11: chữ rời.
    PSM = 7

    # Các chế độ PSM được ứng dụng cho phép.
    PSM_CHOICES = (6, 7, 8, 11, 13)

    # Số giây tối đa cho một lần OCR, tính cả xử lý ảnh.
    TIMEOUT = 8

    # Cặp (min, max) timeout OCR, đơn vị giây.
    TIMEOUT_RANGE = (1, 20)

    # Điểm tin cậy tối thiểu để xác nhận biển số, thang 0..100.
    MIN_CONFIDENCE = 40

    # Tên chương trình OCR cần có trong PATH.
    COMMAND = 'tesseract'

    # Model ngôn ngữ Tesseract; eng tương ứng gói tesseract-ocr-eng.
    LANGUAGE = 'eng'

    # OEM Tesseract; 1 dùng bộ nhận diện LSTM.
    ENGINE_MODE = '1'

    # Các ký tự được Tesseract phép dự đoán.
    CHAR_WHITELIST = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-.'

    # Số luồng OpenMP cho mỗi lần OCR; 1 giảm tải CPU Pi.
    THREADS = 1  # Hạn chế OpenMP để tránh chiếm hết CPU của Pi 3B+.

    # Nhịp kiểm tra timeout hoặc yêu cầu dừng OCR, giây.
    POLL_SECONDS = 0.2

    # Dung lượng ảnh đầu vào tối đa, byte.
    MAX_IMAGE_BYTES = 8 * 1024 * 1024

    # Số pixel tối đa khi mở ảnh để cắt ROI.
    MAX_IMAGE_PIXELS = 4_000_000

    # Kích thước lớn nhất của ảnh ROI đưa qua OCR, pixel (rộng, cao).
    CROP_MAX_SIZE = (1280, 720)

    # Viền trắng thêm quanh vùng OCR, pixel.
    CROP_BORDER_PIXELS = 12

    # Số ký tự tối đa giữ lại trong chuỗi OCR thô và hiển thị web.
    RAW_TEXT_MAX_LENGTH = 120


class audio:
    """ALSA và tổng hợp giọng nói tiếng Việt; thời gian chờ tính bằng giây."""

    # Định danh card ALSA cho aplay; --audio-device có thể ghi đè.
    DEVICE = 'plughw:CARD=MAX98357A,DEV=0'

    # Tên chương trình tổng hợp giọng nói.
    SYNTH_COMMAND = 'espeak-ng'

    # Tên chương trình phát WAV qua ALSA.
    PLAY_COMMAND = 'aplay'

    # Mã giọng đọc espeak-ng; vi là tiếng Việt.
    VOICE = 'vi'

    # Tốc độ espeak-ng, đơn vị từ/phút.
    SPEECH_SPEED = 115

    # Biên độ tổng hợp giọng trước khi khuếch đại, thang espeak-ng 0..200.
    SYNTH_AMPLITUDE = 55

    # Hệ số khuếch đại tuyến tính, có giới hạn đỉnh chống tràn mẫu.
    SPEECH_GAIN = 4.0

    # Trị tuyệt đối đỉnh tối đa của mẫu PCM 16-bit, không quá 32767.
    SPEECH_PEAK = 32700

    # Tần số lấy mẫu WAV đầu ra, Hz; dữ liệu được xuất stereo.
    SPEECH_RATE = 48000

    # Số câu đọc tối đa xếp hàng chờ.
    QUEUE_SIZE = 16

    # Số giây tối đa cho một lần tổng hợp giọng nói.
    SYNTH_TIMEOUT = 15

    # Số giây tối đa cho một lần phát WAV.
    PLAY_TIMEOUT = 60

    # Số giây đợi tiến trình âm thanh thoát sau terminate.
    STOP_TIMEOUT = 1


    # Các chân I2S của MAX98357A; thay đổi cần export overlay, cài vào boot và reboot Pi.
    I2S_BCLK_BCM = 18  # Xung bit của loa, số GPIO BCM.
    I2S_LRC_BCM = 19  # Xung chọn kênh trái/phải, số GPIO BCM.
    I2S_DIN_BCM = 21  # Dữ liệu từ Pi tới loa, số GPIO BCM.
    I2S_PIN_FUNCTION = 4  # Mã pinctrl ALT0 cho bộ I2S của Pi 3B+.


class lcd:
    """LCD HD44780/PCF8574: kích thước, địa chỉ và thời gian chờ tính bằng giây."""

    # Số ký tự trên một dòng LCD.
    WIDTH = 16

    # Số dòng của LCD đang dùng.
    ROWS = 4

    # Địa chỉ DDRAM đầu từng dòng; phụ thuộc loại LCD 16x4.
    ROW_ADDRESSES = (0x00, 0x40, 0x10, 0x50)

    # Địa chỉ PCF8574; None tự dò và yêu cầu đúng một LCD.
    ADDRESS = None  # None: tự dò, chỉ chấp nhận đúng một địa chỉ PCF8574.

    # Các địa chỉ PCF8574 được phép dò trên bus.
    ADDRESSES = (*range(0x20, 0x28), *range(0x38, 0x40))

    # Khoảng trống nối cuối với đầu khi tạo dòng chữ cuộn.
    SCROLL_PADDING = '   '

    # Số giây tối đa đợi khóa bus khi mở LCD.
    LOCK_TIMEOUT = 1

    # Nhịp thử lấy khóa bus, giây.
    LOCK_POLL_SECONDS = 0.01

    # Chờ LCD ổn định lúc cấp nguồn, giây.
    POWER_ON_SECONDS = 0.05

    # Các khoảng chờ giữa nibble khởi tạo HD44780, giây.
    INIT_DELAYS = (0.005, 0.001, 0.001)

    # Thời gian chờ sau một nibble 4-bit, giây.
    NIBBLE_SECONDS = 0.0001

    # Chờ sau lệnh xóa/về đầu màn hình, giây.
    CLEAR_SECONDS = 0.002

    # Giữ sự kiện trên LCD tối thiểu từng này giây và đến khi loa/servo xong.
    EVENT_HOLD_SECONDS = 3

    # Nhịp đợi sự kiện LCD mới, giây.
    QUEUE_POLL_SECONDS = 0.05


    # Chân I2C LCD là số GPIO BCM; sửa xong phải export và biên dịch lại thư viện C.
    SDA_BCM = 16  # GPIO dữ liệu I2C, tương ứng chân vật lý 36.
    SCL_BCM = 20  # GPIO xung I2C, tương ứng chân vật lý 38.
    HALF_CYCLE_NS = 5000  # Thời gian nửa chu kỳ I2C, nanosecond.
    CLOCK_STRETCH_NS = 50000000  # Timeout slave giữ SCL thấp, nanosecond (50 ms).


class ui:
    """Cấu hình giao diện được web server xuất thành /config.js, không có bí mật."""

    # Chu kỳ trình duyệt cập nhật trạng thái, đơn vị millisecond.
    REFRESH_MS = 2000

    # Locale dùng định dạng ngày/giờ và tiền trên giao diện.
    LOCALE = 'vi-VN'


# Từ đây là mã hỗ trợ xuất cấu hình; chỉ cần sửa các nhóm tham số bên trên.
def public_config():
    """Chỉ xuất tham số hiển thị cho /config.js; không xuất tài khoản/đường dẫn."""
    return dict(refreshMs=ui.REFRESH_MS, locale=ui.LOCALE,
                distanceMaxAge=parking.DISTANCE_MAX_AGE_SECONDS,
                rawTextMaxLength=ocr.RAW_TEXT_MAX_LENGTH,
                defaults=dict(parking.DEFAULT_SETTINGS),
                settingLimits=dict(parking.SETTING_LIMITS),
                plateMaxLength=parking.PLATE_MAX_LENGTH,
                ownerMaxLength=parking.OWNER_MAX_LENGTH,
                uidMaxLength=parking.UID_INPUT_MAX_LENGTH,
                historyLimit=parking.HISTORY_LIMIT)


def export_native(directory=None):
    """Sinh header C và nguồn DTS từ tham số ở trên; không mở GPIO hay sửa boot.

    File được sinh chỉ phục vụ biên dịch, không phải nơi chỉnh cấu hình.
    directory dùng cho kiểm thử bằng thư mục tạm; mặc định là ngoai_vi/native.
    """
    target = paths.NATIVE_DIR if directory is None else Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    header = f'''/* GENERATED from config/settings.py; do not edit this file. */
#ifndef PARKING_NATIVE_CONFIG_H
#define PARKING_NATIVE_CONFIG_H
#define LCD_GPIO_CHIP "/dev/gpiochip{peripherals.GPIO_CHIP}"
#define LCD_SDA_BCM {lcd.SDA_BCM}
#define LCD_SCL_BCM {lcd.SCL_BCM}
#define LCD_HALF_CYCLE_NS {lcd.HALF_CYCLE_NS}ULL
#define LCD_CLOCK_STRETCH_NS {lcd.CLOCK_STRETCH_NS}ULL
#endif
'''
    pins = f'{audio.I2S_BCLK_BCM} {audio.I2S_LRC_BCM} {audio.I2S_DIN_BCM}'
    # Cấu trúc sound-dai cố định theo Pi; chỉ các tham số pinctrl được thay thế.
    overlay = """/dts-v1/;
/plugin/;

/ {
    compatible = "brcm,bcm2835";
    fragment@0 {
        target = <&i2s_clk_producer>;
        __overlay__ {
            status = "okay";
            pinctrl-names = "default";
            pinctrl-0 = <&parking_i2s_pins>;
        };
    };
    fragment@1 {
        target = <&gpio>;
        __overlay__ {
            parking_i2s_pins: parking_i2s_pins {
                brcm,pins = <@PINS@>;
                brcm,function = <@FUNCTION@>;
            };
        };
    };
    fragment@2 {
        target-path = "/";
        __overlay__ {
            parking_amp: parking-max98357a {
                compatible = "maxim,max98357a";
                #sound-dai-cells = <0>;
                status = "okay";
            };
        };
    };
    fragment@3 {
        target = <&sound>;
        __overlay__ {
            compatible = "simple-audio-card";
            simple-audio-card,format = "i2s";
            simple-audio-card,name = "MAX98357A";
            status = "okay";
            simple-audio-card,cpu { sound-dai = <&i2s_clk_producer>; };
            simple-audio-card,codec { sound-dai = <&parking_amp>; };
        };
    };
};
"""
    overlay = '/* GENERATED from config/settings.py; do not edit this file. */\n' + overlay
    overlay = overlay.replace('@PINS@', pins).replace('@FUNCTION@', str(audio.I2S_PIN_FUNCTION))
    outputs = {'parking-config.h': header, 'parking-max98357a-overlay.dts': overlay}
    for name, content in outputs.items():
        (target / name).write_text(content)
    return tuple(target / name for name in outputs)


def main():
    """Chỉ sinh file biên dịch khi người dùng truyền rõ --export-native."""
    import argparse
    parser = argparse.ArgumentParser(description='Export native LCD/I2S build files from settings.py')
    parser.add_argument('--export-native', action='store_true', help='Generate C header and DTS; does not access hardware')
    args = parser.parse_args()
    if args.export_native:
        for path in export_native():
            print(path)
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
