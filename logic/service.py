"""Điều phối lượt xe: SQLite xác nhận dữ liệu trước khi chạy các đầu ra ngoại vi."""
from config.settings import parking as config, camera as camera_config, peripherals, system
from concurrent.futures import Future, TimeoutError as CompletionTimeout
from collections import deque
import logging
import math
import statistics
import threading
import time

from logic.core import normalize_uid
from logic.plate_ocr import plate_key
from ngoai_vi.gate import GateController
from ngoai_vi.hardware import Camera, CardLatch, NFC, GateServo
from ngoai_vi.distance import DistanceSensor


class Parking:
    SERVO_TO_IDLE_SECONDS = config.SERVO_TO_IDLE_SECONDS
    DISTANCE_THRESHOLD_CM = config.DISTANCE_THRESHOLD_CM
    DISTANCE_MAX_AGE_SECONDS = config.DISTANCE_MAX_AGE_SECONDS

    def __init__(self, ledger, photo_dir, simulate=False, lcd=None, servo_enabled=False, audio=None,
                 distance_enabled=False, ocr=None, camera_fps=camera_config.FPS, camera_quality=camera_config.JPEG_QUALITY):
        """Tạo trạng thái và khóa; chưa mở thiết bị cho đến khi start chạy worker."""
        self.ledger, self.photo_dir, self.simulate = ledger, photo_dir, simulate
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.scan_lock = threading.Lock()
        self.threads = []
        self.camera=Camera(photo_dir, framerate=camera_fps, quality=camera_quality)
        self.ocr = None if simulate else ocr
        self.audio = None if simulate else audio
        self.lcd = None if simulate else lcd
        self.servo_enabled = servo_enabled
        self.distance_enabled = distance_enabled and not simulate
        self._lcd_distance_at = None
        self._lcd_distance_missing = True
        self.gate = (GateController(self.stop, self.update, lambda: GateServo())
                     if servo_enabled and not simulate else None)
        self.state = dict(mode='Mô phỏng' if simulate else 'Phần cứng',
                          nfc='Chờ khởi tạo', camera='Chưa kiểm tra',
                          servo=f'Chờ quẹt thẻ hợp lệ · GPIO{peripherals.SERVO_PIN}' if servo_enabled else 'Tạm tắt',
                          audio='Chờ khởi tạo' if self.audio else 'Tạm tắt',
                          gate_open=None,
                          last_uid='', last_event=None, reset_version=0)
        self.state.update(workflow='registered_and_visitor', registration_required=False, ocr_required=False)
        self.state.update(ocr_enabled=self.ocr is not None, ocr_busy=False,
                          ocr_mode='scan' if self.ocr is not None else 'manual',
                          ocr_config=self.ocr.config() if self.ocr is not None else None,
                          ocr_status='Chờ đọc biển số' if self.ocr else 'Chưa bật OCR',
                          last_ocr=None)
        if simulate:
            self.state.update(nfc='Mô phỏng',camera='Mô phỏng',servo='Mô phỏng')
        if self.distance_enabled:
            self.publish_distance(None, 'Đang kết nối cảm biến')

    def publish_distance(self, cm, status):
        """Cập nhật số đo và LCD; giới hạn nhịp ghi LCD nhưng báo mất tín hiệu ngay."""
        self.update(distance_cm=cm, distance_status=status,
                    distance_updated=time.time() if cm is not None else None)
        if self.lcd is not None:
            now = time.monotonic()
            missing = cm is None
            if (self._lcd_distance_at is None or missing != self._lcd_distance_missing
                    or now - self._lcd_distance_at >= config.LCD_DISTANCE_INTERVAL):
                self.lcd.set_distance(cm, status)
                self._lcd_distance_at = now
                self._lcd_distance_missing = missing

    def distance_allows_scan(self):
        """Chỉ chấp nhận khoảng cách hữu hạn, đủ gần và còn trong thời hạn đo."""
        with self.lock:
            cm = self.state.get('distance_cm')
            updated = self.state.get('distance_updated')
        return (type(cm) in (int, float) and math.isfinite(cm)
                and peripherals.DISTANCE_MIN_CM <= cm < self.DISTANCE_THRESHOLD_CM
                and type(updated) in (int, float)
                and 0 <= time.time() - updated <= self.DISTANCE_MAX_AGE_SECONDS)

    def update(self, **values):
        """Gộp thay đổi trạng thái dưới khóa để các worker không ghi đè lẫn nhau."""
        with self.lock:
            self.state.update(values)

    def snapshot(self):
        """Chụp trạng thái cho web và ẩn số đo cũ mà không sửa dữ liệu trong worker."""
        with self.lock:
            state = dict(self.state)
            state['camera_live']=self.camera.ready and not self.simulate
        if self.distance_enabled and state.get('distance_cm') is not None:
            if time.time() - state['distance_updated'] > self.DISTANCE_MAX_AGE_SECONDS:
                state.update(distance_cm=None, distance_status='Dữ liệu đã cũ')
        return dict(self.ledger.snapshot(), hardware=state, server_time=time.time())

    def wait_output(self, completion, timeout, label):
        """Đợi Future theo từng khoảng ngắn để timeout và tín hiệu dừng có hiệu lực."""
        deadline = time.monotonic() + timeout
        while not self.stop.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                completion.cancel()
                raise TimeoutError(label + ' completion timed out')
            try:
                completion.result(timeout=min(system.WORKER_POLL_SECONDS, remaining))
                return
            except CompletionTimeout:
                if completion.done():
                    raise
                continue
        completion.cancel()
        raise RuntimeError(label + ' interrupted by shutdown')

    def wait_delay(self, seconds, label):
        """Đợi khoảng giữ LCD, đồng thời cho phép dừng chương trình ngay."""
        if self.stop.wait(seconds):
            raise RuntimeError(label + ' interrupted by shutdown')

    def scan(self, uid, simulated=False, plate=None):
        """Xử lý trọn lượt dưới scan_lock: chụp/OCR, commit SQLite, LCD, loa, servo."""
        uid = normalize_uid(uid)
        with self.scan_lock:
            self.update(last_uid=uid, last_ocr=None)
            if self.distance_enabled and not simulated and not self.distance_allows_scan():
                result = dict(ok=False, reason='distance_required', uid=uid, time=time.time(),
                              message=f'Đưa xe đến gần cảm biến dưới {self.DISTANCE_THRESHOLD_CM:g} cm, rút thẻ rồi quẹt lại.')
                self.update(last_event=result)
                return result
            photo, ocr, warnings = None, None, []
            try:
                candidate = plate if isinstance(plate, str) else None
                if not (simulated or self.simulate):
                    automatic = self.ocr is not None and self.state['ocr_mode'] == 'scan'
                    try:
                        photo = self.camera.capture(fresh=True) if automatic else self.camera.capture()
                        self.update(camera='Hoạt động · Trực tiếp')
                    except Exception as exc:
                        self.update(camera=str(exc))
                        warnings.append('Camera: '+str(exc))
                    # Chốt giờ sau chụp nhưng trước OCR để độ trễ OCR không tăng phí.
                    scan_time = time.time()
                    if automatic:
                        try:
                            ocr = (dict(self.read_plate(self.photo_dir/photo)) if photo else
                                   dict(status='error', plate=None, raw='', confidence=None, seconds=0,
                                        match=None, message='Camera không có ảnh để OCR'))
                        except Exception as exc:
                            ocr = dict(status='error', plate=None, raw='', confidence=None, seconds=0,
                                       match=None, message=str(exc))
                        ocr.update(source='scan', photo=photo, uid=uid)
                        candidate = ocr.get('plate') or (ocr.get('raw') if ocr.get('status') in
                                                       ('unreadable', 'low_confidence') else None)
                        if ocr.get('status') != 'ok':
                            warnings.append('OCR chưa xác nhận biển số; lượt xe xử lý theo thẻ.')
                else:
                    # Chốt giờ sau chụp nhưng trước OCR để độ trễ OCR không tăng phí.
                    scan_time = time.time()
                if self.stop.is_set():
                    raise ValueError('Ứng dụng đang dừng; chưa ghi lượt xe.')
                result = self.ledger.scan_card(uid, candidate, photo, now=scan_time)
                if ocr is not None:
                    match = (plate_key(ocr['plate']) == plate_key(result['plate'])
                             if ocr.get('status') == 'ok' and ocr.get('plate') else None)
                    ocr.update(action=result['action'], match=match, accepted=True,
                               card_type=result['card_type'])
                    if match is False:
                        warnings.append('OCR khác biển số lưu; lượt xe xử lý theo thẻ.')
                    result['ocr'] = ocr
                    self.update(last_ocr=ocr, ocr_status=ocr['message'])
                result.update(ok=True, warning='; '.join(warnings), gate_open=None,
                              gate_command_ok=None, time=time.time())
            except Exception as exc:
                if photo:
                    try:
                        (self.photo_dir/photo).unlink(missing_ok=True)
                    except OSError:
                        logging.exception('Cannot remove rejected scan photo')
                if ocr is None and not (simulated or self.simulate):
                    ocr = dict(status='error', plate=None, raw='', confidence=None, seconds=0,
                               match=None, message=str(exc), source='scan', uid=uid)
                result = dict(ok=False, message=str(exc), uid=uid, time=time.time())
                if ocr is not None:
                    ocr.update(photo=None, accepted=False, rejection_reason=str(exc))
                    if ocr.get('status') == 'ok':
                        ocr['match'] = False
                    result['ocr'] = ocr
                    self.update(last_ocr=ocr, ocr_status=ocr['message'])
            self.update(last_event=result)
            # Capacity/shutdown errors never announce a transaction or operate the gate.
            if not result.get('ok'):
                return result
            # Future riêng giữ LCD qua toàn bộ chuỗi loa/servo, không chỉ lần ghi đầu tiên.
            lcd_release = (Future() if self.lcd is not None and result.get('ok')
                           and not (simulated or self.simulate)
                           and (self.audio is not None or self.gate is not None) else None)
            try:
                # Dữ liệu đã commit; lỗi đầu ra chỉ thêm cảnh báo và chặn bước mở cửa.
                outputs_ok = True
                if self.lcd is not None:
                    try:
                        shown = (self.lcd.submit(result, hold_until=lcd_release)
                                 if lcd_release is not None else self.lcd.submit(result))
                        self.wait_output(shown, config.LCD_COMPLETION_TIMEOUT, 'LCD')
                    except Exception as exc:
                        outputs_ok = False
                        logging.exception('LCD sequence failed; parking transaction remains saved')
                        result['warning'] = '; '.join(filter(None, (result.get('warning'), 'LCD: '+str(exc))))
                if outputs_ok and self.audio is not None and not simulated:
                    try:
                        self.wait_output(self.audio.submit(result), config.AUDIO_COMPLETION_TIMEOUT, 'Audio')
                    except Exception as exc:
                        outputs_ok = False
                        logging.exception('Audio sequence failed; parking transaction remains saved')
                        self.update(audio='Lỗi âm thanh: '+str(exc))
                        result['warning'] = '; '.join(filter(None, (result.get('warning'), 'Audio: '+str(exc))))
                if self.gate is not None and result.get('ok') and not (simulated or self.simulate):
                    result['gate_queued'] = False
                    if outputs_ok:
                        try:
                            completion = self.gate.submit()
                            result['gate_queued'] = True
                            self.wait_output(completion, config.GATE_COMPLETION_TIMEOUT, 'Servo')
                            result['gate_command_ok'] = True
                        except Exception as exc:
                            result['gate_command_ok'] = False
                            logging.exception('Gate cycle sequence failed; parking transaction remains saved')
                            result['warning'] = '; '.join(filter(None, (result.get('warning'), str(exc))))
                            self.update(servo='Lỗi hàng đợi servo: '+str(exc), gate_open=None)
                    else:
                        self.update(servo='Chưa mở cửa: LCD hoặc loa chưa hoàn tất', gate_open=None)
                if lcd_release is not None and result.get('gate_command_ok'):
                    self.wait_delay(self.SERVO_TO_IDLE_SECONDS, 'After servo')
                return result
            finally:
                if lcd_release is not None and not lcd_release.done():
                    lcd_release.set_result(None)

    def read_plate(self, image):
        """Đánh dấu OCR bận và luôn trả về trạng thái rảnh, kể cả khi OCR lỗi."""
        self.update(ocr_busy=True, ocr_status='Đang đọc biển số…')
        try:
            return self.ocr.recognize(image, self.stop)
        finally:
            self.update(ocr_busy=False)

    def set_ocr_mode(self, mode):
        """Chỉ cho chế độ scan; không đổi trạng thái khi lượt xe/OCR khác đang chạy."""
        if self.ocr is None:
            raise ValueError('Chạy ứng dụng với --ocr để bật đọc biển số')
        if not self.scan_lock.acquire(blocking=False):
            raise BlockingIOError('Đang xử lý lượt xe hoặc OCR; vui lòng chờ')
        try:
            if mode != 'scan':
                raise ValueError('Chế độ OCR không hợp lệ; dùng scan hoặc nút Chụp & đọc thử.')
            self.update(ocr_mode='scan', last_ocr=None, ocr_status='Chờ quẹt thẻ để đọc biển số')
            return dict(ok=True, mode='scan')
        finally:
            self.scan_lock.release()

    def preview_ocr(self):
        """Use the shared camera, no ledger mutations or hardware outputs."""
        if self.ocr is None:
            raise ValueError('Chạy ứng dụng với --ocr để bật đọc biển số')
        if not self.scan_lock.acquire(blocking=False):
            raise BlockingIOError('Đang xử lý lượt xe hoặc OCR; vui lòng chờ')
        try:
            try:
                _, frame = self.camera.frame(timeout=system.STREAM_FRAME_TIMEOUT)
                result = self.read_plate(frame)
            except RuntimeError as exc:
                result = dict(status='error', plate=None, raw='', confidence=None,
                              seconds=0, match=None, message=str(exc))
            result.update(source='preview', photo=None)
            self.update(last_ocr=result, ocr_status=result['message'])
            return dict(ok=result['status'] == 'ok', ocr=result, message=result['message'])
        finally:
            self.scan_lock.release()

    def register_card(self, uid, plate, owner=''):
        """Chặn đăng ký chen ngang quá trình ghi lượt hoặc reset dữ liệu."""
        if not self.scan_lock.acquire(blocking=False):
            raise BlockingIOError('Đang xử lý lượt xe hoặc dữ liệu; vui lòng chờ.')
        try:
            return self.ledger.register(uid, plate, owner)
        finally:
            self.scan_lock.release()

    def update_settings(self, data):
        """Không thay biểu phí và sức chứa giữa lúc một lượt xe đang được xử lý."""
        if not self.scan_lock.acquire(blocking=False):
            raise BlockingIOError('Đang xử lý lượt xe hoặc dữ liệu; vui lòng chờ.')
        try:
            self.ledger.update_settings(data)
        finally:
            self.scan_lock.release()

    def reset_all(self):
        """Reset SQLite trước, rồi xóa ảnh hợp lệ và cache; giữ tài khoản đăng nhập."""
        if not self.scan_lock.acquire(blocking=False):
            raise BlockingIOError('Đang xử lý lượt xe hoặc OCR; chưa thể reset.')
        try:
            if self.stop.is_set():
                raise BlockingIOError('Ứng dụng đang dừng; chưa thể reset.')
            counts = self.ledger.reset_all()
            failed = 0
            # Include abandoned captures, but only application-generated names.
            try:
                photos = list(self.photo_dir.glob('*.jpg'))
            except OSError:
                photos = []
                failed += 1
                logging.exception('List reset photos')
            for path in photos:
                name = path.name
                if not (len(name) == 36 and all(c in '0123456789abcdef' for c in name[:-4])):
                    continue
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    failed += 1
                    logging.exception('Remove reset photo')
            with self.lock:
                self.state.update(last_uid='', last_event=None, last_ocr=None, ocr_busy=False,
                                  ocr_status='Chờ đọc biển số' if self.ocr else 'Chưa bật OCR',
                                  reset_version=self.state['reset_version']+1)
            return dict(ok=True, deleted=counts,
                        warning='Chưa xóa được một số ảnh; có thể bấm Reset lại.' if failed else '')
        finally:
            self.scan_lock.release()

    def clear_history(self):
        """Xóa lượt đã ra và ảnh không còn tham chiếu; giữ thẻ và xe đang đỗ."""
        with self.scan_lock:
            deleted, photos = self.ledger.clear_history()
            failed = 0
            for name in photos:
                # Only application-generated photo filenames can be removed.
                if not (len(name) == 36 and name.endswith('.jpg') and
                        all(c in '0123456789abcdef' for c in name[:-4])):
                    continue
                try:
                    (self.photo_dir/name).unlink(missing_ok=True)
                except OSError:
                    failed += 1
                    logging.exception('Remove cleared history photo')
            self.update(last_event=None)
            return dict(ok=True, deleted=deleted,
                        warning=f'Có {failed} ảnh chưa xóa được.' if failed else '')

    def close(self):
        """Báo dừng rồi chờ scan_lock trước khi giải phóng worker barrier."""
        self.stop.set()
        with self.scan_lock:
            if self.gate is not None:
                self.gate.close()

    def start(self):
        """Mỗi loại thiết bị chỉ có một worker; mô phỏng không mở bất kỳ GPIO nào."""
        if self.simulate:
            return
        if self.gate is not None:
            self.gate.start()
        targets = [self.nfc_loop, self.camera_loop]
        if self.distance_enabled:
            targets.append(self.distance_loop)
        if self.lcd is not None:
            targets.append(lambda: self.lcd.run(self.stop))
        if self.audio is not None:
            targets.append(lambda: self.audio.run(self.stop, self.update))
        for target in targets:
            t=threading.Thread(target=target,daemon=True)
            t.start()
            self.threads.append(t)

    def distance_loop(self):
        """Lọc trung vị số đo; xóa mẫu cũ khi ECHO lỗi và thử nối lại sau sự cố."""
        while not self.stop.is_set():
            device = None
            try:
                device = DistanceSensor()
                samples = deque(maxlen=peripherals.DISTANCE_SAMPLE_COUNT)
                while not self.stop.is_set():
                    try:
                        cm = device.read(self.stop)
                    except (TimeoutError, ValueError) as exc:
                        samples.clear()
                        self.publish_distance(None, str(exc))
                    else:
                        samples.append(cm)
                        self.publish_distance(round(statistics.median(samples), 1),
                                              'Đang đo · HC-SR04')
                    self.stop.wait(peripherals.DISTANCE_SAMPLE_INTERVAL)
            except Exception as exc:
                if not self.stop.is_set():
                    logging.exception('Distance sensor')
                    self.publish_distance(None, 'Lỗi cảm biến: ' + str(exc))
            finally:
                if device is not None:
                    try:
                        device.close()
                    except Exception:
                        logging.exception('Release distance sensor')
            self.stop.wait(system.DEVICE_RETRY_SECONDS)

    def camera_loop(self):
        """Dùng một luồng camera cho cả web trực tiếp và chụp ảnh quẹt thẻ."""
        self.camera.run(self.stop,self.update)

    def nfc_loop(self):
        """Đọc UID qua chốt chống quẹt lặp; luôn đóng đầu đọc trước khi nối lại."""
        while not self.stop.is_set():
            device=None
            try:
                device=NFC()
                self.update(nfc=f'Hoạt động · RC522 · 0x{device.device.chip_version:02X}')
                latch=CardLatch()
                while not self.stop.is_set():
                    uid=latch.update(device.read())
                    if uid:
                        self.scan(uid)
                    self.stop.wait(peripherals.NFC_POLL_SECONDS)
            except Exception as exc:
                logging.exception('NFC reader')
                self.update(nfc=str(exc))
            finally:
                if device:
                    device.close()
            self.stop.wait(system.DEVICE_RETRY_SECONDS)
