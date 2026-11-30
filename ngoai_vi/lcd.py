"""Optional HD44780 16x4 / PCF8574 backpack; software I2C BCM20/16.

Enable only after verifying 3.3V-safe SDA/SCL (level shifter for 5V pullups).
Common backpack mapping: P0 RS, P1 RW, P2 E, P3 backlight, P4..7 D4..7.
"""
from config.settings import lcd as config, system
from concurrent.futures import Future
import logging
import queue
import threading
import time
import unicodedata


def ascii_text(value):
    """Bỏ dấu tiếng Việt và ký tự điều khiển để LCD ROM ASCII hiển thị được."""
    value = str(value).replace('đ', 'd').replace('Đ', 'D')
    value = unicodedata.normalize('NFD', value)
    return ' '.join(''.join(c for c in value if not unicodedata.combining(c))
                    .encode('ascii', 'replace').decode().split())


def event_lines(event):
    """Chuyển kết quả lượt xe thành bốn dòng; không hiện tiền cho lượt vào."""
    if not event.get('ok'):
        return ('THE BI TU CHOI', ascii_text(event.get('message', '')),
                'Kiem tra tren web', '')
    exiting = event['action'] == 'exit'
    return ('XE RA' if exiting else 'XE VAO',
            ('Ten: ' + ascii_text(event['owner'])) if event.get('owner')
            else 'The: ' + ascii_text(event.get('uid', '')),
            ascii_text(event['plate']) if event['plate']=='Chưa nhận diện' else 'Bien: ' + ascii_text(event['plate']),
            ('Tien: ' + format(event['fee'], ',').replace(',', '.') + ' VND')
            if exiting else 'Chua thu tien')


def frame(lines, offset=0):
    """Scroll long names/plates/amounts without discarding their suffixes."""
    result = []
    for line in lines:
        if len(line) > config.WIDTH:
            padded = line + config.SCROLL_PADDING
            start = offset % len(padded)
            line = (padded + padded)[start:start+config.WIDTH]
        result.append(line[:config.WIDTH].ljust(config.WIDTH))
    return tuple(result)


class LCD16x4:
    def __init__(self, address=config.ADDRESS):
        # Lazy imports: disabled LCD and simulation never access these GPIOs.
        """Dò đúng PCF8574 rồi khởi tạo HD44780 theo chuỗi 4-bit; lỗi sẽ trả bus."""
        from ngoai_vi.lcd_bus import NativeI2C
        self.bus = NativeI2C()
        self.locked = False
        try:
            deadline = time.monotonic() + config.LOCK_TIMEOUT
            while not self.bus.try_lock():
                if time.monotonic() > deadline:
                    raise TimeoutError('LCD I2C lock')
                time.sleep(config.LOCK_POLL_SECONDS)
            self.locked = True
            addresses = self.bus.scan()
            candidates = [a for a in addresses if a in config.ADDRESSES]
            if address is None:
                if len(candidates) != 1:
                    raise RuntimeError('LCD: expected one PCF8574 address, found ' +
                                       repr([hex(a) for a in candidates]))
                address = candidates[0]
            if address not in addresses:
                raise RuntimeError('LCD not responding at ' + hex(address))
            self.address = address
            time.sleep(config.POWER_ON_SECONDS)
            for delay in config.INIT_DELAYS:
                self.nibble(0x30)
                time.sleep(delay)
            self.nibble(0x20)
            for value in (0x28, 0x08, 0x01, 0x06, 0x0c):
                self.byte(value)
            self.previous = None
        except BaseException:
            self.close()
            raise

    def nibble(self, value):
        """Gửi 4 bit và xung Enable; bật đèn nền, giữ RW ở chế độ ghi."""
        value |= 0x08  # backlight; RW stays low
        self.bus.writeto(self.address, bytes((value, value | 0x04, value)))
        time.sleep(config.NIBBLE_SECONDS)

    def byte(self, value, data=False):
        """Gửi nibble cao trước; lệnh clear/home cần thời gian chờ dài hơn."""
        rs = 1 if data else 0
        self.nibble((value & 0xf0) | rs)
        self.nibble(((value << 4) & 0xf0) | rs)
        if not data and value in (1, 2):
            time.sleep(config.CLEAR_SECONDS)

    @staticmethod
    def port_bytes(value, data=False):
        """Đóng gói một byte thành sáu mức cổng để gửi gộp trong một lần I2C."""
        rs = 0x01 if data else 0
        high = (value & 0xf0) | 0x08 | rs
        low = ((value << 4) & 0xf0) | 0x08 | rs
        return bytes((high, high | 0x04, high, low, low | 0x04, low))

    def write_data(self, text):
        """Gộp ký tự thành một payload để giảm số syscall GPIO."""
        payload = b''.join(self.port_bytes(ord(char), True) for char in text)
        if payload:
            self.bus.writeto(self.address, payload)

    def show(self, lines):
        """Ẩn màn hình khi nạp frame; chỉ ghi dòng thay đổi và cache khi truyền thành công."""
        lines = tuple(lines)
        if len(lines) != config.ROWS or any(len(line) != config.WIDTH for line in lines):
            raise ValueError(f'LCD frame must contain {config.ROWS} rows of {config.WIDTH} characters')
        if self.previous == lines:
            return
        # Hide characters, load all four rows, then reveal the complete frame.
        # Backlight stays on. Cache only a successfully transmitted full frame.
        payload = bytearray(self.port_bytes(0x08))
        for row, (address, line) in enumerate(zip(config.ROW_ADDRESSES, lines)):
            if self.previous is not None and self.previous[row] == line:
                continue
            payload.extend(self.port_bytes(0x80 | address))
            for char in line:
                payload.extend(self.port_bytes(ord(char), True))
        payload.extend(self.port_bytes(0x0c))
        self.bus.writeto(self.address, payload)
        self.previous = lines

    def close(self):
        """Nhả khóa trước khi đóng native handle để không giữ bus sau lỗi."""
        try:
            if self.locked:
                self.bus.unlock()
                self.locked = False
        finally:
            self.bus.deinit()


