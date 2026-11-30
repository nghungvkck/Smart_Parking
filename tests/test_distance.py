from tests.test_helpers import enable_ocr
from concurrent.futures import Future
from pathlib import Path
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from logic.core import Ledger
from ngoai_vi.distance import DistanceSensor
from ngoai_vi.lcd import ParkingLCD, LCD16x4, frame
from logic.service import Parking


class DistanceDriverTests(unittest.TestCase):
    def setUp(self):
        self.gpio = Mock(BOTH_EDGES=3, SET_PULL_DOWN=32)
        self.gpio.gpiochip_open.return_value = 7
        self.gpio.gpio_read.return_value = 0
        self.gpio.tx_pulse.return_value = 0
        with patch.dict(sys.modules, {'lgpio': self.gpio}):
            self.sensor = DistanceSensor()
        self.addCleanup(self.sensor.close)
        self.stop = threading.Event()

    def echo(self, cm):
        def pulse(*args, **kwargs):
            if args[2] == 0:
                tick = 1_000_000_000_000_000_000
                self.sensor._edge(0, 23, 1, tick)
                self.sensor._edge(0, 23, 0, tick + round(cm*2_000_000_000/34300))
            return 0
        self.gpio.gpio_write.side_effect = pulse

    def test_correct_pins_and_nanosecond_echo_measurement(self):
        self.gpio.gpio_claim_output.assert_called_once_with(7, 24, 0)
        self.gpio.gpio_claim_alert.assert_called_once_with(7, 23, 3, lFlags=32)
        self.echo(34.3)
        self.assertAlmostEqual(self.sensor.read(self.stop), 34.3, places=3)
        self.assertEqual([c.args for c in self.gpio.gpio_write.call_args_list],
                         [(7, 24, 1), (7, 24, 0)])
        self.gpio.tx_pulse.assert_not_called()

    def test_missing_echo_times_out_and_next_measurement_recovers(self):
        self.sensor.TIMEOUT = .01
        with self.assertRaises(TimeoutError):
            self.sensor.read(self.stop)
        self.assertFalse(self.sensor.armed)
        self.echo(50)
        self.assertAlmostEqual(self.sensor.read(self.stop), 50, places=3)

    def test_out_of_range_is_not_reported_as_a_valid_distance(self):
        for cm in (1, 450, -10):
            self.echo(cm)
            with self.subTest(cm=cm), self.assertRaises(ValueError):
                self.sensor.read(self.stop)

    def test_echo_stuck_high_does_not_trigger_another_pulse(self):
        self.gpio.gpio_read.return_value = 1
        with self.assertRaises(TimeoutError):
            self.sensor.read(self.stop)
        self.gpio.gpio_write.assert_not_called()

    def test_stop_interrupts_wait_for_echo(self):
        self.gpio.gpio_write.side_effect = lambda *a, **k: (self.stop.set() or 0)
        with self.assertRaises(InterruptedError):
            self.sensor.read(self.stop)
        self.assertFalse(self.sensor.armed)

    def test_edges_outside_measurement_are_ignored(self):
        self.sensor._edge(0, 23, 1, 100)
        self.sensor._edge(0, 23, 0, 200)
        self.assertIsNone(self.sensor.width_ns)

    def test_close_cancels_callback_stops_trigger_and_is_idempotent(self):
        self.sensor.close()
        self.sensor.close()
        self.gpio.callback.return_value.cancel.assert_called_once()
        self.gpio.tx_pulse.assert_not_called()
        self.gpio.gpio_write.assert_called_once_with(7, 24, 0)
        self.gpio.gpiochip_close.assert_called_once_with(7)
        with self.assertRaises(RuntimeError):
            self.sensor.read(self.stop)

    def test_initialization_failure_releases_claimed_resources(self):
        gpio = Mock()
        gpio.gpiochip_open.return_value = 8
        gpio.gpio_claim_alert.side_effect = RuntimeError('busy')
        with patch.dict(sys.modules, {'lgpio': gpio}), self.assertRaises(RuntimeError):
            DistanceSensor()
        gpio.gpio_write.assert_called_once_with(8, 24, 0)
        gpio.gpiochip_close.assert_called_once_with(8)


class DistanceServiceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ledger = Ledger(self.root/'db')
        self.lcd = Mock()
        self.parking = Parking(self.ledger, self.root, lcd=self.lcd, distance_enabled=True)
        self.addCleanup(self.parking.close)

    def test_measurements_are_filtered_and_invalid_samples_clear_old_value(self):
        device = Mock()
        values = iter((10, 12, 100, TimeoutError('no echo'), 20))
        count = [0]
        def read(stop):
            value = next(values)
            count[0] += 1
            if count[0] == 5:
                stop.set()
            if isinstance(value, Exception):
                raise value
            return value
        device.read.side_effect = read
        with patch('logic.service.DistanceSensor', return_value=device), \
             patch.object(self.parking.stop, 'wait', return_value=False), \
             patch.object(self.parking, 'publish_distance', wraps=self.parking.publish_distance) as publish:
            self.parking.distance_loop()
        self.assertEqual([c.args[0] for c in publish.call_args_list], [10, 11, 12, None, 20])
        device.close.assert_called_once()
        self.assertEqual(self.parking.snapshot()['hardware']['distance_cm'], 20)
        self.assertEqual(self.lcd.set_distance.call_args.args[0], 20)

    def test_stale_snapshot_hides_old_distance(self):
        self.parking.publish_distance(30, 'Đang đo')
        updated = self.parking.state['distance_updated']
        with patch('logic.service.time.time', return_value=updated+3):
            hardware = self.parking.snapshot()['hardware']
        self.assertIsNone(hardware['distance_cm'])
        self.assertEqual(hardware['distance_status'], 'Dữ liệu đã cũ')

    def test_lcd_updates_are_limited_but_lost_signal_is_immediate(self):
        with patch('logic.service.time.monotonic', return_value=100):
            self.parking.publish_distance(10, 'Đang đo')
            self.lcd.set_distance.reset_mock()
            self.parking.publish_distance(11, 'Đang đo')
            self.lcd.set_distance.assert_not_called()
            self.parking.publish_distance(None, 'Không có tín hiệu ECHO')
            self.lcd.set_distance.assert_called_once_with(None, 'Không có tín hiệu ECHO')

    def test_simulation_never_initializes_sensor(self):
        parking = Parking(self.ledger, self.root, simulate=True, distance_enabled=True)
        self.addCleanup(parking.close)
        with patch('logic.service.DistanceSensor') as factory:
            parking.start()
        factory.assert_not_called()
        self.assertNotIn('distance_cm', parking.snapshot()['hardware'])


class DistanceThresholdTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ledger = Ledger(self.root/'db')
        self.ledger.register('04AABBCC', '59A1-12345', 'Test Owner')
        factory = patch('logic.service.GateController').start()
        self.addCleanup(patch.stopall)
        self.lcd, self.audio = Mock(), Mock()
        for target in (self.lcd, self.audio, factory.return_value):
            done = Future()
            done.set_result(None)
            target.submit.return_value = done
        self.parking = Parking(self.ledger, self.root, lcd=self.lcd, audio=self.audio,
                               servo_enabled=True, distance_enabled=True)
        enable_ocr(self.parking)
        self.parking.wait_delay = Mock()
        self.addCleanup(self.parking.close)
        self.gate = factory.return_value

    def assert_no_transaction_outputs(self):
        self.parking.camera.capture.assert_not_called()
        self.lcd.submit.assert_not_called()
        self.audio.submit.assert_not_called()
        self.gate.submit.assert_not_called()

    def test_less_than_25_cm_allows_normal_entry_sequence(self):
        self.parking.publish_distance(24.9, 'Đang đo')
        result = self.parking.scan('04AABBCC')
        self.assertTrue(result['ok'])
        self.assertEqual(self.ledger.snapshot()['occupied'], 1)
        self.parking.camera.capture.assert_called_once()
        self.lcd.submit.assert_called_once()
        self.audio.submit.assert_called_once()
        self.gate.submit.assert_called_once()

    def test_at_or_above_25_cm_does_not_create_entry(self):
        for cm in (25, 25.1, 100):
            self.parking.publish_distance(cm, 'Đang đo')
            result = self.parking.scan('04AABBCC')
            with self.subTest(cm=cm):
                self.assertFalse(result['ok'])
                self.assertEqual(result['reason'], 'distance_required')
                self.assertEqual(self.ledger.snapshot()['recent'], [])
                self.assertEqual(self.parking.state['last_uid'], '04AABBCC')
                self.assert_no_transaction_outputs()

    def test_missing_invalid_or_stale_distance_blocks_scan(self):
        for cm in (None, float('nan'), float('inf'), -1, 0, 1, True):
            self.parking.publish_distance(cm, 'Không có số đo')
            with self.subTest(cm=cm):
                self.assertFalse(self.parking.scan('04AABBCC')['ok'])
        self.parking.publish_distance(10, 'Đang đo')
        self.parking.update(distance_updated=time.time()-3)
        self.assertFalse(self.parking.scan('04AABBCC')['ok'])
        self.assertEqual(self.ledger.snapshot()['recent'], [])
        self.assert_no_transaction_outputs()

    def test_blocked_exit_keeps_active_visit_then_nearby_scan_can_exit(self):
        self.ledger.scan('04AABBCC')
        self.parking.publish_distance(25, 'Đang đo')
        self.assertFalse(self.parking.scan('04AABBCC')['ok'])
        self.assertEqual(self.ledger.snapshot()['occupied'], 1)
        self.assertIsNone(self.ledger.snapshot()['recent'][0]['exited'])
        self.assert_no_transaction_outputs()
        self.parking.publish_distance(10, 'Đang đo')
        result = self.parking.scan('04AABBCC')
        self.assertTrue(result['ok'])
        self.assertEqual(result['action'], 'exit')
        self.assertEqual(self.ledger.snapshot()['occupied'], 0)

    def test_simulated_scan_does_not_require_physical_distance(self):
        result = self.parking.scan('04AABBCC', simulated=True,plate='59A1-12345')
        self.assertTrue(result['ok'])
        self.parking.camera.capture.assert_not_called()
        self.audio.submit.assert_not_called()
        self.gate.submit.assert_not_called()


class DistanceLCDTests(unittest.TestCase):
    def test_idle_distance_and_no_echo_fit_four_rows(self):
        lcd = ParkingLCD()
        lcd.set_distance(123.4)
        self.assertEqual(lcd.idle_lines(), ('BAI DO XE', 'Moi quet the', 'Khoang: 123.4 cm', 'HC-SR04'))
        lcd.set_distance(None)
        self.assertIn('-- cm', lcd.idle_lines()[2])
        self.assertTrue(all(len(s) == 16 for s in frame(lcd.idle_lines())))

    def test_live_distance_does_not_replace_held_transaction(self):
        lcd = ParkingLCD()
        lcd.set_distance(12)
        stop, release, display = threading.Event(), Future(), Mock()
        lcd.factory = lambda: display
        now, shown = [100.0], []
        def show(lines):
            shown.append(lines)
            if len(shown) == 1:
                lcd.set_distance(99.9)
                now[0] += 10
            elif len(shown) == 2:
                now[0] += 10
                release.set_result(None)
            else:
                stop.set()
        display.show.side_effect = show
        with patch('ngoai_vi.lcd.time', SimpleNamespace(monotonic=lambda: now[0])):
            lcd.submit(dict(ok=True, action='entry', owner='An', plate='TEST'), hold_until=release)
            lcd.run(stop)
        self.assertEqual(shown[0], shown[1])
        self.assertEqual(shown[0][0].strip(), 'XE VAO')
        self.assertEqual(shown[-1][2].strip(), 'Khoang: 99.9 cm')

    def test_idle_update_transmits_only_changed_row_while_hidden(self):
        display = LCD16x4.__new__(LCD16x4)
        display.address, display.bus = 0x27, Mock()
        display.previous = frame(('BAI DO XE', 'Moi quet the', 'Khoang: 10.0 cm', 'HC-SR04'))
        display.show(frame(('BAI DO XE', 'Moi quet the', 'Khoang: 11.0 cm', 'HC-SR04')))
        payload = display.bus.writeto.call_args.args[1]
        self.assertEqual(len(payload), (1+1+16+1)*6)
        self.assertEqual(payload[:6], display.port_bytes(0x08))
        self.assertEqual(payload[-6:], display.port_bytes(0x0c))
