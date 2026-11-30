"""Native open-drain I2C for LCD on BCM20/SCL and BCM16/SDA."""
from config.settings import lcd as config, paths
import ctypes
import errno
import threading


class NativeI2C:
    def __init__(self):
        """Khai báo ABI ctypes rồi giữ handle GPIO native; không mở thêm bus Blinka."""
        library = paths.LCD_LIBRARY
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
            raise OSError(code, f'Cannot claim LCD GPIO{config.SDA_BCM}/{config.SCL_BCM}')

    def try_lock(self):
        """Thử lấy khóa bus không chặn để bên gọi tự áp dụng deadline."""
        return self._lock.acquire(blocking=False)

    def unlock(self):
        """Trả khóa sau khi người dùng bus hoàn tất."""
        self._lock.release()

    def writeto(self, address, buffer):
        """Truyền một payload và chuyển errno native thành OSError của Python."""
        if self.handle < 0:
            raise OSError(errno.EBADF, 'LCD I2C is closed')
        data = bytes(buffer)
        payload = ctypes.create_string_buffer(data)
        if self.lib.lcd_i2c_write(self.handle, address, payload, len(data)) < 0:
            code = ctypes.get_errno() or errno.EIO
            raise OSError(code, 'LCD I2C transfer failed')

    def scan(self):
        """Chỉ dò các địa chỉ PCF8574; bỏ qua NACK, giữ lỗi bus thật cho bên gọi."""
        addresses = []
        for address in config.ADDRESSES:
            try:
                self.writeto(address, b'')
            except OSError as exc:
                if exc.errno != errno.ENXIO:
                    raise
            else:
                addresses.append(address)
        return addresses

    def deinit(self):
        """Đóng handle một lần để tránh đóng nhầm descriptor đã được hệ thống tái dùng."""
        if self.handle >= 0:
            handle, self.handle = self.handle, -1
            self.lib.lcd_i2c_close(handle)
