"""CLI configuration and application lifecycle."""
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

ROOT = Path(__file__).resolve().parent.parent

def main():
    parser=argparse.ArgumentParser(description='Smart Parking · RC522 + camera CSI + LCD + offline OCR')
    from logic.plate_ocr import PlateOCR, parse_roi
    parser.add_argument('--ocr', action='store_true', help='Read plates with offline Tesseract on entry/exit')
    parser.add_argument('--ocr-roi', type=parse_roi, default=(0, 0, 1, 1), help='Normalized x,y,w,h; full frame by default; cropped ROI requires Pillow')
    parser.add_argument('--ocr-psm', type=int, choices=(6,7,8,11,13), default=7, help='7: one line; 6: two lines')
    parser.add_argument('--ocr-timeout', type=float, default=8, help='Maximum OCR seconds, 1..20')
    parser.add_argument('--ocr-min-confidence', type=float, default=40)
    parser.add_argument('--camera-fps', type=int, choices=range(1,11), default=8, help='Shared MJPEG camera FPS; use 5 on Pi 3B+')
    parser.add_argument('--camera-quality', type=int, choices=range(50,96), default=75, help='JPEG quality; use 85 for paper OCR')
    parser.add_argument('--simulate',action='store_true')
    parser.add_argument('--servo', action='store_true', help='Enable optional gate servo on GPIO27 (disabled by default)')
    parser.add_argument('--distance', action='store_true', help='Show HC-SR04 distance: TRIG24/ECHO23; ECHO must be 3.3V-safe')
    parser.add_argument('--host',default='0.0.0.0')
    parser.add_argument('--port',type=int,default=8080)
    parser.add_argument('--data',type=Path,default=ROOT/'data')
    parser.add_argument('--lcd', action='store_true', help='16x4 LCD; requires 3.3V-safe SDA16/SCL20')
    parser.add_argument('--lcd-address', type=lambda value: int(value, 0), default=None)
    parser.add_argument('--no-audio', action='store_true', help='Disable spoken plate/fee announcements')
    parser.add_argument('--audio-device', default='plughw:CARD=MAX98357A,DEV=0')
    args=parser.parse_args()
    try:
        ocr = (PlateOCR(args.ocr_roi, args.ocr_psm, args.ocr_timeout, args.ocr_min_confidence)
               if args.ocr else None)
    except ValueError as exc:
        parser.error(str(exc))
    if args.lcd and args.simulate:
        parser.error('--lcd cannot be used with --simulate')
    if args.lcd_address is not None and not (0x20 <= args.lcd_address <= 0x27 or 0x38 <= args.lcd_address <= 0x3f):
        parser.error('LCD address must be 0x20..0x27 or 0x38..0x3f')
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    args.data.mkdir(parents=True,exist_ok=True)
    (args.data/'photos').mkdir(exist_ok=True)
    auth=args.data/'admin.json'
    if not auth.exists():
        with open(auth,'x',opener=lambda path,flags:os.open(path,flags,0o600)) as file:
            json.dump({'username':'admin','password':secrets.token_urlsafe(12)},file)
    password=json.loads(auth.read_text())['password']
    from ngoai_vi.lcd import ParkingLCD
    lcd = ParkingLCD(args.lcd_address) if args.lcd else None
    from ngoai_vi.audio import ParkingAudio
    audio = None if args.simulate or args.no_audio else ParkingAudio(args.audio_device)
    parking=Parking(Ledger(args.data/'parking.sqlite3'),args.data/'photos',args.simulate,lcd=lcd,servo_enabled=args.servo,audio=audio,
                    distance_enabled=args.distance, ocr=ocr,
                    camera_fps=args.camera_fps, camera_quality=args.camera_quality)
    try:
        server=ThreadingHTTPServer((args.host,args.port),make_handler(parking,password))
    except OSError:
        logging.exception('Không mở được cổng web; kiểm tra và dừng đúng ứng dụng cũ đang dùng cổng này trước khi chạy lại')
        return 1
    server.daemon_threads=True
    def shutdown(signum, frame):
        parking.stop.set()
        threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,shutdown)
    signal.signal(signal.SIGINT,shutdown)
    parking.start()
    logging.info('Web: http://%s:%d | user admin | password stored in %s',args.host,args.port,auth)
    try:
        server.serve_forever()
    finally:
        parking.stop.set()
        server.server_close()
        for thread in parking.threads:
            thread.join(timeout=2)
        parking.close()
    return 0
