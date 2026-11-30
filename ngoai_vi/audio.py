"""Offline Vietnamese announcements; audio failures never alter parking records."""
from config.settings import audio as config, system
import array
from concurrent.futures import Future
import logging
import math
from pathlib import Path
import queue
import subprocess
import tempfile
import time
import unicodedata
import wave


DIGITS = ('không', 'một', 'hai', 'ba', 'bốn', 'năm', 'sáu', 'bảy', 'tám', 'chín')
LETTERS = dict(zip('ABCDEFGHIJKLMNOPQRSTUVWXYZ', (
    'a', 'bê', 'xê', 'dê', 'e', 'ép', 'giê', 'hát', 'i', 'giây', 'ca',
    'e lờ', 'em mờ', 'en nờ', 'ô', 'pê', 'quy', 'e rờ', 'ét', 'tê',
    'u', 'vê', 'vê kép', 'ích', 'i dài', 'dét')))


def plate_words(plate):
    """Đọc từng chữ/số riêng biệt để không làm mất số 0 đầu biển số."""
    text = unicodedata.normalize('NFKD', str(plate).upper())
    words = [DIGITS[int(c)] if c in '0123456789' else LETTERS[c]
             for c in text if c in '0123456789' or c in LETTERS]
    return ', '.join(words)


def number_words(number):
    """Đọc phí nguyên không âm bằng tiếng Việt theo từng nhóm ba chữ số."""
    if type(number) is not int or number < 0:
        raise ValueError('Fee must be a nonnegative integer')
    if number == 0:
        return DIGITS[0]
    scales = ('', 'nghìn', 'triệu', 'tỷ', 'nghìn tỷ', 'triệu tỷ')
    groups = []
    while number:
        number, group = divmod(number, 1000)
        groups.append(group)
    if len(groups) > len(scales):
        raise ValueError('Fee exceeds speech range')
    words = []
    for index in range(len(groups)-1, -1, -1):
        group = groups[index]
        if not group:
            continue
        hundreds, tail = divmod(group, 100)
        tens, ones = divmod(tail, 10)
        if hundreds or (words and tail < 100):
            words.extend((DIGITS[hundreds], 'trăm'))
        if tens == 0 and ones and (hundreds or words):
            words.append('lẻ')
        elif tens == 1:
            words.append('mười')
        elif tens > 1:
            words.extend((DIGITS[tens], 'mươi'))
        if ones:
            words.append('mốt' if ones == 1 and tens > 1 else
                         'lăm' if ones == 5 and tens else DIGITS[ones])
        if scales[index]:
            words.append(scales[index])
    return ' '.join(words)


def event_phrase(event):
    """Chỉ đọc lượt đã thành công; chỉ xe ra mới đọc số tiền đã commit."""
    if not event.get('ok') or event.get('action') not in ('entry', 'exit'):
        return None
    if event.get('plate') == 'Chưa nhận diện':
        phrase = ('Xe vào.' if event['action'] == 'entry' else 'Xe ra.') + ' Chưa nhận diện biển số.'
    else:
        plate = plate_words(event.get('plate', ''))
        if not plate:
            return None
        phrase = 'Biển số ' + plate + '.'
    if event['action'] == 'exit':
        phrase += ' Tiền ' + number_words(event['fee']) + ' đồng.'
    return phrase


# Fixed linear gain and a single peak limit preserve the original speech waveform.
SPEECH_GAIN = config.SPEECH_GAIN
SPEECH_PEAK = config.SPEECH_PEAK
SPEECH_RATE = config.SPEECH_RATE


