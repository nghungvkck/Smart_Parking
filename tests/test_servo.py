from tests.test_helpers import enable_ocr
from concurrent.futures import Future
import sys
import tempfile
import threading
import queue
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch, call

from logic.core import Ledger
from ngoai_vi.hardware import GateServo
from ngoai_vi.gate import GateController
from logic.service import Parking


class ServoAdapterTests(unittest.TestCase):
    def test_adapter_uses_gpio27_and_no_initial_motion(self):
        gpio = Mock()
        gpio.gpiochip_open.return_value = 7
        with patch.dict(sys.modules, {'lgpio': gpio}), patch('ngoai_vi.hardware.time.sleep'):
            servo = GateServo()
            gpio.gpio_claim_output.assert_called_once_with(7, 27, 0)
            gpio.tx_servo.assert_not_called()
            servo.set_open(True)
            self.assertEqual(gpio.tx_servo.call_args_list, [
                call(7, 27, 1600, servo_frequency=50),
                call(7, 27, 1500, servo_frequency=50),
                call(7, 27, 0)])
            gpio.tx_servo.reset_mock()
            servo.set_open(False)
            self.assertEqual(gpio.tx_servo.call_args_list, [
                call(7, 27, 1400, servo_frequency=50),
                call(7, 27, 1500, servo_frequency=50),
                call(7, 27, 0)])
            self.assertFalse(servo.opened)
            servo.close()
            servo.close()
            gpio.tx_servo.assert_called_with(7, 27, 0)
            gpio.gpiochip_close.assert_called_once_with(7)

    def test_repeating_same_gate_command_does_not_rotate_again(self):
        gpio = Mock()
        with patch.dict(sys.modules, {'lgpio': gpio}), patch('ngoai_vi.hardware.time.sleep'):
            servo = GateServo()
            self.addCleanup(servo.close)
            servo.set_open(True)
            gpio.tx_servo.reset_mock()
            servo.set_open(True)
            gpio.tx_servo.assert_not_called()

    def test_rotation_is_bounded_and_pwm_is_off_before_return(self):
        gpio = Mock()
        with patch.dict(sys.modules, {'lgpio': gpio}), patch('ngoai_vi.hardware.time.sleep') as sleep:
            servo = GateServo()
            self.addCleanup(servo.close)
            for opened in (True, False):
                sleep.reset_mock()
                servo.set_open(opened)
                duration = sum(c.args[0] for c in sleep.call_args_list)
                self.assertGreaterEqual(duration, 1)
                self.assertLessEqual(duration, 1.5)
                self.assertEqual(sleep.call_args_list, [call(1.25), call(0.1)])
                self.assertEqual(gpio.tx_servo.call_args.args[-1], 0)

    def test_interrupted_motion_still_stops_pwm_and_can_retry(self):
        gpio = Mock()
        with patch.dict(sys.modules, {'lgpio': gpio}), patch('ngoai_vi.hardware.time.sleep') as sleep:
            servo = GateServo()
            self.addCleanup(servo.close)
            sleep.side_effect = [RuntimeError('interrupted'), None]
            with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                servo.set_open(True)
            self.assertEqual(gpio.tx_servo.call_args.args[-1], 0)
            self.assertIsNone(servo.opened)
            sleep.side_effect = None
            servo.set_open(True)
            self.assertTrue(servo.opened)

    def test_failed_neutral_command_still_clears_rotation_pwm(self):
        gpio = Mock()
        with patch.dict(sys.modules, {'lgpio': gpio}), patch('ngoai_vi.hardware.time.sleep'):
            servo = GateServo()
            self.addCleanup(servo.close)
            gpio.tx_servo.side_effect = [0, RuntimeError('neutral failed'), 0]
            with self.assertRaisesRegex(RuntimeError, 'neutral failed'):
                servo.set_open(True)
            self.assertEqual(gpio.tx_servo.call_args.args[-1], 0)
            self.assertIsNone(servo.opened)
            gpio.tx_servo.side_effect = None

    def test_releasing_already_stopped_servo_does_not_stop_pwm_twice(self):
        gpio = Mock()
        stops = []
        def transmit(*args, **kwargs):
            if args[2] == 0:
                stops.append(1)
                if len(stops) > 1:
                    raise RuntimeError('bad PWM micros')
            return 0
        gpio.tx_servo.side_effect = transmit
        with patch.dict(sys.modules, {'lgpio': gpio}), patch('ngoai_vi.hardware.time.sleep'):
            servo = GateServo()
            servo.set_open(True)
            servo.close()
            servo.close()
        self.assertEqual(len(stops), 1)
        gpio.gpiochip_close.assert_called_once()

    def test_adapter_releases_factory_on_initialization_error(self):
        gpio = Mock()
        gpio.gpiochip_open.return_value = 7
        gpio.gpio_claim_output.side_effect = RuntimeError('busy')
        with patch.dict(sys.modules, {'lgpio': gpio}):
            with self.assertRaises(RuntimeError):
                GateServo()
        gpio.gpiochip_close.assert_called_once_with(7)



