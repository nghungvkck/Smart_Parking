"""Authenticated HTTP routes and camera streaming."""
from config.settings import paths, system
from config.settings import public_config
import base64
import hmac
import json
import logging
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

STATIC_DIR = paths.STATIC_DIR

def make_handler(parking, password):
    """Gắn handler HTTP với đúng phiên Parking và mật khẩu của lần chạy này."""
    class Handler(BaseHTTPRequestHandler):
        def respond(self, code, payload, content_type='application/json; charset=utf-8'):
            """Mã hóa JSON UTF-8 và đặt header chống cache, nhúng trang và đoán MIME."""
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
            """Kiểm tra Basic Auth bằng so sánh hằng thời gian trước mọi tuyến HTTP."""
            expected='Basic '+base64.b64encode((system.ADMIN_USERNAME+':'+password).encode()).decode()
            if not hmac.compare_digest(self.headers.get('Authorization',''),expected):
                self.send_response(401)
                self.send_header('WWW-Authenticate','Basic realm="Smart Parking", charset="UTF-8"')
                self.send_header('Content-Length','0')
                self.end_headers()
                return False
            return True

        def do_GET(self):
            """Chỉ phục vụ tuyến cho phép; ảnh phải có tên UUID do ứng dụng tạo."""
            if not self.authenticated():
                return
            path=urlsplit(self.path).path
            if path=='/config.js':
                body = 'const PARKING_UI = Object.freeze(' + json.dumps(public_config(), ensure_ascii=False) + ');'
                return self.respond(200, body.encode(), 'text/javascript; charset=utf-8')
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
                return self.respond(200,(STATIC_DIR/name).read_bytes(),mime)
            if path.startswith('/photos/'):
                name=path.removeprefix('/photos/')
                if len(name)==36 and name.endswith('.jpg') and all(c in '0123456789abcdef' for c in name[:-4]):
                    file=parking.photo_dir/name
                    if file.is_file():
                        return self.respond(200,file.read_bytes(),'image/jpeg')
            return self.respond(404,{'error':'Không tìm thấy'})

        def camera_stream(self):
            """Gửi MJPEG từ camera dùng chung; ngắt khi client đóng hoặc frame bị cũ."""
            if parking.simulate:
                return self.respond(503,{'error':'Chế độ mô phỏng không có camera thật'})
            try:
                sequence,frame=parking.camera.frame(timeout=system.STREAM_FRAME_TIMEOUT)
            except RuntimeError as exc:
                return self.respond(503,{'error':str(exc)})
            self.send_response(200)
            self.send_header('Content-Type','multipart/x-mixed-replace; boundary=parkingframe')
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers()
            self.connection.settimeout(system.STREAM_SOCKET_TIMEOUT)
            try:
                while not parking.stop.is_set():
                    self.wfile.write(b'--parkingframe\r\nContent-Type: image/jpeg\r\nContent-Length: '+str(len(frame)).encode()+b'\r\n\r\n'+frame+b'\r\n')
                    self.wfile.flush()
                    sequence,frame=parking.camera.frame(after=sequence,timeout=system.STREAM_FRAME_TIMEOUT)
            except (OSError,RuntimeError):
                pass
            self.close_connection=True

        def do_POST(self):
            """Kiểm tra JSON, Origin và kích thước trước khi chuyển lệnh sang nghiệp vụ."""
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
                if not 0<length<=system.MAX_REQUEST_BYTES:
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
            """Đưa log HTTP vào cùng nhật ký với các worker ngoại vi."""
            logging.info('%s '+fmt,self.address_string(),*args)

    return Handler

