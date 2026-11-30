from tests.test_helpers import enable_ocr
import base64
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import threading
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.web import make_handler
from logic.core import Ledger, normalize_uid
from ngoai_vi.hardware import CardLatch, Camera, JPEGFrames
from logic.service import Parking


class ParkingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.ledger=Ledger(self.root/'db.sqlite3')
        self.ledger.register('04AABBCC','59A1-12345','Nguyen Van A')

    def tearDown(self):
        self.temp.cleanup()

    def test_entry_exit_fee_and_persistence(self):
        self.assertEqual(self.ledger.scan('04AABBCC',now=1000)['action'],'entry')
        exit=self.ledger.scan('04AABBCC',now=1000+16)
        self.assertEqual(exit['fee'],10000)
        state=Ledger(self.root/'db.sqlite3').snapshot()
        self.assertEqual(state['occupied'],0)
        self.assertEqual(state['revenue'],10000)

    def test_full_lot_still_allows_exit(self):
        settings=self.ledger.settings();settings['capacity']=1
        self.ledger.update_settings(settings)
        self.ledger.register('11223344','TEST-2')
        self.ledger.scan('04AABBCC',now=0)
        with self.assertRaisesRegex(ValueError,'đầy'):
            self.ledger.scan('11223344')
        self.assertEqual(self.ledger.scan('04AABBCC',now=100)['action'],'exit')
        self.assertEqual(self.ledger.scan('11223344')['action'],'entry')

    def test_unknown_uid_is_visitor_and_bad_uid_is_rejected(self):
        self.assertEqual(self.ledger.scan('11223344')['card_type'],'visitor')
        with self.assertRaises(ValueError):self.ledger.scan('not-a-card')
        self.assertEqual(self.ledger.snapshot()['occupied'],1)
        self.assertEqual(normalize_uid('04:aa:bb:cc'),'04AABBCC')

    def test_fee_boundaries_and_card_plate_snapshot(self):
        for duration,fee in [(0,0),(.1,5000),(10,5000),(10.01,10000),(20,10000),(20.01,15000)]:
            self.ledger.scan('04AABBCC',now=1000)
            self.assertEqual(self.ledger.scan('04AABBCC',now=1000+duration)['fee'],fee)
        self.ledger.scan('04AABBCC',now=1000)
        self.ledger.register('04AABBCC','NEW-PLATE')
        self.assertEqual(self.ledger.scan('04AABBCC',now=1001)['plate'],'59A1-12345')

    def test_capacity_cannot_shrink_below_occupancy(self):
        self.ledger.register('11223344','TEST-2')
        self.ledger.scan('04AABBCC');self.ledger.scan('11223344')
        settings=self.ledger.settings();settings['capacity']=1
        with self.assertRaises(ValueError): self.ledger.update_settings(settings)
        self.assertEqual(self.ledger.settings()['capacity'],10)

    def test_concurrent_admission_never_exceeds_capacity(self):
        settings=self.ledger.settings();settings['capacity']=1
        self.ledger.update_settings(settings)
        uids=['04AABBCC','11223344','22334455','33445566']
        for uid in uids[1:]: self.ledger.register(uid,uid)
        def scan(uid):
            try: return self.ledger.scan(uid)
            except ValueError: return None
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(scan,uids))
        self.assertEqual(sum(r is not None for r in results),1)
        self.assertEqual(self.ledger.snapshot()['occupied'],1)

    def test_last_exit_is_persistent_and_orders_by_exit_time(self):
        self.assertIsNone(self.ledger.snapshot()['last_exit'])
        self.ledger.register('11223344','TEST-2')
        self.ledger.scan('04AABBCC',now=1000)
        self.ledger.scan('11223344',now=1001)
        self.assertIsNone(self.ledger.snapshot()['last_exit'])
        self.ledger.scan('11223344',now=1001)
        self.assertEqual(self.ledger.snapshot()['last_exit']['fee'],0)
        self.ledger.scan('04AABBCC',now=1021)
        # Earlier arrival, later departure: latest row ID is not latest exit.
        state=Ledger(self.root/'db.sqlite3').snapshot()
        self.assertEqual(state['last_exit']['uid'],'04AABBCC')
        self.assertEqual(state['last_exit']['fee'],15000)
        self.assertEqual(state['revenue'],15000)
        settings=self.ledger.settings();settings['fee_per_block']=20000
        self.ledger.update_settings(settings)
        self.assertEqual(self.ledger.snapshot()['last_exit']['fee'],15000)

    def test_old_tariff_migration_preserves_history_and_capacity(self):
        with self.ledger.connect() as db:
            db.execute("DELETE FROM settings WHERE key IN ('fee_per_block','billing_seconds','free_seconds')")
            db.execute("INSERT INTO settings VALUES('hourly_fee',5000),('free_minutes',5)")
            db.execute("UPDATE settings SET value=42 WHERE key='capacity'")
            db.execute("INSERT INTO visits(uid,plate,entered,exited,fee) VALUES('04AABBCC','OLD',100,200,777)")
        state=Ledger(self.root/'db.sqlite3').snapshot()
        self.assertEqual(state['settings']['billing_seconds'],10)
        self.assertEqual(state['settings']['fee_per_block'],5000)
        self.assertEqual(state['settings']['free_seconds'],0)
        self.assertEqual(state['settings']['capacity'],42)
        self.assertNotIn('hourly_fee',state['settings'])
        self.assertEqual(state['last_exit']['fee'],777)
        self.assertEqual(state['revenue'],777)

    def test_latch_requires_removal(self):
        latch=CardLatch()
        self.assertEqual(latch.update('A',0),'A')
        self.assertIsNone(latch.update('A',10))
        self.assertIsNone(latch.update('B',11))
        latch.update(None,12);latch.update(None,12.5)
        self.assertIsNone(latch.update('A',12.6))
        latch.update(None,13);latch.update(None,14.1)
        self.assertEqual(latch.update('A',14.2),'A')

    @patch('logic.service.GateController')
    def test_real_scan_does_not_require_distance_sensor(self, gate):
        parking=Parking(self.ledger,self.root,servo_enabled=True)
        enable_ocr(parking)
        parking.camera.publish(b'\xff\xd8test\xff\xd9')
        self.addCleanup(parking.close)
        self.assertTrue(parking.scan('04AABBCC')['ok'])
        self.assertEqual(self.ledger.snapshot()['occupied'],1)
        gate.return_value.submit.assert_called_once_with()
        state=parking.snapshot()['hardware']
        for key in ('sensor','distance_cm','vehicle_present'):
            self.assertNotIn(key,state)

    def test_old_distance_settings_removed_without_changing_parking_data(self):
        self.ledger.scan('04AABBCC',now=100)
        settings=self.ledger.settings()
        settings['capacity']=42
        self.ledger.update_settings(settings)
        with self.ledger.connect() as db:
            db.execute("INSERT INTO settings VALUES('threshold_cm',30),('require_vehicle',1)")
        migrated=Ledger(self.root/'db.sqlite3')
        self.assertEqual(migrated.settings(),settings)
        self.assertEqual(migrated.snapshot()['occupied'],1)
        self.assertEqual(migrated.snapshot()['cards'][0]['uid'],'04AABBCC')
        with self.assertRaises(ValueError):
            migrated.update_settings(dict(settings,require_vehicle=1))

    def test_camera_parser_handles_chunk_boundaries_and_garbage(self):
        parser=JPEGFrames()
        self.assertEqual(parser.feed(b'noise\xff'),[])
        self.assertEqual(parser.feed(b'\xd8one\xff'),[])
        self.assertEqual(parser.feed(b'\xd9\xff\xd8two\xff\xd9'),
                         [b'\xff\xd8one\xff\xd9',b'\xff\xd8two\xff\xd9'])

    @patch('logic.service.GateServo')
    def test_live_camera_and_parking_share_frame_and_reject_stale_frame(self, servo):
        camera=Camera(self.root)
        jpeg=b'\xff\xd8test-image\xff\xd9'
        camera.publish(jpeg)
        seq,preview=camera.frame(timeout=0)
        self.assertEqual(preview,jpeg)
        with self.assertRaises(RuntimeError):camera.frame(after=seq,timeout=0)
        parking=Parking(self.ledger,self.root)
        enable_ocr(parking)
        parking.camera=camera
        producer=threading.Timer(.05,lambda:camera.publish(jpeg))
        producer.start()
        self.addCleanup(producer.join)
        self.assertTrue(parking.scan('04AABBCC')['ok'])
        visit=self.ledger.snapshot()['active'][0]
        self.assertEqual((self.root/visit['entry_photo']).read_bytes(),preview)
        camera.frame_at=time.monotonic()-4
        self.assertFalse(camera.ready)
        with self.assertRaises(RuntimeError):camera.frame(timeout=0)
        camera.invalidate()
        self.assertIsNone(camera.latest)

    def test_camera_stream_is_authenticated_and_multipart(self):
        parking=Parking(self.ledger,self.root)
        jpeg=b'\xff\xd8fake-frame\xff\xd9'
        parking.camera.publish(jpeg)
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(parking,'stream-secret'))
        server.daemon_threads=True
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url='http://127.0.0.1:'+str(server.server_port)+'/camera/stream'
        try:
            with self.assertRaises(HTTPError) as error:urlopen(url)
            self.assertEqual(error.exception.code,401);error.exception.close()
            auth='Basic '+base64.b64encode(b'admin:stream-secret').decode()
            with urlopen(Request(url,headers={'Authorization':auth}),timeout=5) as r:
                self.assertEqual(r.headers['Content-Type'],'multipart/x-mixed-replace; boundary=parkingframe')
                self.assertEqual(r.readline(),b'--parkingframe\r\n')
                self.assertEqual(r.readline(),b'Content-Type: image/jpeg\r\n')
                self.assertIn(str(len(jpeg)).encode(),r.readline())
                self.assertEqual(r.readline(),b'\r\n')
                self.assertEqual(r.read(len(jpeg)),jpeg)
        finally:
            parking.stop.set();server.shutdown();server.server_close();thread.join()

    def test_http_auth_registration_settings_simulation(self):
        parking=Parking(self.ledger,self.root,True)
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(parking,'test-secret'))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url='http://127.0.0.1:'+str(server.server_port)
        headers={'Authorization':'Basic '+base64.b64encode(b'admin:test-secret').decode()}
        try:
            with self.assertRaises(HTTPError) as error: urlopen(url+'/api/status')
            self.assertEqual(error.exception.code,401)
            error.exception.close()
            with urlopen(Request(url,headers=headers)) as r:
                self.assertIn('Bãi đỗ xe',r.read().decode())
            for route in ['/style.css','/ui.js']:
                with urlopen(Request(url+route,headers=headers)) as r:self.assertEqual(r.status,200)
            payload=json.dumps({'uid':'04AABBCC','plate':'59A1-12345'}).encode()
            h=dict(headers,**{'Content-Type':'application/json'})
            with urlopen(Request(url+'/api/cards',data=b'{"uid":"11223344","plate":"30A-12345","owner":"Binh"}',headers=h)) as response:
                self.assertTrue(json.load(response)['ok'])
            self.assertEqual(len(self.ledger.snapshot()['cards']),2)
            for action in ['entry','exit']:
                with urlopen(Request(url+'/api/simulate',data=b'{"uid":"22334455"}',headers=h)) as response:
                    visitor=json.load(response);self.assertEqual(visitor['action'],action)
                    self.assertEqual(visitor['card_type'],'visitor')
            for action in ['entry','exit']:
                with urlopen(Request(url+'/api/simulate',data=payload,headers=h)) as r:
                    result=json.load(r)
                    self.assertEqual(result['action'],action)
            h['Origin']='http://malicious.invalid'
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(url+'/api/simulate',data=payload,headers=h))
            self.assertEqual(error.exception.code,403)
            error.exception.close()
            with urlopen(Request(url+'/api/status',headers=headers)) as r:
                state=json.load(r)
                self.assertEqual(state['occupied'],0)
                self.assertEqual(state['last_exit']['uid'],'04AABBCC')
                self.assertEqual(state['last_exit']['fee'],result['fee'])
        finally:
            server.shutdown();server.server_close();thread.join()

    def test_application_startup_and_shutdown(self):
        log_path=self.root/'startup.log'
        with log_path.open('wb') as log:
            proc=subprocess.Popen([sys.executable,str(Path(__file__).resolve().parents[1] / 'app.py'),
                '--simulate','--host','127.0.0.1','--port','0','--data',str(self.root/'runtime')],
                stdout=log,stderr=subprocess.STDOUT)
            try:
                deadline=time.monotonic()+8
                while time.monotonic()<deadline and proc.poll() is None:
                    if 'Web:' in log_path.read_text(): break
                    time.sleep(.05)
                self.assertIsNone(proc.poll(),log_path.read_text())
                self.assertIn('Web:',log_path.read_text())
                auth=self.root/'runtime/admin.json'
                self.assertEqual(json.loads(auth.read_text())['username'],'admin')
                self.assertEqual(auth.stat().st_mode & 0o777,0o600)
            finally:
                if proc.poll() is None: proc.terminate()
                proc.wait(timeout=5)
            self.assertEqual(proc.returncode,0)


if __name__=='__main__': unittest.main()
