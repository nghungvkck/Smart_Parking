"""Offline, one-shot paper-plate OCR. No OpenCV, NumPy or model training.

Tesseract/Leptonica handles thresholding internally. Pillow is loaded only
when an ROI is requested; a full-frame JPEG can go straight to Tesseract.
"""
from config.settings import ocr as config
import argparse
import csv
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time


def plate_key(value):
    """Bỏ dấu phân cách để so sánh biển số; không thay ký tự OCR bị nhầm."""
    return re.sub(r'[^A-Z0-9]', '', str(value).upper())


def normalize_plate(value):
    """Demo scope: common VN civilian plates, 1/2 letters, 4/5 final digits.

    Never guess O/0, I/1 or choose a registered plate to bias recognition.
    """
    # Respect an explicit separator instead of moving a digit into the series.
    value = str(value).upper().strip()
    # Two-line plates may separate province and series, e.g. 12-B1 / 168.88.
    # Only move separators; never substitute an OCR character.
    split_prefix = re.fullmatch(
        r'([1-9][0-9])\s*-\s*([A-Z][A-Z0-9]?)\s*[-\s]\s*'
        r'([0-9]{4,5}|[0-9]{3}\.[0-9]{2})', value)
    if split_prefix:
        return split_prefix[1] + split_prefix[2] + '-' + split_prefix[3].replace('.', '')
    if '-' in value:
        explicit = re.fullmatch(r'\s*([1-9][0-9][A-Z][A-Z0-9]?)\s*-\s*([0-9]{4,5}|[0-9]{3}\.[0-9]{2})\s*', value)
        return explicit[1] + '-' + explicit[2].replace('.', '') if explicit else None
    key = plate_key(value)
    for digits in (5, 4):
        match = re.fullmatch(r'([1-9][0-9])([A-Z][A-Z0-9]?)([0-9]{%d})' % digits, key)
        if match:
            return '-'.join((match[1] + match[2], match[3]))
    return None


def parse_roi(value):
    """Kiểm tra vùng cắt chuẩn hóa không vượt ngoài ảnh và không có NaN/Inf."""
    try:
        roi = tuple(float(v) for v in value.split(','))
        if len(roi) != 4 or not all(math.isfinite(v) for v in roi):
            raise ValueError
        x, y, w, h = roi
        if not (0 <= x < 1 and 0 <= y < 1 and 0 < w <= 1-x and 0 < h <= 1-y):
            raise ValueError
        return roi
    except (ValueError, TypeError):
        raise ValueError('ROI cần x,y,w,h trong 0..1 và nằm trong ảnh, ví dụ 0.05,0.2,0.9,0.6') from None


