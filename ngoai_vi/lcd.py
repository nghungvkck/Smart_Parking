"""Optional HD44780 16x4 / PCF8574 backpack; software I2C BCM20/16.

Enable only after verifying 3.3V-safe SDA/SCL (level shifter for 5V pullups).
Common backpack mapping: P0 RS, P1 RW, P2 E, P3 backlight, P4..7 D4..7.
"""
from concurrent.futures import Future
import logging
import queue
import threading
import time
import unicodedata


def ascii_text(value):
    value = str(value).replace('đ', 'd').replace('Đ', 'D')
    value = unicodedata.normalize('NFD', value)
    return ' '.join(''.join(c for c in value if not unicodedata.combining(c))
                    .encode('ascii', 'replace').decode().split())


def event_lines(event):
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
        if len(line) > 16:
            padded = line + '   '
            start = offset % len(padded)
            line = (padded + padded)[start:start+16]
        result.append(line[:16].ljust(16))
    return tuple(result)


class LCD16x4:
    def __init__(self, address=None):
        # Lazy imports: disabled LCD and simulation never access these GPIOs.
        from ngoai_vi.lcd_bus import NativeI2C
        self.bus = NativeI2C()
        self.locked = False
        try:
            deadline = time.monotonic() + 1
            while not self.bus.try_lock():
                if time.monotonic() > deadline:
                    raise TimeoutError('LCD I2C lock')
                time.sleep(.01)
            self.locked = True
            addresses = self.bus.scan()
            candidates = [a for a in addresses if 0x20 <= a <= 0x27 or 0x38 <= a <= 0x3f]
            if address is None:
                if len(candidates) != 1:
                    raise RuntimeError('LCD: expected one PCF8574 address, found ' +
                                       repr([hex(a) for a in candidates]))
                address = candidates[0]
            if address not in addresses:
                raise RuntimeError('LCD not responding at ' + hex(address))
            self.address = address
            time.sleep(.05)
            for delay in (.005, .001, .001):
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
        value |= 0x08  # backlight; RW stays low
        self.bus.writeto(self.address, bytes((value, value | 0x04, value)))
        time.sleep(.0001)

    def byte(self, value, data=False):
        rs = 1 if data else 0
        self.nibble((value & 0xf0) | rs)
        self.nibble(((value << 4) & 0xf0) | rs)
        if not data and value in (1, 2):
            time.sleep(.002)

    @staticmethod
    def port_bytes(value, data=False):
        rs = 0x01 if data else 0
        high = (value & 0xf0) | 0x08 | rs
        low = ((value << 4) & 0xf0) | 0x08 | rs
        return bytes((high, high | 0x04, high, low, low | 0x04, low))

    def write_data(self, text):
        payload = b''.join(self.port_bytes(ord(char), True) for char in text)
        if payload:
            self.bus.writeto(self.address, payload)

    def show(self, lines):
        lines = tuple(lines)
        if len(lines) != 4 or any(len(line) != 16 for line in lines):
            raise ValueError('LCD frame must contain four rows of sixteen characters')
        if self.previous == lines:
            return
        # Hide characters, load all four rows, then reveal the complete frame.
        # Backlight stays on. Cache only a successfully transmitted full frame.
        payload = bytearray(self.port_bytes(0x08))
        for row, (address, line) in enumerate(zip((0x00, 0x40, 0x10, 0x50), lines)):
            if self.previous is not None and self.previous[row] == line:
                continue
            payload.extend(self.port_bytes(0x80 | address))
            for char in line:
                payload.extend(self.port_bytes(ord(char), True))
        payload.extend(self.port_bytes(0x0c))
        self.bus.writeto(self.address, payload)
        self.previous = lines

    def close(self):
        try:
            if self.locked:
                self.bus.unlock()
                self.locked = False
        finally:
            self.bus.deinit()


class ParkingLCD:
    """Latest-event display with confirmation after the complete first frame."""
    def __init__(self, address=None, factory=None):
        self.factory = factory or (lambda: LCD16x4(address))
        self.events = queue.Queue(maxsize=1)

        self.distance_lock = threading.Lock()
        self.distance_enabled = False
        self.distance_cm = None

    def set_distance(self, cm, status=''):
        with self.distance_lock:
            self.distance_enabled = True
            self.distance_cm = cm

    def idle_lines(self):
        with self.distance_lock:
            if not self.distance_enabled:
                return ('BAI DO XE', 'Moi quet the', '', '')
            cm = self.distance_cm
        return ('BAI DO XE', 'Moi quet the',
                'Khoang: ' + (f'{cm:.1f} cm' if cm is not None else '-- cm'),
                'HC-SR04' if cm is not None else 'Khong co so do')

    def submit(self, event, hold_until=None):
        completion = Future()
        try:
            _, _, previous, _ = self.events.get_nowait()
            previous.cancel()
        except queue.Empty:
            pass
        self.events.put_nowait((time.monotonic(), dict(event), completion, hold_until))
        return completion

    def run(self, stop):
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
                    _, event, completion, hold_until = self.events.get(timeout=.05)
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
                        expires = started + 3
                        pending = False
                        if completion is not None and not completion.done():
                            completion.set_result(None)
                except Exception as exc:
                    if completion is not None and not completion.done():
                        completion.set_exception(exc)
                    logging.exception('LCD: retry in 5 seconds; parking remains available')
                    if display is not None:
                        try:
                            display.close()
                        except Exception:
                            logging.exception('Release LCD')
                        display = None
                    stop.wait(5)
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