def prepare_wave(source, destination):
    """Resample original speech to stereo 48 kHz without filtering or compression."""
    with wave.open(str(source), 'rb') as audio:
        if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            raise ValueError('Speech must be mono 16-bit PCM')
        rate = audio.getframerate()
        samples = array.array('h', audio.readframes(audio.getnframes()))
    if not samples:
        raise ValueError('Speech is empty')
    gain = min(SPEECH_GAIN, SPEECH_PEAK/(max(abs(v) for v in samples) or 1))
    output = array.array('h')
    for i in range(int(len(samples)*SPEECH_RATE/rate)):
        pos = i*rate/SPEECH_RATE
        j = int(pos)
        fraction = pos-j
        value = (samples[j]*(1-fraction) +
                 samples[min(j+1, len(samples)-1)]*fraction)
        sample = int(value*gain)
        output.extend((sample, sample))
    with wave.open(str(destination), 'wb') as audio:
        audio.setnchannels(2)
        audio.setsampwidth(2)
        audio.setframerate(SPEECH_RATE)
        audio.writeframes(output.tobytes())


class ParkingAudio:
    def __init__(self, device=config.DEVICE):
        """Tạo hàng đợi hữu hạn để giao dịch không phải đợi tổng hợp giọng ngay."""
        self.device = device
        self.events = queue.Queue(maxsize=config.QUEUE_SIZE)

    def submit(self, event):
        """Xếp câu đọc cùng Future; lượt không có câu đọc được hoàn tất ngay."""
        completion = Future()
        phrase = event_phrase(event)
        if phrase:
            self.events.put_nowait((phrase, completion))
        else:
            completion.set_result(None)
        return completion

    def command(self, args, stop, timeout, text=None):
        """Chạy lệnh âm thanh có timeout/dừng; thu hồi tiến trình con ở mọi nhánh."""
        with subprocess.Popen(args, stdin=subprocess.PIPE if text is not None else subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              text=True) as process:
            deadline = time.monotonic()+timeout
            try:
                first = True
                while True:
                    if stop.is_set():
                        return False
                    try:
                        _, error = process.communicate(text if first else None, timeout=system.WORKER_POLL_SECONDS)
                        if process.returncode:
                            raise RuntimeError((error or 'Audio command failed')[-500:])
                        return True
                    except subprocess.TimeoutExpired:
                        first = False
                        if time.monotonic() >= deadline:
                            raise TimeoutError('Audio command timed out')
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.communicate(timeout=config.STOP_TIMEOUT)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()

    def speak(self, phrase, stop):
        """Tạo WAV tiếng Việt, đổi sang stereo 48 kHz rồi phát đúng card ALSA."""
        with tempfile.TemporaryDirectory(prefix='parking-speech-') as folder:
            raw, ready = Path(folder)/'raw.wav', Path(folder)/'ready.wav'
            if not self.command([config.SYNTH_COMMAND, '-v', config.VOICE, '-s', str(config.SPEECH_SPEED), '-a', str(config.SYNTH_AMPLITUDE),
                                 '-w', str(raw), '--stdin'], stop, config.SYNTH_TIMEOUT, phrase):
                return False
            if stop.is_set():
                return False
            prepare_wave(raw, ready)
            if stop.is_set():
                return False
            return self.command([config.PLAY_COMMAND, '-q', '-D', self.device, str(ready)], stop, config.PLAY_TIMEOUT)

    def run(self, stop, update):
        """Đọc tuần tự hàng đợi; báo lỗi Future nhưng giữ worker cho lượt kế tiếp."""
        update(audio='Sẵn sàng · MAX98357A')
        try:
            while not stop.is_set():
                try:
                    phrase, completion = self.events.get(timeout=system.WORKER_POLL_SECONDS)
                except queue.Empty:
                    continue
                try:
                    if completion.cancelled():
                        continue
                    update(audio='Đang đọc thông báo')
                    if self.speak(phrase, stop) is False or stop.is_set():
                        raise RuntimeError('Audio playback interrupted')
                    if not completion.done():
                        completion.set_result(None)
                    update(audio='Sẵn sàng · MAX98357A')
                except Exception as exc:
                    if not completion.done():
                        completion.set_exception(exc)
                    if not stop.is_set():
                        logging.exception('Audio announcement; parking transaction remains saved')
                        update(audio='Lỗi âm thanh: '+str(exc))
                finally:
                    self.events.task_done()
        finally:
            while not self.events.empty():
                try:
                    self.events.get_nowait()[1].cancel()
                    self.events.task_done()
                except queue.Empty:
                    break
