"""Hardware-free OCR fixtures for transaction/output tests."""
from unittest.mock import Mock
from logic.plate_ocr import PlateOCR


def enable_ocr(parking, plate='59A1-12345'):
    engine = Mock()
    engine.config.return_value = PlateOCR().config()
    engine.recognize.return_value = dict(status='ok', plate=plate, raw=plate, confidence=95,
                                        seconds=.1, message='Đã đọc biển số từ ảnh', match=None)
    parking.ocr = engine
    parking.update(ocr_enabled=True, ocr_mode='scan', ocr_config=engine.config())
    parking.camera.capture = Mock(return_value='d'*32+'.jpg')
    return engine
