#!/usr/bin/env python3
"""Run: python app.py [--simulate] [--host 0.0.0.0] [--port 8080]."""
import argparse
import base64
import hmac
import json
import logging
import os
import secrets
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from core import Ledger
from service import Parking

ROOT = Path(__file__).resolve().parent


def make_handler(parking, password):
    class Handler(BaseHTTPRequestHandler):
        def respond(self, code, payload, content_type='application/json; charset=utf-8'):
            body = json.dumps(payload, ensure_ascii=False).encode() if isinstance(payload,dict) else payload
            self.send_response(code)
            self.send_header('Content-Type',content_type)
            self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('X-Frame-Options','DENY')
            self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def authenticated(self):
            expected='Basic '+base64.b64encode(('admin:'+password).encode()).decode()
            if not hmac.compare_digest(self.headers.get('Authorization',''),expected):
                self.send_response(401)
                self.send_header('WWW-Authenticate','Basic realm="Smart Parking", charset="UTF-8"')
                self.send_header('Content-Length','0')
                self.end_headers()
                return False
            return True

        def do_GET(self):
            if not self.authenticated():
                return
            path=urlsplit(self.path).path
            if path=='/api/status':
                return self.respond(200,parking.snapshot())
            if path=='/camera/stream':
                return self.camera_stream()
            files={'/':('index.html','text/html; charset=utf-8'),
                   '/style.css':('style.css','text/css; charset=utf-8'),
                   '/ui.js':('ui.js','text/javascript; charset=utf-8')}
            files['/demo-paper.svg'] = ('demo-paper.svg', 'image/svg+xml; charset=utf-8')
            if path in files:
                name,mime=files[path]
                return self.respond(200,(ROOT/'static'/name).read_bytes(),mime)
            if path.startswith('/photos/'):
                name=path.removeprefix('/photos/')
                if len(name)==36 and name.endswith('.jpg') and all(c in '0123456789abcdef' for c in name[:-4]):
                    file=parking.photo_dir/name
                    if file.is_file():
                        return self.respond(200,file.read_bytes(),'image/jpeg')
            return self.respond(404,{'error':'Không tìm thấy'})

        def camera_stream(self):
            if parking.simulate:
                return self.respond(503,{'error':'Chế độ mô phỏng không có camera thật'})
            try:
                sequence,frame=parking.camera.frame(timeout=3)
            except RuntimeError as exc:
                return self.respond(503,{'error':str(exc)})
            self.send_response(200)
            self.send_header('Content-Type','multipart/x-mixed-replace; boundary=parkingframe')
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers()
            self.connection.settimeout(10)
            try:
                while not parking.stop.is_set():
                    self.wfile.write(b'--parkingframe\r\nContent-Type: image/jpeg\r\nContent-Length: '+str(len(frame)).encode()+b'\r\n\r\n'+frame+b'\r\n')
                    self.wfile.flush()
                    sequence,frame=parking.camera.frame(after=sequence,timeout=3)
            except (OSError,RuntimeError):
                pass
            self.close_connection=True

        def do_POST(self):
            if not self.authenticated():
                return
            # JSON-only mutations and same-origin checks prevent cross-site form writes.
            if self.headers.get('Content-Type','').split(';')[0]!='application/json':
                return self.respond(415,{'error':'Cần application/json'})
            origin=self.headers.get('Origin')
            if origin and urlsplit(origin).netloc!=self.headers.get('Host'):
                return self.respond(403,{'error':'Origin không hợp lệ'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=8192:
                    raise ValueError('Nội dung quá dài hoặc trống')
                data=json.loads(self.rfile.read(length))
                if not isinstance(data,dict):
                    raise ValueError('Cần JSON object')
                path=urlsplit(self.path).path
                if path=='/api/ocr/preview':
                    return self.respond(200,parking.preview_ocr())
                if path=='/api/ocr/mode':
                    return self.respond(200,parking.set_ocr_mode(data.get('mode')))
                if path=='/api/reset':
                    if data.get('confirm') is not True:
                        raise ValueError('Cần xác nhận reset toàn bộ dữ liệu.')
                    return self.respond(200,parking.reset_all())
                if path=='/api/history/clear':
                    if data.get('confirm') is not True:
                        raise ValueError('Cần xác nhận xóa lịch sử.')
                    return self.respond(200,parking.clear_history())
                if path=='/api/cards':
                    uid=parking.register_card(data['uid'],data['plate'],data.get('owner',''))
                    return self.respond(200,{'ok':True,'uid':uid})
                if path=='/api/settings':
                    parking.update_settings(data)
                    return self.respond(200,{'ok':True})
                if path=='/api/simulate' and parking.simulate:
                    return self.respond(200,parking.scan(data['uid'],simulated=True,plate=data.get('plate')))
                return self.respond(404,{'error':'Không tìm thấy'})
            except BlockingIOError as exc:
                return self.respond(409,{'error':str(exc)})
            except (ValueError,KeyError,TypeError) as exc:
                return self.respond(400,{'error':str(exc)})
            except Exception:
                logging.exception('API mutation failed')
                return self.respond(500,{'error':'Lỗi hệ thống. Xem nhật ký máy chủ.'})

        def log_message(self, fmt, *args):
            logging.info('%s '+fmt,self.address_string(),*args)

    return Handler


def main():
    parser=argparse.ArgumentParser(description='Smart Parking · RC522 + camera CSI + LCD + offline OCR')
    from plate_ocr import PlateOCR, parse_roi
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
    from lcd import ParkingLCD
    lcd = ParkingLCD(args.lcd_address) if args.lcd else None
    from audio import ParkingAudio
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


if __name__=='__main__':
    raise SystemExit(main())
