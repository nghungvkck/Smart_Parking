"""Native open-drain I2C for LCD on BCM20/SCL and BCM16/SDA."""
import ctypes
import errno
from pathlib import Path
import threading


class NativeI2C:
    def __init__(self):
        library = Path(__file__).resolve().parent/'hardware'/'parking-lcd-i2c.so'
        self.lib = ctypes.CDLL(str(library), use_errno=True)
        self.lib.lcd_i2c_open.argtypes = []
        self.lib.lcd_i2c_open.restype = ctypes.c_int
        self.lib.lcd_i2c_write.argtypes = [
            ctypes.c_int, ctypes.c_uint, ctypes.c_void_p, ctypes.c_size_t]
        self.lib.lcd_i2c_write.restype = ctypes.c_int
        self.lib.lcd_i2c_close.argtypes = [ctypes.c_int]
        self.lib.lcd_i2c_close.restype = ctypes.c_int
        self._lock = threading.Lock()
        self.handle = self.lib.lcd_i2c_open()
        if self.handle < 0:
            code = ctypes.get_errno() or errno.EIO
            raise OSError(code, 'Cannot claim LCD GPIO16/20')

    def try_lock(self):
        return self._lock.acquire(blocking=False)

    def unlock(self):
        self._lock.release()

    def writeto(self, address, buffer):
        if self.handle < 0:
            raise OSError(errno.EBADF, 'LCD I2C is closed')
        data = bytes(buffer)
        payload = ctypes.create_string_buffer(data)
        if self.lib.lcd_i2c_write(self.handle, address, payload, len(data)) < 0:
            code = ctypes.get_errno() or errno.EIO
            raise OSError(code, 'LCD I2C transfer failed')

    def scan(self):
        addresses = []
        for address in (*range(0x20, 0x28), *range(0x38, 0x40)):
            try:
                self.writeto(address, b'')
            except OSError as exc:
                if exc.errno != errno.ENXIO:
                    raise
            else:
                addresses.append(address)
        return addresses

    def deinit(self):
        if self.handle >= 0:
            handle, self.handle = self.handle, -1
            self.lib.lcd_i2c_close(handle)
