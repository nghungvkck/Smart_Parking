"""Kiểm tra luồng cấu hình thật bằng SQLite tạm, HTTP localhost và process cô lập."""
import base64
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.runtime import build_parser
from app.web import make_handler
from config.settings import audio, camera, lcd, parking, paths, peripherals, system, export_native
from config.settings import public_config
from logic.core import Ledger


class ConfigurationTests(unittest.TestCase):
    def test_native_build_files_are_generated_from_the_same_settings(self):
        # Đổi trong bộ nhớ và xuất vào thư mục tạm; không sửa driver/boot hoặc mở GPIO.
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(peripherals, 'GPIO_CHIP', 3), \
                patch.multiple(lcd, SDA_BCM=12, SCL_BCM=13, HALF_CYCLE_NS=7000), \
                patch.multiple(audio, I2S_BCLK_BCM=1, I2S_LRC_BCM=2, I2S_DIN_BCM=3):
            header_path, overlay_path = export_native(folder)
            header, overlay = header_path.read_text(), overlay_path.read_text()
        self.assertIn('LCD_GPIO_CHIP "/dev/gpiochip3"', header)
        self.assertIn('LCD_SDA_BCM 12', header)
        self.assertIn('LCD_SCL_BCM 13', header)
        self.assertIn('LCD_HALF_CYCLE_NS 7000ULL', header)
        self.assertIn('brcm,pins = <1 2 3>', overlay)
        self.assertIn('GENERATED from config/settings.py', header)
        self.assertIn('GENERATED from config/settings.py', overlay)

    def test_cli_reads_current_config_and_explicit_values_override_defaults(self):
        with patch.object(system, 'PORT', 9090), patch.object(camera, 'FPS', 4):
            parser = build_parser()
            defaults = parser.parse_args([])
            explicit = parser.parse_args(['--port', '9091', '--camera-fps', '6'])
        self.assertEqual((defaults.port, defaults.camera_fps), (9090, 4))
        self.assertEqual((explicit.port, explicit.camera_fps), (9091, 6))
        self.assertEqual(defaults.data, paths.DATA_DIR)

    def test_enabled_defaults_can_be_disabled_from_cli(self):
        with patch.multiple(system, LCD_ENABLED=True, SERVO_ENABLED=True,
                            DISTANCE_ENABLED=True, OCR_ENABLED=True, SIMULATE=True):
            parser = build_parser()
            self.assertTrue(parser.parse_args([]).servo)
            args = parser.parse_args(['--no-lcd', '--no-servo', '--no-distance',
                                      '--no-ocr', '--no-simulate'])
        self.assertFalse(any((args.lcd, args.servo, args.distance, args.ocr, args.simulate)))

    def test_audio_default_can_be_overridden_in_both_directions(self):
        with patch.object(system, 'AUDIO_ENABLED', False):
            parser = build_parser()
            self.assertTrue(parser.parse_args([]).no_audio)
            self.assertFalse(parser.parse_args(['--audio']).no_audio)
        self.assertTrue(build_parser().parse_args(['--no-audio']).no_audio)

    def test_existing_database_keeps_saved_tariff_when_defaults_change(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'parking.sqlite3'
            ledger = Ledger(path)
            saved = dict(ledger.settings(), capacity=7, fee_per_block=1234)
            ledger.update_settings(saved)
            with patch.dict(parking.DEFAULT_SETTINGS, capacity=20, fee_per_block=8888):
                self.assertEqual(Ledger(path).settings(), saved)
                self.assertEqual(Ledger(Path(folder) / 'new.sqlite3').settings()['capacity'], 20)
                ledger.reset_all()
                self.assertEqual(ledger.settings()['fee_per_block'], 8888)

    def test_history_limit_is_applied_to_query(self):
        with tempfile.TemporaryDirectory() as folder:
            ledger = Ledger(Path(folder) / 'parking.sqlite3')
            for now in range(3):
                ledger.scan('04AABBCC', now=now)
            with patch.object(parking, 'HISTORY_LIMIT', 2):
                self.assertEqual(len(ledger.snapshot()['recent']), 2)

    def test_driver_defaults_come_from_config_at_process_start(self):
        # Import driver sau khi gán config như lúc khởi động: không mở GPIO thật.
        code = '''
from config.settings import camera, peripherals, ocr
camera.FPS = 4
camera.JPEG_QUALITY = 80
peripherals.SERVO_PIN = 17
peripherals.DISTANCE_TRIG = 12
ocr.PSM = 11
from ngoai_vi.hardware import Camera, GateServo
from ngoai_vi.distance import DistanceSensor
from logic.plate_ocr import PlateOCR
assert Camera(None).framerate == 4
assert Camera(None).quality == 80
assert GateServo.PIN == 17
assert DistanceSensor.TRIG == 12
assert PlateOCR().psm == 11
'''
        subprocess.run([sys.executable, '-c', code], cwd=paths.ROOT, check=True)

    def test_browser_config_is_authenticated_and_contains_only_public_values(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(None, 'private-test-password'))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = f'http://127.0.0.1:{server.server_port}/config.js'
        try:
            with self.assertRaises(HTTPError) as error:
                urlopen(url)
            self.assertEqual(error.exception.code, 401)
            token = base64.b64encode(b'admin:private-test-password').decode()
            request = Request(url, headers={'Authorization': 'Basic ' + token})
            with urlopen(request) as response:
                self.assertIn('javascript', response.headers['Content-Type'])
                script = response.read().decode()
            self.assertNotIn('private-test-password', script)
            self.assertNotIn(str(paths.DATA_DIR), script)
            data = json.loads(script.removeprefix('const PARKING_UI = Object.freeze(').removesuffix(');'))
            self.assertEqual(data['distanceMaxAge'], parking.DISTANCE_MAX_AGE_SECONDS)
            self.assertEqual(data['defaults'], parking.DEFAULT_SETTINGS)
            self.assertEqual(set(data), set(public_config()))
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)


if __name__ == '__main__':
    unittest.main()
