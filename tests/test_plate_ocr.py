import base64
from concurrent.futures import Future
import copy
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.web import make_handler
from logic.core import Ledger
from logic.plate_ocr import PlateOCR, normalize_plate, parse_roi
from logic.service import Parking
from ngoai_vi.hardware import Camera


def recognized(plate='59A1-12345', status='ok'):
    return dict(status=status, plate=plate, raw=plate or '', confidence=95,
                seconds=.2, message='Đã đọc biển số từ ảnh' if status=='ok' else 'Không đọc được biển số xe', match=None)


TSV = b'level\tconf\ttext\n5\t95\t59A1-12345\n'


class EngineTests(unittest.TestCase):
    def process(self, payload=TSV, code=0):
        process = Mock()
        process.__enter__ = Mock(return_value=process)
        process.__exit__ = Mock(return_value=False)
        process.communicate.return_value=(payload,b'error')
        process.returncode=code
        process.poll.return_value=code
        return process

    def read(self, payload=TSV, code=0, engine=None):
        with patch('logic.plate_ocr.shutil.which',return_value='/usr/bin/tesseract'), \
             patch('logic.plate_ocr.subprocess.Popen',return_value=self.process(payload,code)) as popen:
            return (engine or PlateOCR()).recognize(b'jpeg'), popen

    def test_common_plate_formats_without_guessing_characters(self):
        for text, expected in [('59A1 123.45','59A1-12345'),('30A-12345','30A-12345'),
                               ('29AB\n12345','29AB-12345'),('30A-1234','30A-1234')]:
            self.assertEqual(normalize_plate(text),expected)
        for text in ['HELLO', '59A1-12O45', '30A-123456', '', '30A12345 29B54321']:
            self.assertIsNone(normalize_plate(text))

    def test_two_line_plate_with_separated_province_and_series(self):
        for text in ['12-B1 168.88', '12-B1\n168.88', '12 - B1 - 16888', '30-A 12345']:
            expected = '30A-12345' if text.startswith('30') else '12B1-16888'
            self.assertEqual(normalize_plate(text), expected)
        for text in ['12-81 168.88', '12-B1 168.888', '12-B1 16B88', '12-B1 16888 30A12345']:
            self.assertIsNone(normalize_plate(text))

    def test_two_line_tsv_is_normalized_without_changing_raw_characters(self):
        payload=b'level\tconf\ttext\n5\t61\t12-B1\n5\t60\t168.88\n'
        result,_=self.read(payload)
        self.assertEqual(result['status'],'ok')
        self.assertEqual(result['raw'],'12-B1 168.88')
        self.assertEqual(result['plate'],'12B1-16888')

    def test_roi_and_resource_bounds(self):
        self.assertEqual(parse_roi('0.05,0.2,0.9,0.6'),(.05,.2,.9,.6))
        for roi in ['nan,0,1,1','0,0,0,1','0,0,2,1','0,0,1','-1,0,1,1']:
            with self.assertRaises(ValueError):parse_roi(roi)
        for kwargs in [dict(timeout=0),dict(timeout=float('nan')),dict(min_confidence=101),dict(psm=0)]:
            with self.assertRaises(ValueError):PlateOCR(**kwargs)

    def test_one_process_single_thread_and_confidence(self):
        result,popen=self.read()
        self.assertEqual(result['plate'],'59A1-12345')
        self.assertEqual(result['status'],'ok')
        self.assertEqual(popen.call_count,1)
        self.assertEqual(popen.call_args.kwargs['env']['OMP_THREAD_LIMIT'],'1')
        self.assertNotIn('shell',popen.call_args.kwargs)

    def test_blank_low_confidence_and_invalid_plate_clear_result(self):
        for payload,status in [(b'level\tconf\ttext\n','unreadable'),
                               (b'level\tconf\ttext\n5\t15\t59A1-12345\n','low_confidence'),
                               (b'level\tconf\ttext\n5\t90\tHELLO\n','unreadable')]:
            result,_=self.read(payload)
            self.assertEqual(result['status'],status)
            self.assertIsNone(result['plate'])

    def test_missing_engine_and_error_do_not_raise(self):
        with patch('logic.plate_ocr.shutil.which',return_value=None):
            self.assertEqual(PlateOCR().recognize(b'x')['status'],'error')
        self.assertEqual(self.read(code=1)[0]['status'],'error')

    def test_optional_pillow_roi_crops_bounded_grayscale(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest('Optional Pillow not installed')
        source=io.BytesIO();Image.new('RGB',(1280,720),'white').save(source,format='JPEG')
        process=self.process()
        captured=[]
        def launch(*args,**kwargs):
            captured.append(kwargs['stdin'].read())
            return process
        with patch('logic.plate_ocr.shutil.which',return_value='tesseract'), \
             patch('logic.plate_ocr.subprocess.Popen',side_effect=launch):
            result=PlateOCR(roi=(.05,.2,.9,.6)).recognize(source.getvalue())
        self.assertEqual(result['status'],'ok')
        cropped=Image.open(io.BytesIO(captured[0]))
        self.assertEqual(cropped.mode,'L')
        self.assertEqual(cropped.size,(1176,456))

    def test_timeout_kills_and_reaps_child(self):
        with tempfile.TemporaryDirectory() as folder:
            script=Path(folder)/'sleeping-tesseract'
            script.write_text('#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n')
            script.chmod(0o700)
            start=time.monotonic()
            with patch('logic.plate_ocr.shutil.which',return_value=str(script)):
                result=PlateOCR(timeout=1).recognize(b'image')
            self.assertEqual(result['status'],'timeout')
            self.assertLess(time.monotonic()-start,3)

    def test_stop_interrupts_ocr(self):
        stop=threading.Event();stop.set()
        result=PlateOCR().recognize(b'image',stop)
        self.assertEqual(result['status'],'error')

    def test_large_input_survives_communicate_polling(self):
        with tempfile.TemporaryDirectory() as folder:
            script=Path(folder)/'test-tesseract'
            script.write_text('#!/usr/bin/env python3\nimport sys,time\n'
                              'assert len(sys.stdin.buffer.read()) == 512000\n'
                              'time.sleep(.35)\n'
                              'print("level\\tconf\\ttext\\n5\\t95\\t59A1-12345")\n')
            script.chmod(0o700)
            with patch('logic.plate_ocr.shutil.which',return_value=str(script)):
                result=PlateOCR(timeout=2).recognize(b'x'*512000)
            self.assertEqual(result['status'],'ok')


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.ledger=Ledger(self.root/'parking.sqlite3')
        self.ledger.register('04AABBCC','59A1-12345','Existing Owner')
        self.engine=Mock();self.engine.config.return_value=PlateOCR().config()
        self.engine.recognize.return_value=recognized()
        self.parking=Parking(self.ledger,self.root,ocr=self.engine)
        self.parking.camera.capture=Mock(return_value='a'*32+'.jpg')
        self.parking.camera.publish(b'jpeg')
        self.addCleanup(self.parking.close)

    def test_entry_exit_keep_original_schema_cards_settings_plate_and_fee(self):
        before=self.ledger.snapshot()
        with self.ledger.connect() as db:schema=list(db.execute('SELECT sql FROM sqlite_master'))
        with patch('logic.core.time.time',return_value=100):entry=self.parking.scan('04AABBCC')
        with patch('logic.core.time.time',return_value=111):exit=self.parking.scan('04AABBCC')
        self.assertTrue(entry['ocr']['match'])
        self.assertTrue(exit['ocr']['match'])
        self.assertEqual(exit['plate'],'59A1-12345')
        self.assertEqual(exit['fee'],10000)
        self.assertEqual(exit['warning'],'')
        after=self.ledger.snapshot()
        self.assertEqual(before['cards'],after['cards'])
        self.assertEqual(before['settings'],after['settings'])
        with self.ledger.connect() as db:self.assertEqual(schema,list(db.execute('SELECT sql FROM sqlite_master')))
        self.assertNotIn('entry_ocr',after['recent'][0])
        self.assertEqual(self.engine.recognize.call_count,2)

    def test_unreadable_low_confidence_timeout_and_error_still_process_by_registered_card(self):
        for status in ['unreadable','timeout','error','low_confidence']:
            self.engine.recognize.return_value=recognized(None,status)
            result=self.parking.scan('04AABBCC')
            self.assertTrue(result['ok'])
            self.assertEqual(result['plate'],'59A1-12345')
            self.assertTrue(result['ocr']['accepted'])
            self.assertIsNone(self.parking.state['last_ocr']['plate'])

    def test_ocr_latency_is_not_added_to_fee_timestamps(self):
        clock=[100]
        def slow_ocr(*args):
            clock[0]+=8
            return recognized()
        self.engine.recognize.side_effect=slow_ocr
        with patch('logic.service.time.time',side_effect=lambda:clock[0]):
            self.parking.scan('04AABBCC')
            clock[0]=111
            result=self.parking.scan('04AABBCC')
        visit=self.ledger.snapshot()['recent'][0]
        self.assertEqual(visit['entered'],100)
        self.assertEqual(visit['exited'],111)
        self.assertEqual(result['fee'],10000)

    def test_preview_does_not_write_database_or_trigger_outputs(self):
        with self.ledger.connect() as db:before='\n'.join(db.iterdump())
        self.parking.lcd,self.parking.audio,self.parking.gate=Mock(),Mock(),Mock()
        self.assertTrue(self.parking.preview_ocr()['ok'])
        with self.ledger.connect() as db:self.assertEqual(before,'\n'.join(db.iterdump()))
        for device in [self.parking.lcd,self.parking.audio,self.parking.gate]:device.submit.assert_not_called()

    def test_preview_busy_rejected_and_distance_checked_before_ocr(self):
        self.parking.scan_lock.acquire()
        try:
            with self.assertRaises(BlockingIOError):self.parking.preview_ocr()
        finally:self.parking.scan_lock.release()
        self.parking.distance_enabled=True
        self.parking.publish_distance(30,'too far')
        self.assertFalse(self.parking.scan('04AABBCC')['ok'])
        self.engine.recognize.assert_not_called()

    def test_camera_failure_clears_previous_ocr_but_card_still_works(self):
        self.parking.update(last_ocr=recognized())
        self.parking.camera.capture.side_effect=RuntimeError('no camera')
        result=self.parking.scan('04AABBCC')
        self.assertTrue(result['ok'])
        self.assertEqual(self.ledger.snapshot()['occupied'],1)
        self.assertEqual(result['ocr']['status'],'error')
        self.assertIsNone(self.parking.state['last_ocr']['plate'])

    def test_preview_camera_failure_clears_old_success_without_database_write(self):
        before=self.ledger.snapshot()
        self.parking.update(last_ocr=recognized())
        self.parking.camera.frame=Mock(side_effect=RuntimeError('Camera chưa có ảnh'))
        result=self.parking.preview_ocr()
        self.assertFalse(result['ok'])
        self.assertIsNone(self.parking.state['last_ocr']['plate'])
        self.assertEqual(before,self.ledger.snapshot())

    def test_ocr_finishes_before_lcd_audio_gate(self):
        order=[]
        def read(*args):order.append('ocr');return recognized()
        def done(name):
            def call(*args,**kwargs):
                order.append(name);f=Future();f.set_result(None);return f
            return call
        self.engine.recognize.side_effect=read
        self.parking.lcd,self.parking.audio,self.parking.gate=Mock(),Mock(),Mock()
        for name in ['lcd','audio','gate']:getattr(self.parking,name).submit.side_effect=done(name)
        self.parking.wait_delay=Mock()
        self.assertTrue(self.parking.scan('04AABBCC')['ok'])
        self.assertEqual(order,['ocr','lcd','audio','gate'])

    def test_simulation_never_runs_ocr(self):
        self.assertTrue(self.parking.scan('04AABBCC',simulated=True,plate='59A1-12345')['ok'])
        self.engine.recognize.assert_not_called()

    def test_automatic_ocr_uses_saved_photo_after_card_read(self):
        photo='a'*32+'.jpg'
        self.parking.scan('04AABBCC')
        self.parking.camera.capture.assert_called_once_with(fresh=True)
        self.engine.recognize.assert_called_once_with(self.root/photo,self.parking.stop)
        result=self.parking.state['last_ocr']
        self.assertEqual(result['photo'],photo)
        self.assertEqual(result['source'],'scan')
        self.assertEqual(result['uid'],'04AABBCC')
        self.assertEqual(result['action'],'entry')
        self.assertEqual(self.ledger.snapshot()['active'][0]['entry_photo'],photo)

    def test_manual_mode_cannot_bypass_required_ocr(self):
        before=self.ledger.snapshot()
        with self.assertRaises(ValueError):self.parking.set_ocr_mode('manual')
        self.assertEqual(self.ledger.snapshot(),before)
        self.assertTrue(self.parking.scan('04AABBCC')['ok'])
        self.engine.recognize.assert_called_once()
        self.parking.camera.capture.assert_called_once_with(fresh=True)
        self.parking.set_ocr_mode('scan')
        self.assertEqual(self.parking.state['ocr_mode'],'scan')

    def test_mode_validation_and_busy_protect_active_scan(self):
        for value in ['invalid',None,{},[]]:
            with self.assertRaises(ValueError):self.parking.set_ocr_mode(value)
        self.parking.scan_lock.acquire()
        try:
            with self.assertRaises(BlockingIOError):self.parking.set_ocr_mode('manual')
        finally:self.parking.scan_lock.release()
        self.assertEqual(self.parking.state['ocr_mode'],'scan')

    def test_fresh_capture_waits_for_frame_after_trigger(self):
        camera=Camera(self.root)
        camera.publish(b'old frame')
        entered=threading.Event()
        original=camera.frame
        def frame(*args,**kwargs):
            entered.set()
            return original(*args,**kwargs)
        camera.frame=frame
        results=[]
        thread=threading.Thread(target=lambda:results.append(camera.capture(fresh=True)))
        thread.start()
        try:
            self.assertTrue(entered.wait(1))
            camera.publish(b'new frame after card')
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual((self.root/results[0]).read_bytes(),b'new frame after card')
        finally:
            camera.publish(b'release')
            thread.join(2)

    def test_preview_endpoint_auth_origin_and_busy(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.parking,'secret'))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(thread.join);self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        url=f'http://127.0.0.1:{server.server_port}/api/ocr/preview'
        headers={'Content-Type':'application/json','Authorization':'Basic '+base64.b64encode(b'admin:secret').decode()}
        for h,code in [({'Content-Type':'application/json'},401),(dict(headers,Origin='http://other.invalid'),403)]:
            with self.assertRaises(HTTPError) as caught:urlopen(Request(url,data=b'{}',headers=h))
            self.assertEqual(caught.exception.code,code);caught.exception.close()
        with urlopen(Request(url,data=b'{}',headers=headers)) as response:self.assertTrue(json.load(response)['ok'])
        mode_url=url.replace('/preview','/mode')
        before=self.ledger.snapshot()
        with self.assertRaises(HTTPError) as rejected:
            urlopen(Request(mode_url,data=b'{"mode":"manual"}',headers=headers))
        self.assertEqual(rejected.exception.code,400);rejected.exception.close()
        self.assertEqual(before,self.ledger.snapshot())
        self.parking.scan_lock.acquire()
        try:
            with self.assertRaises(HTTPError) as caught:urlopen(Request(url,data=b'{}',headers=headers))
            self.assertEqual(caught.exception.code,409);caught.exception.close()
        finally:self.parking.scan_lock.release()


if __name__=='__main__':unittest.main()
