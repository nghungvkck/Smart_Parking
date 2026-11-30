import base64
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app.web import make_handler
from logic.core import Ledger
from logic.service import Parking


class ResetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.photos = self.root/'photos'; self.photos.mkdir()
        self.auth = self.root/'admin.json'; self.auth.write_text('test-auth-unchanged')
        self.ledger = Ledger(self.root/'parking.sqlite3')
        self.ledger.register('04AABBCC', '59A1-12345', 'An')
        self.names = [c*32+'.jpg' for c in 'abcd']
        for name in self.names:
            (self.photos/name).write_bytes(b'photo')
        self.ledger.scan_card('04AABBCC', photo=self.names[0], now=100)
        self.ledger.scan_card('04AABBCC', photo=self.names[1], now=140)
        self.ledger.scan_card('11223344', '12B1-16888', self.names[2], now=150)
        self.ledger.update_settings(dict(capacity=25, fee_per_block=7000, billing_seconds=20, free_seconds=3))
        self.keep = self.photos/'keep.jpg'; self.keep.write_bytes(b'unrelated')
        self.parking = Parking(self.ledger, self.photos, simulate=True)
        self.parking.update(last_uid='11223344', last_event={'ok': True}, last_ocr={'raw': 'OLD'})
        self.addCleanup(self.parking.close)

    def assert_empty(self):
        state = Ledger(self.root/'parking.sqlite3').snapshot()
        for key in ['active', 'recent', 'cards']:
            self.assertEqual(state[key], [])
        self.assertIsNone(state['last_exit'])
        self.assertEqual((state['occupied'], state['available'], state['revenue']), (0, 10, 0))
        self.assertEqual(state['settings'], dict(capacity=10, fee_per_block=5000, billing_seconds=10, free_seconds=0))
        with self.ledger.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM visitor_cards').fetchone()[0], 0)
        self.assertEqual(self.auth.read_text(), 'test-auth-unchanged')

    def test_reset_clears_all_business_data_photos_and_cached_results(self):
        with self.ledger.connect() as db:
            schema = list(db.execute('SELECT sql FROM sqlite_master'))
        self.parking.gate, self.parking.audio, self.parking.lcd = Mock(), Mock(), Mock()
        result = self.parking.reset_all()
        self.assertTrue(result['ok']); self.assertEqual(result['warning'], '')
        self.assertEqual(result['deleted'], dict(visits=2, cards=2, visitor_cards=1))
        self.assert_empty()
        self.assertTrue(all(not (self.photos/name).exists() for name in self.names))
        self.assertEqual(self.keep.read_bytes(), b'unrelated')
        with self.ledger.connect() as db:
            self.assertEqual(schema, list(db.execute('SELECT sql FROM sqlite_master')))
        h = self.parking.snapshot()['hardware']
        self.assertEqual(h['last_uid'], ''); self.assertIsNone(h['last_event']); self.assertIsNone(h['last_ocr'])
        self.assertEqual(h['reset_version'], 1)
        self.parking.gate.submit.assert_not_called()
        self.parking.audio.submit.assert_not_called()
        self.parking.lcd.submit.assert_not_called()

    def test_first_card_after_reset_is_new_visitor_with_initial_visit_number(self):
        self.parking.reset_all()
        entry = self.ledger.scan_card('04AABBCC', None, now=200)
        self.assertEqual((entry['card_type'], entry['plate'], entry['visit_id']), ('visitor', 'Chưa nhận diện', 1))

    def test_database_failure_rolls_back_all_rows_and_retains_photos(self):
        before = self.ledger.snapshot()
        with self.ledger.connect() as db:
            db.execute("CREATE TRIGGER prevent_reset BEFORE DELETE ON cards BEGIN SELECT RAISE(ABORT, 'blocked'); END")
        with self.assertRaises(sqlite3.DatabaseError):
            self.parking.reset_all()
        self.assertEqual(self.ledger.snapshot(), before)
        self.assertTrue(all((self.photos/name).exists() for name in self.names))
        self.assertEqual(self.parking.state['reset_version'], 0)
        self.assertFalse(self.parking.scan_lock.locked())

    def test_unlink_failure_reports_warning_and_reset_can_retry_orphan_cleanup(self):
        with patch('pathlib.Path.unlink', side_effect=PermissionError('blocked')), self.assertLogs(level='ERROR'):
            result = self.parking.reset_all()
        self.assertTrue(result['ok']); self.assertTrue(result['warning'])
        self.assert_empty()
        self.assertTrue(all((self.photos/name).exists() for name in self.names))
        self.assertEqual(self.parking.reset_all()['warning'], '')
        self.assertTrue(all(not (self.photos/name).exists() for name in self.names))

    def test_photo_directory_failure_still_clears_cached_state_and_reports_warning(self):
        with patch('pathlib.Path.glob', side_effect=PermissionError('blocked')), self.assertLogs(level='ERROR'):
            result = self.parking.reset_all()
        self.assertTrue(result['ok']); self.assertTrue(result['warning'])
        self.assert_empty(); self.assertIsNone(self.parking.state['last_event'])
        self.assertEqual(self.parking.state['reset_version'], 1)

    def test_busy_processing_blocks_reset_registration_and_settings_without_mutation(self):
        before = self.ledger.snapshot()
        self.parking.scan_lock.acquire()
        try:
            for action in [self.parking.reset_all,
                           lambda: self.parking.register_card('22334455', '30A-12345'),
                           lambda: self.parking.update_settings(dict(capacity=20, fee_per_block=1, billing_seconds=1, free_seconds=0))]:
                with self.assertRaises(BlockingIOError):
                    action()
        finally:
            self.parking.scan_lock.release()
        self.assertEqual(self.ledger.snapshot(), before)

    def test_shutdown_refuses_reset(self):
        before = self.ledger.snapshot(); self.parking.stop.set()
        with self.assertRaises(BlockingIOError):
            self.parking.reset_all()
        self.assertEqual(self.ledger.snapshot(), before)

    def test_endpoint_requires_auth_origin_json_confirmation_and_idle_processor(self):
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.parking, 'test-secret'))
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(thread.join); self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        url = f'http://127.0.0.1:{server.server_port}/api/reset'
        headers = {'Content-Type': 'application/json',
                   'Authorization': 'Basic '+base64.b64encode(b'admin:test-secret').decode()}
        before = self.ledger.snapshot()
        for body, h, code in [({'confirm': True}, {'Content-Type': 'application/json'}, 401),
                              ({'confirm': True}, dict(headers, Origin='http://other.invalid'), 403),
                              ({}, headers, 400), ({'confirm': 'true'}, headers, 400),
                              ({'confirm': 1}, headers, 400),
                              ({'confirm': True}, dict(headers, **{'Content-Type': 'text/plain'}), 415)]:
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(url, data=json.dumps(body).encode(), headers=h))
            self.assertEqual(error.exception.code, code); error.exception.close()
            self.assertEqual(self.ledger.snapshot(), before)
        self.parking.scan_lock.acquire()
        try:
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(url, data=b'{"confirm":true}', headers=headers))
            self.assertEqual(error.exception.code, 409); error.exception.close()
        finally:
            self.parking.scan_lock.release()
        self.assertEqual(self.ledger.snapshot(), before)
        with urlopen(Request(url, data=b'{"confirm":true}', headers=headers)) as response:
            self.assertTrue(json.load(response)['ok'])
        self.assert_empty()


if __name__ == '__main__':
    unittest.main()
