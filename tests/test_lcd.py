from concurrent.futures import Future
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from logic.core import Ledger
from ngoai_vi.lcd import ParkingLCD, LCD16x4, ascii_text, event_lines, frame
from logic.service import Parking


class LCDTests(unittest.TestCase):
    def test_vietnamese_and_control_characters(self):
        self.assertEqual(ascii_text('Đặng\nThị Ánh'), 'Dang Thi Anh')

    def test_committed_entry_and_exit_display_owner_and_exact_fee(self):
        with tempfile.TemporaryDirectory() as folder:
            ledger = Ledger(Path(folder)/'db')
            ledger.register('AABBCCDD', '59A-123.45', 'Đặng Văn An')
            entry = ledger.scan('AABBCCDD', now=100)
            entry['ok'] = True
            self.assertEqual(event_lines(entry),
                ('XE VAO', 'Ten: Dang Van An', 'Bien: 59A-123.45', 'Chua thu tien'))
            exit = ledger.scan('AABBCCDD', now=121)
            exit['ok'] = True
            self.assertEqual(event_lines(exit)[3], 'Tien: 15.000 VND')
            self.assertEqual(event_lines(exit)[0], 'XE RA')

    def test_long_name_scroll_and_row_padding(self):
        text = 'Nguyen Thi Minh Anh Phuong'
        seen = ''.join(frame((text, '', '', ''), n)[0] for n in range(len(text)))
        self.assertIn('Phuong', seen)
        self.assertTrue(all(len(row) == 16 for row in frame((text, '', '', ''))))

    def test_queue_keeps_latest_scan(self):
        lcd = ParkingLCD()
        lcd.submit({'ok': False, 'message': 'first'})
        lcd.submit({'ok': False, 'message': 'latest'})
        self.assertEqual(lcd.events.get_nowait()[1]['message'], 'latest')
        self.assertTrue(lcd.events.empty())

    def test_worker_releases_display_on_stop(self):
        stop = threading.Event()
        display = Mock()
        display.show.side_effect = lambda lines: stop.set()
        lcd = ParkingLCD(factory=lambda: display)
        lcd.submit(dict(ok=True, action='exit', owner='An', plate='TEST', fee=5000))
        lcd.run(stop)
        self.assertEqual(display.show.call_args.args[0][3].strip(), 'Tien: 5.000 VND')
        display.close.assert_called_once()

    def test_display_error_does_not_escape_worker(self):
        stop = threading.Event()
        display = Mock()
        def fail(lines):
            stop.set()
            raise OSError('unplugged')
        display.show.side_effect = fail
        with self.assertLogs(level='ERROR'):
            ParkingLCD(factory=lambda: display).run(stop)
        display.close.assert_called_once()

    def test_display_failure_cannot_rollback_vehicle_transaction(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ledger = Ledger(root/'db')
            ledger.register('AABBCCDD', 'TEST', 'An')
            lcd = Mock()
            lcd.submit.side_effect = OSError('queue failure')
            parking = Parking(ledger, root, lcd=lcd)
            with self.assertLogs(level='ERROR'):
                result = parking.scan('AABBCCDD', simulated=True,plate='59A1-12345')
            self.assertTrue(result['ok'])
            self.assertEqual(ledger.snapshot()['occupied'], 1)

    def test_simulation_ignores_hardware_display(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ledger = Ledger(root/'db')
            ledger.register('AABBCCDD', 'TEST', 'An')
            lcd = Mock()
            parking = Parking(ledger, root, simulate=True, lcd=lcd)
            parking.scan('AABBCCDD', simulated=True,plate='59A1-12345')
            lcd.submit.assert_not_called()

    def test_frame_is_loaded_hidden_then_revealed_in_one_transfer(self):
        display = LCD16x4.__new__(LCD16x4)
        display.previous = None
        display.bus = Mock()
        display.address = 0x27
        lines = frame(('one', 'two', 'three', 'four'))
        display.show(lines)
        display.bus.writeto.assert_called_once()
        address, payload = display.bus.writeto.call_args.args
        self.assertEqual(address, 0x27)
        decoded = []
        for i in range(0, len(payload), 6):
            high, high_on, high_off, low, low_on, low_off = payload[i:i+6]
            self.assertEqual((high_on, high_off, low_on, low_off),
                             (high | 4, high, low | 4, low))
            self.assertEqual((high & 0x0a, low & 0x0a), (8, 8))
            decoded.append(((high & 0xf0) | ((low & 0xf0) >> 4), bool(high & 1)))
        self.assertEqual(decoded[0], (0x08, False))
        self.assertEqual(decoded[-1], (0x0c, False))
        expected = [(0x08, False)]
        for address, text in zip((0x80, 0xc0, 0x90, 0xd0), lines):
            expected.append((address, False))
            expected.extend((ord(char), True) for char in text)
        expected.append((0x0c, False))
        self.assertEqual(decoded, expected)
        display.bus.writeto.reset_mock()
        display.show(lines)
        display.bus.writeto.assert_not_called()

    def test_failed_frame_is_not_cached_and_can_be_retried(self):
        display = LCD16x4.__new__(LCD16x4)
        previous = frame(('old', '', '', ''))
        display.previous = previous
        display.address = 0x27
        display.bus = Mock()
        display.bus.writeto.side_effect = OSError('I2C interrupted')
        lines = frame(('new', '', '', ''))
        with self.assertRaises(OSError):
            display.show(lines)
        self.assertEqual(display.previous, previous)
        display.bus.writeto.side_effect = None
        display.show(lines)
        self.assertEqual(display.previous, lines)

    def test_rejected_card_has_no_amount(self):
        lines = event_lines(dict(ok=False, message='Thẻ chưa đăng ký'))
        self.assertEqual(lines[0], 'THE BI TU CHOI')
        self.assertNotIn('Tien:', ''.join(lines))

    def test_data_row_uses_one_transfer_with_correct_enable_pulses(self):
        display = LCD16x4.__new__(LCD16x4)
        display.bus = Mock()
        display.address = 0x27
        display.write_data('A ')
        display.bus.writeto.assert_called_once_with(
            0x27, bytes((0x49, 0x4d, 0x49, 0x19, 0x1d, 0x19,
                         0x29, 0x2d, 0x29, 0x09, 0x0d, 0x09)))

    def test_event_gets_three_seconds_after_slow_first_write(self):
        now = [100.0]
        stop = threading.Event()
        display = Mock()
        shown = []
        def show(lines):
            shown.append(lines)
            if len(shown) == 1:
                now[0] = 101.0
            elif len(shown) == 2:
                now[0] = 103.999
            elif len(shown) == 3:
                now[0] = 104.0
            else:
                stop.set()
        display.show.side_effect = show
        lcd = ParkingLCD(factory=lambda: display)
        with patch('ngoai_vi.lcd.time.monotonic', side_effect=lambda: now[0]):
            lcd.submit(dict(ok=True, action='entry', owner='Nguyen Van Ten Rat Dai', plate='TEST'))
            lcd.run(stop)
        self.assertEqual([lines[0].strip() for lines in shown],
                         ['XE VAO', 'XE VAO', 'XE VAO', 'BAI DO XE'])
        self.assertEqual(shown[0], shown[1])
        self.assertEqual(shown[1], shown[2])
        display.close.assert_called_once()

class HeldLCDTests(unittest.TestCase):
    def test_lcd_stays_on_event_past_timeout_until_sequence_finishes(self):
        from types import SimpleNamespace
        now = [100.0]
        stop = threading.Event()
        release = Future()
        display = Mock()
        shown = []
        def show(lines):
            shown.append(lines)
            if len(shown) < 3:
                self.assertFalse(release.done())
                now[0] += 10
            elif len(shown) == 3:
                release.set_result(None)
            else:
                stop.set()
        display.show.side_effect = show
        lcd = ParkingLCD(factory=lambda: display)
        clock = SimpleNamespace(monotonic=lambda: now[0])
        with patch('ngoai_vi.lcd.time', clock):
            shown_done = lcd.submit(dict(ok=True, action='entry', owner='An', plate='TEST'),
                                    hold_until=release)
            lcd.run(stop)
        self.assertIsNone(shown_done.result())
        self.assertEqual([lines[0].strip() for lines in shown],
                         ['XE VAO', 'XE VAO', 'XE VAO', 'BAI DO XE'])
        self.assertEqual(shown[0], shown[2])
        display.close.assert_called_once()


class NativeI2CTests(unittest.TestCase):
    def test_native_transfer_and_idempotent_close(self):
        from ngoai_vi.lcd_bus import NativeI2C
        lib = Mock()
        lib.lcd_i2c_open.return_value = 9
        lib.lcd_i2c_write.return_value = 0
        with patch('ngoai_vi.lcd_bus.ctypes.CDLL', return_value=lib):
            bus = NativeI2C()
        self.assertTrue(bus.try_lock())
        self.assertFalse(bus.try_lock())
        bus.writeto(0x27, b'abc')
        handle, address, payload, size = lib.lcd_i2c_write.call_args.args
        self.assertEqual((handle, address, size), (9, 0x27, 3))
        self.assertEqual(payload.raw[:size], b'abc')
        bus.unlock()
        bus.deinit()
        bus.deinit()
        lib.lcd_i2c_close.assert_called_once_with(9)
        with self.assertRaises(OSError):
            bus.writeto(0x27, b'x')

    def test_claim_failure_is_reported(self):
        from ngoai_vi.lcd_bus import NativeI2C
        import errno
        lib = Mock()
        lib.lcd_i2c_open.return_value = -1
        with patch('ngoai_vi.lcd_bus.ctypes.CDLL', return_value=lib), patch('ngoai_vi.lcd_bus.ctypes.get_errno', return_value=errno.EBUSY):
            with self.assertRaises(OSError) as caught:
                NativeI2C()
        self.assertEqual(caught.exception.errno, errno.EBUSY)

    def test_scan_accepts_ack_and_propagates_stuck_bus(self):
        from ngoai_vi.lcd_bus import NativeI2C
        import errno
        lib = Mock()
        lib.lcd_i2c_open.return_value = 9
        with patch('ngoai_vi.lcd_bus.ctypes.CDLL', return_value=lib):
            bus = NativeI2C()
        try:
            def transfer(handle, address, payload, size):
                return 0 if address == 0x27 else -1
            lib.lcd_i2c_write.side_effect = transfer
            with patch('ngoai_vi.lcd_bus.ctypes.get_errno', return_value=errno.ENXIO):
                self.assertEqual(bus.scan(), [0x27])
            lib.lcd_i2c_write.side_effect = None
            lib.lcd_i2c_write.return_value = -1
            with patch('ngoai_vi.lcd_bus.ctypes.get_errno', return_value=errno.ETIMEDOUT):
                with self.assertRaises(OSError) as caught:
                    bus.scan()
            self.assertEqual(caught.exception.errno, errno.ETIMEDOUT)
        finally:
            bus.deinit()
