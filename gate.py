"""One gate worker: open, hold, close; confirm after closing PWM is off."""
from concurrent.futures import Future
import logging
import threading
import time


class GateController:
    HOLD_SECONDS = 3.0

    def __init__(self, stop, update, factory):
        self.stop, self.update, self.factory = stop, update, factory
        self.requests = threading.Event()
        self.thread = None
        self.pending = []
        self.pending_lock = threading.Lock()

    def submit(self):
        completion = Future()
        with self.pending_lock:
            if self.stop.is_set():
                raise RuntimeError('Gate worker is stopping')
            self.pending.append(completion)
            self.requests.set()
        return completion

    def take_requests(self):
        with self.pending_lock:
            pending, self.pending = self.pending, []
            self.requests.clear()
        return pending

    @staticmethod
    def finish(completions, error=None):
        for completion in completions:
            if not completion.done():
                if error is None:
                    completion.set_result(None)
                else:
                    completion.set_exception(error)

    def start(self):
        if self.thread is None:
            self.thread = threading.Thread(target=self.run, name='parking-gate', daemon=True)
            self.thread.start()

    def close(self):
        self.stop.set()
        self.requests.set()
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(timeout=2)

    def run(self):
        servo = None
        active = []
        try:
            while not self.stop.is_set():
                if not self.requests.wait(.1):
                    continue
                if self.stop.is_set():
                    break
                active = self.take_requests()
                if not active or all(c.cancelled() for c in active):
                    continue
                try:
                    if servo is None:
                        servo = self.factory()
                    self.update(servo='Đang mở cửa · GPIO27', gate_open=None)
                    servo.set_open(True)
                    self.update(servo='Đã ra lệnh mở · chờ xe qua 3 giây', gate_open=True)
                    deadline = time.monotonic() + self.HOLD_SECONDS
                    while not self.stop.is_set():
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        if self.requests.wait(min(.1, remaining)):
                            active.extend(self.take_requests())
                            deadline = time.monotonic() + self.HOLD_SECONDS
                    if self.stop.is_set():
                        break
                    self.update(servo='Đang đóng cửa · GPIO27', gate_open=None)
                    servo.set_open(False)
                    self.update(servo='Đã ra lệnh đóng · PWM tắt', gate_open=False)
                    logging.info('Servo GPIO27: open / hold / close completed; PWM off')
                    self.finish(active)
                    active = []
                except Exception as exc:
                    self.finish(active, exc)
                    active = []
                    logging.exception('Gate cycle; parking transaction remains saved')
                    self.update(servo='Lỗi servo GPIO27: '+str(exc), gate_open=None)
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