class ParkingLCD:
    """Latest-event display with confirmation after the complete first frame."""
    def __init__(self, address=config.ADDRESS, factory=None):
        """Chỉ giữ sự kiện mới nhất; khởi tạo màn hình thật diễn ra ở worker."""
        self.factory = factory or (lambda: LCD16x4(address))
        self.events = queue.Queue(maxsize=1)

        self.distance_lock = threading.Lock()
        self.distance_enabled = False
        self.distance_cm = None

    def set_distance(self, cm, status=''):
        """Chia sẻ số đo với worker LCD dưới khóa riêng."""
        with self.distance_lock:
            self.distance_enabled = True
            self.distance_cm = cm

    def idle_lines(self):
        """Sinh màn hình chờ; không thay thế màn hình giao dịch đang được giữ."""
        with self.distance_lock:
            if not self.distance_enabled:
                return ('BAI DO XE', 'Moi quet the', '', '')
            cm = self.distance_cm
        return ('BAI DO XE', 'Moi quet the',
                'Khoang: ' + (f'{cm:.1f} cm' if cm is not None else '-- cm'),
                'HC-SR04' if cm is not None else 'Khong co so do')

    def submit(self, event, hold_until=None):
        """Thay sự kiện cũ chưa hiển thị; Future chỉ xong sau khi frame thật đã gửi."""
        completion = Future()
        try:
            _, _, previous, _ = self.events.get_nowait()
            previous.cancel()
        except queue.Empty:
            pass
        self.events.put_nowait((time.monotonic(), dict(event), completion, hold_until))
        return completion

    def run(self, stop):
        """Giữ frame giao dịch đến khi hết thời gian và chuỗi loa/servo đã hoàn tất."""
        display = None
        lines = ('BAI DO XE', 'Moi quet the', '', '')
        started = time.monotonic()
        expires = 0
        pending = False
        completion = None
        hold_until = None
        event_active = False
        try:
            while not stop.is_set():
                try:
                    _, event, completion, hold_until = self.events.get(timeout=config.QUEUE_POLL_SECONDS)
                    if completion.cancelled():
                        continue
                    lines = event_lines(event)
                    started = time.monotonic()
                    expires = 0
                    pending = True
                    event_active = True
                except queue.Empty:
                    pass
                now = time.monotonic()
                if (expires and now >= expires and
                        (hold_until is None or hold_until.done())):
                    event_active = False
                    expires = 0
                    hold_until = None
                if not event_active:
                    lines = self.idle_lines()
                try:
                    if display is None:
                        display = self.factory()
                    display.show(frame(lines))
                    if pending:
                        # Keep the frame for at least three seconds and until outputs finish.
                        started = time.monotonic()
                        expires = started + config.EVENT_HOLD_SECONDS
                        pending = False
                        if completion is not None and not completion.done():
                            completion.set_result(None)
                except Exception as exc:
                    if completion is not None and not completion.done():
                        completion.set_exception(exc)
                    logging.exception('LCD: retry in %s seconds; parking remains available', system.DEVICE_RETRY_SECONDS)
                    if display is not None:
                        try:
                            display.close()
                        except Exception:
                            logging.exception('Release LCD')
                        display = None
                    stop.wait(system.DEVICE_RETRY_SECONDS)
                    continue
        finally:
            if completion is not None and not completion.done():
                completion.set_exception(RuntimeError('LCD worker stopped'))
            while not self.events.empty():
                try:
                    self.events.get_nowait()[2].cancel()
                except queue.Empty:
                    break
            if display is not None:
                try:
                    display.close()
                except Exception:
                    logging.exception('Release LCD')