class GateCycleTests(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.servo = Mock()
        self.moves = queue.Queue()
        self.servo.set_open.side_effect = self.moves.put
        self.factory = Mock(return_value=self.servo)
        self.update = Mock()
        self.gate = GateController(self.stop, self.update, self.factory)
        self.gate.HOLD_SECONDS = .05
        self.addCleanup(self.gate.close)

    def test_no_startup_motion_and_each_request_opens_then_closes(self):
        self.gate.start()
        self.factory.assert_not_called()
        for _ in range(2):
            completion = self.gate.submit()
            self.assertTrue(self.moves.get(timeout=2))
            self.assertFalse(completion.done())
            self.assertFalse(self.moves.get(timeout=2))
            completion.result(timeout=2)
        self.gate.close()
        self.assertFalse(self.gate.thread.is_alive())
        self.servo.close.assert_called_once()

    def test_new_request_extends_hold_without_toggling_closed(self):
        self.gate.HOLD_SECONDS = .15
        self.gate.start()
        self.gate.submit()
        self.assertTrue(self.moves.get(timeout=2))
        time.sleep(.08)
        self.gate.submit()
        with self.assertRaises(queue.Empty):
            self.moves.get(timeout=.1)
        self.assertFalse(self.moves.get(timeout=2))
        self.assertEqual(self.servo.set_open.call_args_list, [call(True), call(False)])

    def test_shutdown_during_hold_does_not_issue_surprise_closing_motion(self):
        self.gate.HOLD_SECONDS = 30
        self.gate.start()
        self.gate.submit()
        self.assertTrue(self.moves.get(timeout=2))
        self.gate.close()
        self.assertFalse(self.gate.thread.is_alive())
        self.servo.set_open.assert_called_once_with(True)
        self.servo.close.assert_called_once()

    def test_failure_is_reported_and_next_request_can_retry(self):
        self.servo.set_open.side_effect = RuntimeError('PWM unavailable')
        with self.assertLogs(level='ERROR'):
            self.gate.start()
            self.gate.submit()
            deadline = time.monotonic()+2
            while not self.servo.close.called and time.monotonic()<deadline:
                time.sleep(.01)
        self.assertTrue(self.servo.close.called)
        self.assertTrue(any('PWM unavailable' in str(c) for c in self.update.call_args_list))
        self.servo.set_open.side_effect = self.moves.put
        self.gate.submit()
        self.assertTrue(self.moves.get(timeout=2))
        self.assertFalse(self.moves.get(timeout=2))


class ParkingGateTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ledger = Ledger(self.root/'test.sqlite3')
        self.ledger.register('04AABBCC', '59A1-12345')
        self.factory = patch('logic.service.GateController').start()
        self.addCleanup(patch.stopall)
        self.lcd, self.audio = Mock(), Mock()
        self.parking = Parking(self.ledger, self.root, servo_enabled=True,
                               lcd=self.lcd, audio=self.audio)
        self.parking.wait_delay = Mock()
        enable_ocr(self.parking)
        self.addCleanup(self.parking.close)
        self.gate = self.factory.return_value

    def test_entry_and_exit_queue_cycles_after_commit_and_notifications(self):
        order = []
        def ready(label):
            order.append(label)
            completion = Future()
            completion.set_result(None)
            return completion
        self.lcd.submit.side_effect = lambda result, **kwargs: ready('lcd')
        self.audio.submit.side_effect = lambda result: ready('audio')
        def submitted():
            order.append('gate')
            self.assertEqual(self.ledger.snapshot()['occupied'], int(len(order)==3))
            completion = Future()
            completion.set_result(None)
            return completion
        self.gate.submit.side_effect = submitted
        for action in ('entry', 'exit'):
            result = self.parking.scan('04AABBCC')
            self.assertTrue(result['ok'])
            self.assertEqual(result['action'], action)
            self.assertTrue(result['gate_queued'])
            self.assertIsNone(result['gate_open'])
        self.assertEqual(order, ['lcd','audio','gate','lcd','audio','gate'])
        self.assertEqual(self.gate.submit.call_count, 2)

    def test_full_lot_does_not_queue_gate_but_failed_ocr_still_allows_exit(self):
        settings=self.ledger.settings();settings['capacity']=1;self.ledger.update_settings(settings)
        self.ledger.scan_card('11223344','30A-12345')
        self.assertFalse(self.parking.scan('04AABBCC')['ok'])
        self.gate.submit.assert_not_called()
        self.parking.ocr.recognize.return_value['status']='unreadable'
        self.assertTrue(self.parking.scan('11223344')['gate_queued'])

    def test_simulated_scan_does_not_queue_gate(self):
        self.parking.scan('04AABBCC', simulated=True,plate='59A1-12345')
        self.gate.submit.assert_not_called()

    def test_queue_failure_keeps_saved_visit(self):
        self.gate.submit.side_effect = RuntimeError('stopping')
        with self.assertLogs(level='ERROR'):
            result = self.parking.scan('04AABBCC')
        self.assertTrue(result['ok'])
        self.assertFalse(result['gate_queued'])
        self.assertEqual(self.ledger.snapshot()['occupied'], 1)
        self.audio.submit.assert_called_once()
        self.lcd.submit.assert_called_once()
        self.assertTrue(self.lcd.submit.call_args.kwargs['hold_until'].done())

    def test_clear_history_does_not_queue_movement(self):
        self.parking.clear_history()
        self.gate.submit.assert_not_called()


class DisabledServoTests(unittest.TestCase):
    def test_default_records_entry_exit_and_updates_lcd_without_servo(self):
        with tempfile.TemporaryDirectory() as tmp, patch('logic.service.GateServo') as factory:
            root = Path(tmp)
            ledger = Ledger(root/'test.sqlite3')
            ledger.register('04AABBCC', 'TEST', 'Test Owner')
            lcd = Mock()
            parking = Parking(ledger, root, lcd=lcd)
            self.addCleanup(parking.close)
            enable_ocr(parking)
            for action in ('entry', 'exit'):
                result = parking.scan('04AABBCC')
                self.assertTrue(result['ok'])
                self.assertEqual(result['action'], action)
                self.assertIsNone(result['gate_open'])
                self.assertIsNone(result['gate_command_ok'])
                lcd.submit.assert_called_with(result)
            self.assertEqual(ledger.snapshot()['occupied'], 0)
            self.assertEqual(parking.snapshot()['hardware']['servo'], 'Tạm tắt')
            factory.assert_not_called()
