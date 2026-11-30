"""RC522 software SPI, continuous-rotation gate servo and shared live camera adapters."""
from config.settings import camera as config, peripherals
import shutil
import subprocess
import time
import uuid
import selectors
import tempfile
import threading
import logging


class CardLatch:
    """One scan until card has been absent for a full second."""
    def __init__(self):
        """Theo dõi thẻ đang giữ và thời điểm bắt đầu vắng thẻ."""
        self.held = None
        self.absent_since = None

    def update(self, uid, now=None):
        """Chỉ phát UID một lần; mở chốt sau khoảng vắng thẻ liên tục đã cấu hình."""
        now = time.monotonic() if now is None else now
        if uid is None:
            if self.absent_since is None:
                self.absent_since = now
            if now-self.absent_since >= peripherals.CARD_ABSENT_SECONDS:
                self.held = None
            return None
        self.absent_since = None
        if self.held is not None:
            return None
        self.held = uid
        return uid


class NFC:
    """RC522 UID reader on the existing software-SPI wiring."""
    def __init__(self):
        """Nạp driver RC522 khi thật sự cần phần cứng."""
        from ngoai_vi.rc522 import RC522
        self.device = RC522()
        self.version = self.device.version

    def read(self):
        """Đọc UID không sửa nội dung lưu trên thẻ."""
        return self.device.read()

    def close(self):
        """Giải phóng chân SPI và reset đã được driver RC522 giữ."""
        self.device.close()



class GateServo:
    """Timed movement for a continuous-rotation servo on BCM27.

    Pulse widths set speed/direction, not an absolute shaft angle.
    Tune the two durations on the installed gate; no position feedback exists.
    """
    PIN = peripherals.SERVO_PIN
    STOP_US = peripherals.SERVO_STOP_US
    OPEN_US = peripherals.SERVO_OPEN_US
    CLOSE_US = peripherals.SERVO_CLOSE_US
    OPEN_SECONDS = peripherals.SERVO_OPEN_SECONDS
    CLOSE_SECONDS = peripherals.SERVO_CLOSE_SECONDS
    STOP_SECONDS = peripherals.SERVO_STOP_SECONDS

    def __init__(self):
        """Giữ GPIO servo ở mức thấp; khởi tạo không phát lệnh quay."""
        import lgpio
        self.gpio = lgpio
        self.chip = lgpio.gpiochip_open(peripherals.GPIO_CHIP)
        self.opened = None
        self._pwm_active = False
        try:
            lgpio.gpio_claim_output(self.chip, self.PIN, 0)
        except Exception:
            lgpio.gpiochip_close(self.chip)
            self.chip = None
            raise

    def set_open(self, opened):
        """Quay servo 360 độ theo thời gian; luôn về trung tính và tắt PWM khi kết thúc."""
        if self.chip is None:
            raise RuntimeError('Servo đã được giải phóng')
        opened = bool(opened)
        if self.opened == opened:
            return
        pulse = self.OPEN_US if opened else self.CLOSE_US
        duration = self.OPEN_SECONDS if opened else self.CLOSE_SECONDS
        self._pwm_active = True
        try:
            self.gpio.tx_servo(self.chip, self.PIN, pulse, servo_frequency=peripherals.SERVO_FREQUENCY)
            time.sleep(duration)
        finally:
            # Never leave a rotation command active, including on an error.
            try:
                self.gpio.tx_servo(self.chip, self.PIN, self.STOP_US,
                                   servo_frequency=peripherals.SERVO_FREQUENCY)
                time.sleep(self.STOP_SECONDS)
            finally:
                self._stop_pwm()
        self.opened = opened

    def _stop_pwm(self):
        """Tắt PWM một lần; tránh phát lệnh thừa khi đóng driver nhiều lần."""
        if self._pwm_active:
            self.gpio.tx_servo(self.chip, self.PIN, 0)
            self._pwm_active = False

    def close(self):
        """Dừng xung trước khi trả quyền sở hữu GPIO, kể cả sau lỗi quay."""
        if self.chip is None:
            return
        chip = self.chip
        try:
            self._stop_pwm()
        finally:
            self.chip = None
            self._pwm_active = False
            self.gpio.gpiochip_close(chip)


class JPEGFrames:
    """Split concatenated MJPEG even when pipe reads split JPEG markers."""
    def __init__(self):
        """Giữ các byte chưa đủ một JPEG giữa các lần đọc pipe."""
        self.buffer=bytearray()

    def feed(self, chunk):
        """Tách marker JPEG qua ranh giới chunk và chặn buffer tăng vô hạn."""
        self.buffer.extend(chunk)
        frames=[]
        while True:
            start=self.buffer.find(b'\xff\xd8')
            if start<0:
                self.buffer[:]=self.buffer[-1:]
                break
            if start:
                del self.buffer[:start]
            end=self.buffer.find(b'\xff\xd9',2)
            if end<0:
                if len(self.buffer)>config.MAX_JPEG_BUFFER_BYTES:
                    self.buffer.clear()
                break
            frames.append(bytes(self.buffer[:end+2]))
            del self.buffer[:end+2]
        return frames


