"""UID-only MFRC522 reader, software SPI on BCM26/13/22, CS6, RST5.

Register protocol: NXP MFRC522 datasheet rev 3.9, sections 8.1.2 and 9.
No tag memory writes. Multiple simultaneous cards are rejected.
"""
from config.settings import peripherals as config
from contextlib import ExitStack
from functools import reduce
import logging
import time


def crc_a(data):
    """Tính CRC_A theo ISO14443-A cho khung SELECT và HALT."""
    crc = 0x6363
    for value in data:
        crc ^= value
        for _ in range(8):
            crc = (crc >> 1) ^ (0x8408 if crc & 1 else 0)
    return bytes((crc & 255, crc >> 8))


class RC522:
    def __init__(self):
        """Giữ SPI/reset trong ExitStack; kiểm tra thanh ghi trước khi bật RF."""
        import board
        import adafruit_bitbangio
        from digitalio import DigitalInOut
        from adafruit_bus_device.spi_device import SPIDevice

        with ExitStack() as resources:
            spi = adafruit_bitbangio.SPI(clock=getattr(board, f'D{config.RC522_SCK}'), MOSI=getattr(board, f'D{config.RC522_MOSI}'),
                                        MISO=getattr(board, f'D{config.RC522_MISO}'))
            resources.callback(spi.deinit)
            cs = DigitalInOut(getattr(board, f'D{config.RC522_CS}'))
            resources.callback(cs.deinit)
            cs.switch_to_output(value=True)
            self.reset = DigitalInOut(getattr(board, f'D{config.RC522_RST}'))
            resources.callback(self.reset.deinit)
            self.reset.switch_to_output(value=False)
            time.sleep(config.RC522_RESET_LOW_SECONDS)
            self.reset.value = True
            time.sleep(config.RC522_RESET_SETTLE_SECONDS)
            self.bus = SPIDevice(spi, cs, baudrate=config.RC522_BAUDRATE, polarity=0, phase=0)
            versions = [self._read_reg(0x37) for _ in range(3)]
            if len(set(versions)) != 1 or versions[0] in (0, 0xFF):
                raise RuntimeError('RC522 không phản hồi đúng: VersionReg=' +
                                   '/'.join(f'0x{x:02X}' for x in versions))
            self.chip_version = versions[0]
            # Clones may report a different version. Verify the register bus
            # independently instead of accepting an arbitrary MISO value.
            original = self._read_reg(0x2D)
            try:
                for value in (0x55, 0xAA):
                    self._write_reg(0x2D, value)
                    if self._read_reg(0x2D) != value:
                        raise RuntimeError('RC522 SPI register verification failed')
            finally:
                self._write_reg(0x2D, original)
            if self.chip_version not in (0x91, 0x92, 0x88):
                logging.warning('RC522 nonstandard VersionReg=0x%02X; SPI verified',
                                self.chip_version)
            self.version = (0x52, versions[0] >> 4, versions[0] & 15)
            self._write_reg(0x01, 0x0F)
            time.sleep(config.RC522_RESET_SETTLE_SECONDS)
            deadline = time.monotonic() + config.RC522_RESET_TIMEOUT
            while self._read_reg(0x01) & 0x10:
                if time.monotonic() >= deadline:
                    raise RuntimeError('RC522 reset timeout')
                time.sleep(config.RC522_RESET_POLL_SECONDS)
            # Thanh ghi/bit bên dưới là giao thức MFRC522, không phải tham số chỉnh hoạt động.
            for reg, value in ((0x12, 0), (0x13, 0), (0x24, 0x26),
                               (0x2A, 0x80), (0x2B, 0xA9),
                               (0x2C, 0x03), (0x2D, 0xE8),
                               (0x15, 0x40), (0x11, 0x3D)):
                self._write_reg(reg, value)
            self._write_reg(0x14, self._read_reg(0x14) | 3)
            self.resources = resources.pop_all()

    def _write_reg(self, reg, value):
        """Đóng gói địa chỉ ghi MFRC522 và giữ CS qua context SPIDevice."""
        with self.bus as spi:
            spi.write(bytes(((reg << 1) & 0x7E, value & 255)))

    def _read_reg(self, reg):
        """Đặt bit đọc trong địa chỉ và lấy một byte thanh ghi qua SPI."""
        result = bytearray(1)
        with self.bus as spi:
            spi.write(bytes((0x80 | ((reg << 1) & 0x7E),)))
            spi.readinto(result)
        return result[0]

    def _exchange(self, data, bits=0):
        """Chạy Transceive có deadline; luôn trả FIFO/framing về trạng thái nghỉ."""
        self._write_reg(0x01, 0)       # Idle before replacing FIFO.
        self._write_reg(0x04, 0x7F)    # Clear pending IRQs.
        self._write_reg(0x0A, 0x80)
        self._write_reg(0x0D, bits)
        for value in data:
            self._write_reg(0x09, value)
        self._write_reg(0x01, 0x0C)
        self._write_reg(0x0D, bits | 0x80)
        try:
            deadline = time.monotonic() + config.RC522_EXCHANGE_TIMEOUT
            while True:
                irq = self._read_reg(0x04)
                if irq & 0x30:
                    break
                if irq & 1 or time.monotonic() >= deadline:
                    return None
                time.sleep(config.RC522_EXCHANGE_POLL_SECONDS)
            if self._read_reg(0x06) & 0x1B:
                return None
            count = self._read_reg(0x0A)
            if not 1 <= count <= 64:
                return None
            last = self._read_reg(0x0C) & 7
            response = bytes(self._read_reg(0x09) for _ in range(count))
            return response, (count - 1) * 8 + (last or 8)
        finally:
            self._write_reg(0x0D, 0)
            self._write_reg(0x01, 0)

    def read(self):
        # Wake halted cards too, so CardLatch sees a held card continuously.
        """Đọc UID 4/7/10 byte theo cascade, xác minh BCC/CRC và HALT khi xong."""
        self._write_reg(0x08, self._read_reg(0x08) & ~0x08)
        self._write_reg(0x0E, self._read_reg(0x0E) & ~0x80)
        answer = self._exchange(b'\x52', bits=7)
        if answer is None or answer[1] != 16:
            return None
        uid = bytearray()
        try:
            for level, command in enumerate((0x93, 0x95, 0x97)):
                answer = self._exchange(bytes((command, 0x20)))
                if answer is None or answer[1] != 40:
                    return None
                block = answer[0]
                if len(block) != 5 or reduce(int.__xor__, block) != 0:
                    return None
                select = bytes((command, 0x70)) + block
                answer = self._exchange(select + crc_a(select))
                if answer is None or answer[1] != 24 or len(answer[0]) != 3:
                    return None
                sak = answer[0]
                if crc_a(sak[:1]) != sak[1:]:
                    return None
                cascade = bool(sak[0] & 4)
                if cascade:
                    if level == 2 or block[0] != 0x88:
                        return None
                    uid.extend(block[1:4])
                else:
                    uid.extend(block[:4])
                    return bytes(uid).hex().upper()
            return None
        finally:
            halt = b'\x50\x00'
            self._exchange(halt + crc_a(halt))

    def close(self):
        """Thu hồi SPI, CS và reset theo thứ tự ngược lúc khởi tạo."""
        self.resources.close()
