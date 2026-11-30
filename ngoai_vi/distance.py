"""HC-SR04: BCM24 TRIG, BCM23 ECHO through a 3.3 V level converter."""
from config.settings import peripherals as config
import threading
import time


class DistanceSensor:
    TRIG = config.DISTANCE_TRIG
    ECHO = config.DISTANCE_ECHO
    TIMEOUT = config.DISTANCE_TIMEOUT

    def __init__(self):
        """Giữ TRIG và bắt cạnh ECHO; thu hồi tài nguyên nếu khởi tạo dở dang."""
        import lgpio
        self.gpio = lgpio
        self.chip = None
        self.callback = None
        self.trigger_claimed = False
        self.lock = threading.Lock()
        self.read_lock = threading.Lock()
        self.done = threading.Event()
        self.armed = False
        self.rise = None
        self.width_ns = None
        try:
            self.chip = lgpio.gpiochip_open(config.GPIO_CHIP)
            lgpio.gpio_claim_output(self.chip, self.TRIG, 0)
            self.trigger_claimed = True
            lgpio.gpio_claim_alert(self.chip, self.ECHO, lgpio.BOTH_EDGES,
                                  lFlags=lgpio.SET_PULL_DOWN)
            self.callback = lgpio.callback(self.chip, self.ECHO,
                                          lgpio.BOTH_EDGES, self._edge)
        except BaseException:
            self.close()
            raise

    def _edge(self, chip, gpio, level, tick):
        """Callback cạnh GPIO: chỉ ghi tick và đánh thức read, không xử lý chậm ở đây."""
        with self.lock:
            if not self.armed or gpio != self.ECHO:
                return
            if level == 1:
                self.rise = tick
            elif level == 0 and self.rise is not None:
                self.width_ns = tick - self.rise
                self.armed = False
                self.done.set()

    def read(self, stop):
        """Phát TRIG, đợi cặp cạnh ECHO rồi đổi thời gian đi-về thành cm."""
        with self.read_lock:
            if self.chip is None:
                raise RuntimeError('Cảm biến đã đóng')
            if stop.is_set():
                raise InterruptedError('Đã dừng đo khoảng cách')
            if self.gpio.gpio_read(self.chip, self.ECHO):
                raise TimeoutError('ECHO đang kẹt mức cao')
            with self.lock:
                self.done.clear()
                self.rise, self.width_ns, self.armed = None, None, True
            try:
                try:
                    self.gpio.gpio_write(self.chip, self.TRIG, 1)
                    # HC-SR04 requires at least 10 us; Linux may sleep longer.
                    time.sleep(config.DISTANCE_TRIGGER_SECONDS)
                finally:
                    self.gpio.gpio_write(self.chip, self.TRIG, 0)
                deadline = time.monotonic() + self.TIMEOUT
                while not self.done.wait(config.DISTANCE_WAIT_SECONDS):
                    if stop.is_set():
                        raise InterruptedError('Đã dừng đo khoảng cách')
                    if time.monotonic() >= deadline:
                        raise TimeoutError('Không có tín hiệu ECHO')
                if self.chip is None or stop.is_set():
                    raise InterruptedError('Đã dừng đo khoảng cách')
                with self.lock:
                    width = self.width_ns
                if width is None:
                    raise TimeoutError('Không có tín hiệu ECHO')
                # Tick lgpio là nanosecond; chia đôi vì sóng đi tới vật rồi quay lại.
                cm = width * config.SOUND_SPEED_CM_PER_SECOND / 2_000_000_000
                if not config.DISTANCE_MIN_CM <= cm <= config.DISTANCE_MAX_CM:
                    raise ValueError(f'Ngoài dải đo {config.DISTANCE_MIN_CM}–{config.DISTANCE_MAX_CM} cm')
                return cm
            finally:
                with self.lock:
                    self.armed = False

    def close(self):
        """Hủy callback, đánh thức read đang chờ và trả GPIO; gọi lại vẫn an toàn."""
        with self.lock:
            self.armed = False
            self.done.set()
        try:
            if self.callback is not None:
                self.callback.cancel()
                self.callback = None
        finally:
            if self.chip is not None:
                chip, self.chip = self.chip, None
                try:
                    if self.trigger_claimed:
                        self.gpio.gpio_write(chip, self.TRIG, 0)
                finally:
                    self.gpio.gpiochip_close(chip)
