from tests.test_helpers import enable_ocr
import array
from concurrent.futures import Future
import math
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import ANY, Mock, patch
import wave

from ngoai_vi.audio import ParkingAudio, event_phrase, number_words, plate_words, prepare_wave
from logic.core import Ledger
from logic.service import Parking
from ngoai_vi.hardware import NFC


class NFCWiringTests(unittest.TestCase):
    def test_rc522_adapter_preserves_uid_and_closes_device(self):
        from types import SimpleNamespace
        driver = Mock()
        driver.return_value.version = (0x52, 9, 2)
        driver.return_value.read.return_value = '00010203'
        with patch.dict(sys.modules, {'ngoai_vi.rc522': SimpleNamespace(RC522=driver)}):
            device = NFC()
            self.assertEqual(device.version, (0x52, 9, 2))
            self.assertEqual(device.read(), '00010203')
            device.close()
        driver.return_value.close.assert_called_once()



class SpeechTests(unittest.TestCase):
    def test_plate_keeps_every_digit_including_leading_zero(self):
        self.assertEqual(plate_words('59-A1 001.25'),
                         'năm, chín, a, một, không, không, một, hai, năm')

    def test_vietnamese_fees_and_zero(self):
        for fee, phrase in ((0, 'không'), (5000, 'năm nghìn'),
                            (15000, 'mười lăm nghìn'),
                            (21000, 'hai mươi mốt nghìn'),
                            (105000, 'một trăm lẻ năm nghìn'),
                            (1000005, 'một triệu không trăm lẻ năm'),
                            (15500, 'mười lăm nghìn năm trăm')):
            with self.subTest(fee=fee):
                self.assertEqual(number_words(fee), phrase)

    def test_entry_never_announces_money(self):
        phrase = event_phrase(dict(ok=True, action='entry', plate='01A', fee=99999))
        self.assertEqual(phrase, 'Biển số không, một, a.')
        self.assertNotIn('đồng', phrase)

    def test_exit_uses_exact_committed_fee(self):
        self.assertEqual(event_phrase(
            dict(ok=True, action='exit', plate='01A', fee=15000)),
            'Biển số không, một, a. Tiền mười lăm nghìn đồng.')
        self.assertIn('không đồng', event_phrase(
            dict(ok=True, action='exit', plate='01A', fee=0)))

    def test_rejected_unknown_or_missing_plate_is_silent(self):
        for event in ({'ok': False}, {'ok': True, 'action': 'unknown', 'plate': 'A'},
                      {'ok': True, 'action': 'entry', 'plate': ''}):
            self.assertIsNone(event_phrase(event))

    def test_pending_announcements_keep_order(self):
        audio = ParkingAudio()
        events = [dict(ok=True, action=a, plate=p, fee=f) for a,p,f in
                  [('entry','01A',0), ('entry','02B',0), ('exit','01A',5000)]]
        for event in events:
            audio.submit(event)
        self.assertEqual([audio.events.get_nowait()[0] for _ in events],
                         [event_phrase(e) for e in events])

    def test_full_queue_does_not_wait_for_playback(self):
        audio = ParkingAudio()
        event = dict(ok=True, action='entry', plate='A')
        for _ in range(16):
            audio.submit(event)
        with self.assertRaises(queue.Full):
            audio.submit(event)

    def test_audio_failure_does_not_stop_next_announcement(self):
        audio, stop, update = ParkingAudio(), threading.Event(), Mock()
        audio.events.put(('first', Future()))
        audio.events.put(('second', Future()))
        def speak(phrase, _stop):
            if phrase == 'first':
                raise RuntimeError('device unavailable')
            stop.set()
        audio.speak = Mock(side_effect=speak)
        with self.assertLogs(level='ERROR'):
            audio.run(stop, update)
        self.assertEqual(audio.speak.call_count, 2)
        self.assertEqual(audio.events.unfinished_tasks, 0)

    def test_synthesis_reads_slowly_and_plays_prepared_wave(self):
        audio, stop = ParkingAudio(), threading.Event()
        calls = []
        def command(args, _stop, timeout, text=None):
            calls.append((args, text))
            if args[0] == 'espeak-ng':
                raw = Path(args[args.index('-w')+1])
                with wave.open(str(raw), 'wb') as f:
                    f.setnchannels(1)
                    f.setsampwidth(2)
                    f.setframerate(22050)
                    f.writeframes(array.array('h', [0, 2000, -2000]*735).tobytes())
            elif args[0] == 'aplay':
                with wave.open(args[-1], 'rb') as f:
                    self.assertEqual(f.getnchannels(), 2)
                    self.assertEqual(f.getframerate(), 48000)
                    samples = array.array('h', f.readframes(f.getnframes()))
                    self.assertLessEqual(max(abs(v) for v in samples), 32700)
            return True
        audio.command = command
        audio.speak('Biển số không, một, a.', stop)
        self.assertEqual([args[0] for args, _ in calls], ['espeak-ng', 'aplay'])
        self.assertEqual(calls[0][0][calls[0][0].index('-s')+1], '115')
        self.assertEqual(calls[0][1], 'Biển số không, một, a.')

    def test_shutdown_terminates_running_command(self):
        stop = threading.Event()
        timer = threading.Timer(.2, stop.set)
        timer.start()
        self.addCleanup(timer.cancel)
        started = time.monotonic()
        self.assertFalse(ParkingAudio().command(
            [sys.executable, '-c', 'import time; time.sleep(10)'], stop, 3))
        self.assertLess(time.monotonic()-started, 2.5)

    def test_wave_is_stereo_48khz_bounded_and_not_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            raw, ready = Path(folder)/'raw.wav', Path(folder)/'ready.wav'
            data = array.array('h', (int(3000*math.sin(2*math.pi*400*i/22050))
                                    for i in range(2205)))
            with wave.open(str(raw), 'wb') as f:
                f.setnchannels(1); f.setsampwidth(2); f.setframerate(22050)
                f.writeframes(data.tobytes())
            prepare_wave(raw, ready)
            with wave.open(str(ready), 'rb') as f:
                self.assertEqual((f.getnchannels(), f.getframerate(), f.getsampwidth()),
                                 (2, 48000, 2))
                self.assertEqual(f.getnframes(), 4800)
                result = array.array('h', f.readframes(f.getnframes()))
            self.assertLessEqual(max(abs(v) for v in result), 32700)
            self.assertGreater(max(abs(v) for v in result), 1000)
            self.assertEqual(result[::2], result[1::2])


class ParkingAudioIntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ledger = Ledger(self.root/'test.sqlite3')
        self.ledger.register('04AABBCC', '59A100125')
        self.audio, self.lcd = Mock(), Mock()
        self.parking = Parking(self.ledger, self.root, audio=self.audio, lcd=self.lcd)
        self.parking.wait_delay = Mock()
        enable_ocr(self.parking)
        self.addCleanup(self.parking.close)

    def test_entry_and_exit_submit_actual_results(self):
        for action in ('entry', 'exit'):
            result = self.parking.scan('04AABBCC')
            self.assertEqual(result['action'], action)
            self.audio.submit.assert_called_with(result)
            self.lcd.submit.assert_called_with(result, hold_until=ANY)
            self.assertTrue(self.lcd.submit.call_args.kwargs['hold_until'].done())
            self.assertEqual(self.ledger.snapshot()['occupied'], int(action == 'entry'))

    def test_queue_failure_keeps_committed_visit(self):
        self.audio.submit.side_effect = queue.Full
        with self.assertLogs(level='ERROR'):
            result = self.parking.scan('04AABBCC')
        self.assertTrue(result['ok'])
        self.assertEqual(self.ledger.snapshot()['occupied'], 1)

    def test_lcd_failure_stops_audio_until_display_completed(self):
        self.lcd.submit.side_effect = RuntimeError('LCD offline')
        with self.assertLogs(level='ERROR'):
            result = self.parking.scan('04AABBCC')
        self.audio.submit.assert_not_called()
        self.assertTrue(result['ok'])

    def test_simulated_scan_never_speaks(self):
        self.parking.scan('04AABBCC', simulated=True,plate='59A1-12345')
        self.audio.submit.assert_not_called()
        simulated = Parking(self.ledger, self.root, simulate=True, audio=self.audio)
        simulated.scan('04AABBCC', simulated=True,plate='59A1-12345')
        self.audio.submit.assert_not_called()


class LinearSpeechLevelTests(unittest.TestCase):
    def test_fixed_gain_preserves_quiet_ratio_and_limits_loud_speech(self):
        with tempfile.TemporaryDirectory() as folder:
            peaks = []
            for amplitude in (500, 1000, 32700):
                raw, ready = Path(folder)/'raw.wav', Path(folder)/'ready.wav'
                samples = array.array('h', (
                    int(amplitude*math.sin(2*math.pi*400*i/16000))
                    for i in range(3200)))
                with wave.open(str(raw), 'wb') as f:
                    f.setnchannels(1)
                    f.setsampwidth(2)
                    f.setframerate(16000)
                    f.writeframes(samples.tobytes())
                prepare_wave(raw, ready)
                with wave.open(str(ready), 'rb') as f:
                    output = array.array('h', f.readframes(f.getnframes()))
                peaks.append(max(abs(v) for v in output))
            self.assertLessEqual(peaks[0], 2000)
            self.assertAlmostEqual(peaks[1]/peaks[0], 2, delta=.03)
            self.assertLessEqual(peaks[2], 32700)
            self.assertGreater(peaks[2], 32500)
