from tests.test_helpers import enable_ocr
from concurrent.futures import Future
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from logic.core import Ledger
from logic.service import Parking
from ngoai_vi.lcd import ParkingLCD
from ngoai_vi.audio import ParkingAudio


class OutputSequenceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.ledger = Ledger(root/'db')
        self.ledger.register('04AABBCC', 'TEST')
        self.factory = patch('logic.service.GateController').start()
        self.addCleanup(patch.stopall)
        self.lcd, self.audio = Mock(), Mock()
        self.parking = Parking(self.ledger, root, lcd=self.lcd, audio=self.audio, servo_enabled=True)
        self.parking.wait_delay = Mock()
        enable_ocr(self.parking)
        self.addCleanup(self.parking.close)

    def test_audio_starts_after_lcd_without_delay_and_gate_waits_for_audio(self):
        lcd_done, audio_done, gate_done = Future(), Future(), Future()
        gate_called = threading.Event()
        def submit_gate():
            gate_called.set()
            return gate_done
        self.factory.return_value.submit.side_effect = submit_gate
        lcd_called, audio_called = threading.Event(), threading.Event()
        def lcd_submit(event, **kwargs):
            lcd_called.set()
            return lcd_done
        def audio_submit(event):
            audio_called.set()
            return audio_done
        self.lcd.submit.side_effect = lcd_submit
        self.audio.submit.side_effect = audio_submit
        results = []
        thread = threading.Thread(target=lambda: results.append(self.parking.scan('04AABBCC')))
        thread.start()
        try:
            self.assertTrue(lcd_called.wait(2))
            self.assertEqual(self.ledger.snapshot()['occupied'], 1)
            self.audio.submit.assert_not_called()
            self.factory.return_value.submit.assert_not_called()
            lcd_done.set_result(None)
            self.assertTrue(audio_called.wait(2))
            self.parking.wait_delay.assert_not_called()
            held = self.lcd.submit.call_args.kwargs['hold_until']
            self.assertFalse(held.done())
            self.factory.return_value.submit.assert_not_called()
            audio_done.set_result(None)
            self.assertTrue(gate_called.wait(2))
            self.assertFalse(held.done())
            self.assertTrue(thread.is_alive())
            gate_done.set_result(None)
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertTrue(results[0]['gate_queued'])
            self.assertTrue(held.done())
            self.assertEqual(self.parking.wait_delay.call_args.args, (2.0, 'After servo'))
            self.factory.return_value.submit.assert_called_once()
        finally:
            self.parking.stop.set()
            thread.join(2)

    def test_lcd_failure_keeps_visit_but_blocks_audio_and_gate(self):
        completion = Future()
        completion.set_exception(OSError('LCD disconnected'))
        self.lcd.submit.return_value = completion
        with self.assertLogs(level='ERROR'):
            result = self.parking.scan('04AABBCC')
        self.assertTrue(result['ok'])
        self.assertFalse(result['gate_queued'])
        self.assertEqual(self.ledger.snapshot()['occupied'], 1)
        self.audio.submit.assert_not_called()
        self.factory.return_value.submit.assert_not_called()

        self.assertTrue(self.lcd.submit.call_args.kwargs['hold_until'].done())

    def test_audio_failure_keeps_visit_but_blocks_gate(self):
        completion = Future()
        completion.set_exception(OSError('speaker disconnected'))
        self.audio.submit.return_value = completion
        with self.assertLogs(level='ERROR'):
            result = self.parking.scan('04AABBCC')
        self.assertTrue(result['ok'])
        self.assertFalse(result['gate_queued'])
        self.assertEqual(self.ledger.snapshot()['occupied'], 1)
        self.factory.return_value.submit.assert_not_called()

        self.assertTrue(self.lcd.submit.call_args.kwargs['hold_until'].done())

    def test_lcd_stays_held_during_post_servo_delay(self):
        for target in (self.lcd, self.audio, self.factory.return_value):
            done = Future()
            done.set_result(None)
            target.submit.return_value = done
        entered, release = threading.Event(), threading.Event()
        def delay(seconds, label):
            if label == 'After servo':
                self.assertEqual(seconds, 2)
                held = self.lcd.submit.call_args.kwargs['hold_until']
                self.assertFalse(held.done())
                entered.set()
                release.wait(2)
        self.parking.wait_delay.side_effect = delay
        results = []
        thread = threading.Thread(target=lambda: results.append(self.parking.scan('04AABBCC')))
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            held = self.lcd.submit.call_args.kwargs['hold_until']
            self.assertFalse(held.done())
            self.assertTrue(thread.is_alive())
            release.set()
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertTrue(held.done())
            self.assertTrue(results[0]['gate_command_ok'])
        finally:
            release.set()
            self.parking.stop.set()
            thread.join(2)

    def test_wait_delay_uses_requested_time_and_can_be_interrupted(self):
        with patch.object(self.parking.stop, 'wait', return_value=False) as wait:
            Parking.wait_delay(self.parking, 0.5, 'Before audio')
            wait.assert_called_once_with(0.5)
        with patch.object(self.parking.stop, 'wait', return_value=True) as wait:
            with self.assertRaisesRegex(RuntimeError, 'interrupted by shutdown'):
                Parking.wait_delay(self.parking, 2.0, 'After servo')
            wait.assert_called_once_with(2.0)

    def test_device_timeout_error_is_propagated_without_waiting_again(self):
        completion = Future()
        completion.set_exception(TimeoutError('playback timeout'))
        with self.assertRaisesRegex(TimeoutError, 'playback timeout'):
            self.parking.wait_output(completion, 90, 'Audio')

    def test_completion_timeout_cancels_pending_work(self):
        completion = Future()
        with self.assertRaises(TimeoutError):
            self.parking.wait_output(completion, .01, 'LCD')
        self.assertTrue(completion.cancelled())


class WorkerCompletionTests(unittest.TestCase):
    def test_lcd_confirms_only_after_full_frame_write_returns(self):
        entered, release, stop = threading.Event(), threading.Event(), threading.Event()
        display = Mock()
        def show(lines):
            entered.set()
            release.wait(2)
        display.show.side_effect = show
        lcd = ParkingLCD(factory=lambda: display)
        done = lcd.submit(dict(ok=True, action='entry', owner='An', plate='TEST'))
        thread = threading.Thread(target=lcd.run, args=(stop,))
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertFalse(done.done())
            release.set()
            done.result(timeout=2)
        finally:
            release.set()
            stop.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())

    def test_audio_confirms_only_after_playback_returns(self):
        entered, release, stop = threading.Event(), threading.Event(), threading.Event()
        audio = ParkingAudio()
        def speak(phrase, _stop):
            entered.set()
            release.wait(2)
            return True
        audio.speak = speak
        done = audio.submit(dict(ok=True, action='entry', plate='TEST'))
        thread = threading.Thread(target=audio.run, args=(stop, Mock()))
        thread.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertFalse(done.done())
            release.set()
            done.result(timeout=2)
        finally:
            release.set()
            stop.set()
            thread.join(2)
        self.assertFalse(thread.is_alive())
