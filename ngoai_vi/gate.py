"""One gate worker: open, hold, close; confirm after closing PWM is off."""
from config.settings import peripherals as config, system
from concurrent.futures import Future
import logging
import threading
import time


class GateController:
    HOLD_SECONDS = config.GATE_HOLD_SECONDS

    def __init__(self, stop, update, factory):
        """Tạo hàng đợi Future và Event; chưa giữ GPIO hoặc chạy servo."""
        self.stop, self.update, self.factory = stop, update, factory
        self.requests = threading.Event()
        self.thread = None
        self.pending = []
        self.pending_lock = threading.Lock()

    def submit(self):
        """Đưa yêu cầu mở cửa vào worker và trả Future hoàn tất sau khi đóng xong."""
        completion = Future()
        with self.pending_lock:
            if self.stop.is_set():
                raise RuntimeError('Gate worker is stopping')
            self.pending.append(completion)
            self.requests.set()
        return completion

    def take_requests(self):
        """Lấy và xóa cả lô yêu cầu dưới một khóa để không mất tín hiệu mới."""
        with self.pending_lock:
            pending, self.pending = self.pending, []
            self.requests.clear()
        return pending

    @staticmethod
    def finish(completions, error=None):
        """Hoàn thành các Future chưa hủy bằng kết quả hoặc cùng một lỗi thiết bị."""
        for completion in completions:
            if not completion.done():
                if error is None:
                    completion.set_result(None)
                else:
                    completion.set_exception(error)

    def start(self):
        """Chỉ tạo một worker barrier cho controller này."""
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, name='parking-gate', daemon=True)
            self.thread.start()

    def close(self):
        """Đánh thức worker để dừng; không join chính luồng đang gọi close."""
        self.stop.set()
        self.requests.set()
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(timeout=system.THREAD_JOIN_SECONDS)

    def run(self):
        """Gộp yêu cầu khi cửa đang mở; yêu cầu mới kéo dài thời gian giữ cửa."""
        servo = None
        active = []
        try:
            while not self.stop.is_set():
                if not self.requests.wait(system.WORKER_POLL_SECONDS):
                    continue
                if self.stop.is_set():
                    break
                active = self.take_requests()
                if not active or all(c.cancelled() for c in active):
                    continue
                try:
                    if servo is None:
                        servo = self.factory()
                    self.update(servo=f'Đang mở cửa · GPIO{config.SERVO_PIN}', gate_open=None)
                    servo.set_open(True)
                    self.update(servo=f'Đã ra lệnh mở · chờ xe qua {self.HOLD_SECONDS:g} giây', gate_open=True)
                    deadline = time.monotonic() + self.HOLD_SECONDS
                    while not self.stop.is_set():
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        if self.requests.wait(min(system.WORKER_POLL_SECONDS, remaining)):
                            # Xe tiếp theo tới khi cửa mở: nối Future và tính lại thời điểm đóng.
                            active.extend(self.take_requests())
                            deadline = time.monotonic() + self.HOLD_SECONDS
                    if self.stop.is_set():
                        break
                    self.update(servo=f'Đang đóng cửa · GPIO{config.SERVO_PIN}', gate_open=None)
                    servo.set_open(False)
                    self.update(servo='Đã ra lệnh đóng · PWM tắt', gate_open=False)
                    logging.info('Servo GPIO%d: open / hold / close completed; PWM off', config.SERVO_PIN)
                    self.finish(active)
                    active = []
                except Exception as exc:
                    self.finish(active, exc)
                    active = []
                    logging.exception('Gate cycle; parking transaction remains saved')
                    self.update(servo=f'Lỗi servo GPIO{config.SERVO_PIN}: '+str(exc), gate_open=None)
                    if servo is not None:
                        try:
                            servo.close()
                        except Exception:
                            logging.exception('Release failed gate servo')
                        servo = None
        finally:
            for completion in active + self.take_requests():
                completion.cancel()
            if servo is not None:
                try:
                    servo.close()
                except Exception:
                    logging.exception('Release gate servo')
            self.update(gate_open=None)
