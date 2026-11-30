import unittest
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch
from ngoai_vi.rc522 import RC522, crc_a


class WiringTests(unittest.TestCase):
    def test_pins_register_verification_and_release(self):
        board = SimpleNamespace(D26=26, D13=13, D22=22, D6=6, D5=5)
        spi = Mock()
        bitbang = SimpleNamespace(SPI=Mock(return_value=spi))
        cs, reset = Mock(), Mock()
        digital = SimpleNamespace(DigitalInOut=Mock(side_effect=[cs, reset]))
        bus_device = SimpleNamespace(SPIDevice=Mock())
        registers = {0x37: 0x92}
        def write(device, reg, value):
            registers[reg] = value
        def read(device, reg):
            return registers.get(reg, 0)
        modules = {'board': board, 'adafruit_bitbangio': bitbang,
                   'digitalio': digital,
                   'adafruit_bus_device': SimpleNamespace(),
                   'adafruit_bus_device.spi_device': bus_device}
        with patch.dict(sys.modules, modules), patch.object(RC522, '_read_reg', read), \
                patch.object(RC522, '_write_reg', write), patch('ngoai_vi.rc522.time.sleep'):
            reader = RC522()
            self.assertEqual(reader.chip_version, 0x92)
            reader.close()
        bitbang.SPI.assert_called_once_with(clock=26, MOSI=13, MISO=22)
        self.assertEqual(digital.DigitalInOut.call_args_list[0].args, (6,))
        self.assertEqual(digital.DigitalInOut.call_args_list[1].args, (5,))
        spi.deinit.assert_called_once()
        cs.deinit.assert_called_once()
        reset.deinit.assert_called_once()


def block(values):
    check = 0
    for value in values:
        check ^= value
    return bytes(values + [check]), 40


def sak(value):
    return bytes([value]) + crc_a([value]), 24


class UIDTests(unittest.TestCase):
    def reader(self, responses):
        device = RC522.__new__(RC522)
        device._write_reg = Mock()
        device._read_reg = Mock(return_value=0)
        device._exchange = Mock(side_effect=responses)
        return device

    def test_known_halt_crc(self):
        self.assertEqual(crc_a(b'\x50\x00'), b'\x57\xcd')

    def test_no_card(self):
        self.assertIsNone(self.reader([None]).read())

    def test_uid_without_checksum_and_with_leading_zero(self):
        device = self.reader([(b'\x04\x00', 16), block([0, 1, 2, 3]), sak(8), None])
        self.assertEqual(device.read(), '00010203')
        self.assertEqual(device._exchange.call_args_list[0].args, (b'\x52',))
        self.assertEqual(device._exchange.call_args_list[0].kwargs, {'bits': 7})

    def test_seven_byte_uid_without_cascade_marker(self):
        device = self.reader([(b'\x44\x00', 16), block([0x88, 4, 5, 6]),
                              sak(4), block([7, 8, 9, 10]), sak(0), None])
        self.assertEqual(device.read(), '0405060708090A')

    def test_ten_byte_uid(self):
        device = self.reader([(b'\x44\x00', 16), block([0x88, 1, 2, 3]),
                              sak(4), block([0x88, 4, 5, 6]), sak(4),
                              block([7, 8, 9, 10]), sak(0), None])
        self.assertEqual(device.read(), '0102030405060708090A')

    def test_corrupt_uid_is_not_accepted(self):
        device = self.reader([(b'\x04\x00', 16), (b'\x01\x02\x03\x04\xff', 40), None])
        self.assertIsNone(device.read())

    def test_corrupt_select_crc_is_not_accepted(self):
        device = self.reader([(b'\x04\x00', 16), block([1, 2, 3, 4]),
                              (b'\x08\x00\x00', 24), None])
        self.assertIsNone(device.read())

    def test_unfinished_cascade_is_not_uid(self):
        device = self.reader([(b'\x44\x00', 16), block([1, 2, 3, 4]), sak(4), None])
        self.assertIsNone(device.read())

    def test_collision_is_not_uid(self):
        device = self.reader([(b'\x04\x00', 16), None, None])
        self.assertIsNone(device.read())


if __name__ == '__main__':
    unittest.main()