class PlateOCR:
    def __init__(self, roi=config.ROI, psm=config.PSM, timeout=config.TIMEOUT, min_confidence=config.MIN_CONFIDENCE):
        """Kiểm tra tham số OCR trước khi tạo tiến trình hoặc đọc ảnh."""
        self.roi = parse_roi(','.join(map(str, roi)))
        if psm not in config.PSM_CHOICES:
            raise ValueError(f'PSM phải thuộc {config.PSM_CHOICES}')
        if not math.isfinite(timeout) or not config.TIMEOUT_RANGE[0] <= timeout <= config.TIMEOUT_RANGE[1]:
            raise ValueError(f'OCR timeout phải từ {config.TIMEOUT_RANGE[0]} đến {config.TIMEOUT_RANGE[1]} giây')
        if not math.isfinite(min_confidence) or not 0 <= min_confidence <= 100:
            raise ValueError('Độ tin cậy OCR phải từ 0 đến 100')
        self.psm, self.timeout, self.min_confidence = psm, timeout, min_confidence

    def config(self):
        """Xuất tham số OCR thực tế cho overlay vùng nhận diện trên web."""
        return dict(roi=list(self.roi), psm=self.psm, timeout=self.timeout,
                    min_confidence=self.min_confidence)

    def recognize(self, image, stop=None):
        """Cắt ROI nếu cần, chạy một Tesseract có timeout và trả trạng thái có cấu trúc."""
        start = time.monotonic()
        result = dict(status='error', plate=None, raw='', confidence=None, seconds=0,
                      message='', match=None)
        try:
            if stop is not None and stop.is_set():
                raise RuntimeError('OCR đã dừng')
            command = shutil.which(config.COMMAND)
            if not command:
                raise RuntimeError('Chưa cài tesseract-ocr và tesseract-ocr-eng')
            jpeg = image if isinstance(image, bytes) else Path(image).read_bytes()
            if not jpeg or len(jpeg) > config.MAX_IMAGE_BYTES:
                raise ValueError(f'Ảnh OCR trống hoặc vượt {config.MAX_IMAGE_BYTES} byte')
            payload = jpeg
            if self.roi != (0, 0, 1, 1):
                try:
                    from PIL import Image, ImageOps
                except ImportError:
                    raise RuntimeError('Cắt ROI cần Pillow; cài Pillow hoặc dùng --ocr-roi 0,0,1,1') from None
                with Image.open(io.BytesIO(jpeg)) as image:
                    if image.width * image.height > config.MAX_IMAGE_PIXELS:
                        raise ValueError(f'Ảnh vượt {config.MAX_IMAGE_PIXELS} pixel; giảm độ phân giải camera')
                    x, y, w, h = self.roi
                    box = (int(x*image.width), int(y*image.height),
                           int((x+w)*image.width), int((y+h)*image.height))
                    if box[2] <= box[0] or box[3] <= box[1]:
                        raise ValueError('Vùng OCR quá nhỏ')
                    crop = image.crop(box).convert('L')
                    crop.thumbnail(config.CROP_MAX_SIZE)
                    crop = ImageOps.expand(crop, border=config.CROP_BORDER_PIXELS, fill=255)
                    output = io.BytesIO()
                    crop.save(output, format='PPM')
                    payload = output.getvalue()
            args = [command, 'stdin', 'stdout', '-l', config.LANGUAGE, '--oem', config.ENGINE_MODE,
                    '--psm', str(self.psm), '-c',
                    'tessedit_char_whitelist='+config.CHAR_WHITELIST,
                    '-c', 'load_system_dawg=0', '-c', 'load_freq_dawg=0', 'tsv']
            # One short-lived process per request. Kill/reap it on timeout or shutdown.
            # A seekable temporary stdin avoids incomplete large pipe writes when
            # communicate() is polled for cancellation (notably Python 3.13).
            with tempfile.TemporaryFile() as source:
                source.write(payload)
                source.seek(0)
                with subprocess.Popen(args, stdin=source, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE,
                                      env={**os.environ, 'OMP_THREAD_LIMIT': str(config.THREADS), 'OMP_NUM_THREADS': str(config.THREADS)}) as proc:
                    try:
                        while True:
                            if stop is not None and stop.is_set():
                                raise RuntimeError('OCR đã dừng')
                            remaining = self.timeout - (time.monotonic() - start)
                            if remaining <= 0:
                                raise TimeoutError('OCR quá thời gian; đặt giấy rõ hơn rồi thử lại')
                            try:
                                stdout, stderr = proc.communicate(timeout=min(config.POLL_SECONDS, remaining))
                                break
                            except subprocess.TimeoutExpired:
                                continue
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.communicate()
                    if proc.returncode:
                        raise RuntimeError('Tesseract: ' + stderr.decode(errors='replace')[-300:])
            rows = list(csv.DictReader(io.StringIO(stdout.decode(errors='replace')), delimiter='\t'))
            words = [r for r in rows if r.get('level') == '5' and r.get('text', '').strip()]
            result['raw'] = ' '.join(r['text'].strip() for r in words)[:config.RAW_TEXT_MAX_LENGTH]
            # Trọng số theo số ký tự: từ dài ảnh hưởng điểm nhiều hơn nhiễu một ký tự.
            confidences = [(max(0, float(r['conf'])), len(plate_key(r['text']))) for r in words]
            count = sum(n for _, n in confidences)
            result['confidence'] = round(sum(c*n for c, n in confidences)/count, 1) if count else 0
            plate = normalize_plate(result['raw'])
            if not plate:
                result.update(status='unreadable', message='Không đọc được biển số xe. Đặt giấy rõ và thẳng hơn.')
            elif result['confidence'] < self.min_confidence:
                result.update(status='low_confidence', message='Không đọc được biển số xe đủ tin cậy. Kiểm tra giấy và ánh sáng.')
            else:
                result.update(status='ok', plate=plate, message='Đã đọc biển số từ ảnh')
        except TimeoutError as exc:
            result.update(status='timeout', message=str(exc))
        except Exception as exc:
            result.update(status='error', message=str(exc))
        result['seconds'] = round(time.monotonic()-start, 3)
        return result


def main():
    """Chạy OCR trên một ảnh có sẵn để chẩn đoán, không ghi lượt hoặc mở camera."""
    parser = argparse.ArgumentParser(description='Thử OCR offline trên ảnh có sẵn, không mở camera hoặc tạo lượt xe')
    parser.add_argument('image', type=Path)
    parser.add_argument('--roi', type=parse_roi, default=config.ROI)
    parser.add_argument('--psm', type=int, default=config.PSM)
    parser.add_argument('--timeout', type=float, default=config.TIMEOUT)
    args = parser.parse_args()
    engine = PlateOCR(args.roi, args.psm, args.timeout)
    result = engine.recognize(args.image)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['status'] == 'ok' else 1


if __name__ == '__main__':
    raise SystemExit(main())
