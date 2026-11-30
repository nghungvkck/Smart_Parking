"""CLI configuration and application lifecycle."""
from config.settings import paths, system
from config.settings import camera as camera_config, ocr as ocr_config, lcd as lcd_config, audio as audio_config
import argparse
import json
import logging
import os
import secrets
import signal
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from logic.core import Ledger
from logic.service import Parking
from app.web import make_handler

ROOT = paths.ROOT

def build_parser():
    """Tạo CLI từ config; cờ được truyền rõ ràng luôn ghi đè giá trị mặc định."""
    parser=argparse.ArgumentParser(description='Smart Parking · RC522 + camera CSI + LCD + offline OCR')
    from logic.plate_ocr import parse_roi
    parser.add_argument('--ocr', action=argparse.BooleanOptionalAction, default=system.OCR_ENABLED, help='Read plates with offline Tesseract on entry/exit')
    parser.add_argument('--ocr-roi', type=parse_roi, default=ocr_config.ROI, help='Normalized x,y,w,h; full frame by default; cropped ROI requires Pillow')
    parser.add_argument('--ocr-psm', type=int, choices=ocr_config.PSM_CHOICES, default=ocr_config.PSM, help='7: one line; 6: two lines')
    parser.add_argument('--ocr-timeout', type=float, default=ocr_config.TIMEOUT, help=f'Maximum OCR seconds, {ocr_config.TIMEOUT_RANGE[0]}..{ocr_config.TIMEOUT_RANGE[1]}')
    parser.add_argument('--ocr-min-confidence', type=float, default=ocr_config.MIN_CONFIDENCE)
    parser.add_argument('--camera-fps', type=int, choices=range(camera_config.FPS_RANGE[0], camera_config.FPS_RANGE[1]+1), default=camera_config.FPS, help='Shared MJPEG camera FPS; use 5 on Pi 3B+')
    parser.add_argument('--camera-quality', type=int, choices=range(camera_config.QUALITY_RANGE[0], camera_config.QUALITY_RANGE[1]+1), default=camera_config.JPEG_QUALITY, help='JPEG quality; use 85 for paper OCR')
    parser.add_argument('--simulate',action=argparse.BooleanOptionalAction, default=system.SIMULATE)
    parser.add_argument('--servo', action=argparse.BooleanOptionalAction, default=system.SERVO_ENABLED, help='Enable gate servo (GPIO in config/settings.py (peripherals))')
    parser.add_argument('--distance', action=argparse.BooleanOptionalAction, default=system.DISTANCE_ENABLED, help='Enable HC-SR04 (GPIO in config/settings.py (peripherals)); ECHO must be 3.3V-safe')
    parser.add_argument('--host',default=system.HOST)
    parser.add_argument('--port',type=int,default=system.PORT)
    parser.add_argument('--data',type=Path,default=paths.DATA_DIR)
    parser.add_argument('--lcd', action=argparse.BooleanOptionalAction, default=system.LCD_ENABLED, help='Enable LCD (bus pins in config/settings.py (lcd)); SDA/SCL must be 3.3V-safe')
    parser.add_argument('--lcd-address', type=lambda value: int(value, 0), default=lcd_config.ADDRESS)
    parser.add_argument('--no-audio', action='store_true', default=not system.AUDIO_ENABLED, help='Disable spoken plate/fee announcements')
    parser.add_argument('--audio', dest='no_audio', action='store_false', default=not system.AUDIO_ENABLED, help='Enable spoken announcements')
    parser.add_argument('--audio-device', default=audio_config.DEVICE)
    return parser


def main():
    """Đọc tham số, mở dữ liệu và phục vụ web; dọn worker khi nhận tín hiệu dừng."""
    from logic.plate_ocr import PlateOCR
    parser = build_parser()
    args=parser.parse_args()
    try:
        ocr = (PlateOCR(args.ocr_roi, args.ocr_psm, args.ocr_timeout, args.ocr_min_confidence)
               if args.ocr else None)
    except ValueError as exc:
        parser.error(str(exc))
    if args.lcd and args.simulate:
        parser.error('--lcd cannot be used with --simulate')
    if args.lcd_address is not None and args.lcd_address not in lcd_config.ADDRESSES:
        parser.error('LCD address must be 0x20..0x27 or 0x38..0x3f')
    logging.basicConfig(level=system.LOG_LEVEL,format=system.LOG_FORMAT)
    args.data.mkdir(parents=True,exist_ok=True)
    (args.data/paths.PHOTOS_DIRNAME).mkdir(exist_ok=True)
    auth=args.data/paths.AUTH_FILENAME
    if not auth.exists():
        with open(auth,'x',opener=lambda path,flags:os.open(path,flags,0o600)) as file:
            json.dump({'username':system.ADMIN_USERNAME,'password':secrets.token_urlsafe(system.PASSWORD_TOKEN_BYTES)},file)
    password=json.loads(auth.read_text())['password']
    from ngoai_vi.lcd import ParkingLCD
    lcd = ParkingLCD(args.lcd_address) if args.lcd else None
    from ngoai_vi.audio import ParkingAudio
    audio = None if args.simulate or args.no_audio else ParkingAudio(args.audio_device)
    parking=Parking(Ledger(args.data/paths.DATABASE_FILENAME),args.data/paths.PHOTOS_DIRNAME,args.simulate,lcd=lcd,servo_enabled=args.servo,audio=audio,
                    distance_enabled=args.distance, ocr=ocr,
                    camera_fps=args.camera_fps, camera_quality=args.camera_quality)
    try:
        server=ThreadingHTTPServer((args.host,args.port),make_handler(parking,password))
    except OSError:
        logging.exception('Không mở được cổng web; kiểm tra và dừng đúng ứng dụng cũ đang dùng cổng này trước khi chạy lại')
        return 1
    server.daemon_threads=True
    def shutdown(signum, frame):
        """Dừng server ở luồng riêng để tránh deadlock trong serve_forever."""
        parking.stop.set()
        threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,shutdown)
    signal.signal(signal.SIGINT,shutdown)
    parking.start()
    logging.info('Web: http://%s:%d | user %s | password stored in %s',args.host,args.port,system.ADMIN_USERNAME,auth)
    try:
        server.serve_forever()
    finally:
        parking.stop.set()
        server.server_close()
        for thread in parking.threads:
            thread.join(timeout=system.THREAD_JOIN_SECONDS)
        parking.close()
    return 0