class Camera:
    def __init__(self, photo_dir, framerate=config.FPS, quality=config.JPEG_QUALITY):
        """Tạo bộ đệm frame mới nhất dùng chung, chưa khởi động tiến trình camera."""
        self.framerate, self.quality = framerate, quality
        self.photo_dir = photo_dir
        self.condition=threading.Condition()
        self.latest=None
        self.sequence=0
        self.frame_at=0

    @property
    def ready(self):
        """Chỉ báo sẵn sàng nếu frame gần nhất chưa quá thời hạn cho phép."""
        with self.condition:
            return self.latest is not None and time.monotonic()-self.frame_at<config.FRAME_MAX_AGE_SECONDS

    def publish(self, data):
        """Đánh số frame và đánh thức tất cả client đang đợi ảnh mới."""
        with self.condition:
            self.latest=data
            self.sequence+=1
            self.frame_at=time.monotonic()
            self.condition.notify_all()

    def invalidate(self):
        """Loại frame cũ ngay khi camera mất kết nối; đánh thức client để kiểm tra lại."""
        with self.condition:
            self.latest=None
            self.frame_at=0
            self.condition.notify_all()

    def frame(self, after=None, timeout=config.FRAME_TIMEOUT):
        """Đợi frame mới hơn sequence yêu cầu bằng Condition, không busy-wait CPU."""
        deadline=time.monotonic()+timeout
        with self.condition:
            while True:
                if self.latest is not None and time.monotonic()-self.frame_at<config.FRAME_MAX_AGE_SECONDS and self.sequence!=after:
                    return self.sequence,self.latest
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    raise RuntimeError('Camera chưa có hình mới. Kiểm tra trạng thái camera.')
                self.condition.wait(remaining)

    def run(self, stop, status):
        """Quản lý một tiến trình MJPEG; thử lại sau lỗi và luôn terminate/kill rồi reap."""
        command=next((path for name in config.COMMANDS if (path := shutil.which(name))), None)
        if not command:
            status(camera='Không tìm thấy rpicam-vid / libcamera-vid')
            return
        while not stop.is_set():
            self.invalidate()
            status(camera='Đang mở camera…')
            process=None
            try:
                with tempfile.TemporaryFile() as errors:
                    process=subprocess.Popen([command,'--nopreview','--timeout','0','--codec','mjpeg',
                        '--width',str(config.WIDTH),'--height',str(config.HEIGHT),'--framerate',str(self.framerate),'--quality',str(self.quality),
                        '--flush','--output','-'],stdout=subprocess.PIPE,stderr=errors)
                    try:
                        with selectors.DefaultSelector() as selector:
                            selector.register(process.stdout,selectors.EVENT_READ)
                            parser=JPEGFrames()
                            last_frame=time.monotonic()
                            first=True
                            while not stop.is_set():
                                for key,_ in selector.select(config.SELECT_TIMEOUT):
                                    chunk=key.fileobj.read1(config.READ_CHUNK_BYTES)
                                    if not chunk:
                                        errors.seek(0)
                                        raise RuntimeError(errors.read()[-1600:].decode(errors='replace'))
                                    for frame in parser.feed(chunk):
                                        self.publish(frame)
                                        last_frame=time.monotonic()
                                        if first:
                                            status(camera='Hoạt động · Trực tiếp')
                                            first=False
                                if time.monotonic()-last_frame>config.STALL_TIMEOUT:
                                    raise RuntimeError(f'Không nhận được khung hình trong {config.STALL_TIMEOUT:g} giây')
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            try:
                                process.wait(timeout=config.STOP_TIMEOUT)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                process.wait()
                        process.stdout.close()
            except Exception:
                logging.exception('Camera stream')
                status(camera='Camera mất kết nối; đang thử lại…')
            finally:
                self.invalidate()
            stop.wait(config.RETRY_SECONDS)

    def capture(self, fresh=False):
        """Lưu ảnh tên UUID; fresh=True buộc lấy frame xuất hiện sau thời điểm yêu cầu."""
        with self.condition:
            after = self.sequence if fresh else None
        _,data=self.frame(after=after, timeout=config.FRAME_TIMEOUT)
        name = uuid.uuid4().hex+'.jpg'
        (self.photo_dir/name).write_bytes(data)
        return name
