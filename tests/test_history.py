import base64
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from app.web import make_handler
from logic.core import Ledger
from logic.service import Parking


class ClearHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.ledger = Ledger(self.root/'db.sqlite3')
        self.ledger.register('04AABBCC', 'ACTIVE')
        self.ledger.register('11223344', 'FINISHED')
        self.active = 'a'*32+'.jpg'
        self.entry = 'b'*32+'.jpg'
        self.exit = 'c'*32+'.jpg'
        for name in (self.active, self.entry, self.exit):
            (self.root/name).write_bytes(b'photo')
        self.ledger.scan('04AABBCC', self.active, now=100)
        self.ledger.scan('11223344', self.entry, now=100)
        self.ledger.scan('11223344', self.exit, now=120)
        self.parking = Parking(self.ledger, self.root, simulate=True)

    def test_clear_preserves_active_visit_cards_and_settings(self):
        before = self.ledger.snapshot()
        self.parking.update(last_event={'ok':True,'action':'exit'})
        result = self.parking.clear_history()
        self.assertEqual(result['deleted'], 1)
        after = Ledger(self.root/'db.sqlite3').snapshot()
        self.assertEqual(after['cards'], before['cards'])
        self.assertEqual(after['settings'], before['settings'])
        self.assertEqual(after['active'], before['active'])
        self.assertEqual(after['recent'], before['active'])
        self.assertEqual(after['occupied'], 1)
        self.assertEqual(after['revenue'], 0)
        self.assertIsNone(after['last_exit'])
        self.assertIsNone(self.parking.state['last_event'])
        self.assertTrue((self.root/self.active).exists())
        self.assertFalse((self.root/self.entry).exists())
        self.assertFalse((self.root/self.exit).exists())
        self.assertEqual(self.parking.clear_history()['deleted'], 0)
        self.assertEqual(self.ledger.scan('04AABBCC', now=130)['fee'], 15000)

    def test_shared_and_unrelated_files_are_kept(self):
        outside = self.root/'keep.txt'
        outside.write_text('keep')
        with self.ledger.connect() as db:
            db.execute('UPDATE visits SET entry_photo=?,exit_photo=? WHERE exited IS NOT NULL',
                       (self.active, '../keep.txt'))
        self.parking.clear_history()
        self.assertTrue((self.root/self.active).exists())
        self.assertEqual(outside.read_text(), 'keep')

    def test_photo_error_reports_warning_after_database_clear(self):
        with patch('pathlib.Path.unlink', side_effect=PermissionError('blocked')):
            with self.assertLogs(level='ERROR'):
                result = self.parking.clear_history()
        self.assertTrue(result['ok'])
        self.assertEqual(result['deleted'], 1)
        self.assertTrue(result['warning'])
        self.assertIsNone(self.ledger.snapshot()['last_exit'])

    def test_endpoint_requires_auth_same_origin_and_explicit_confirmation(self):
        server = ThreadingHTTPServer(('127.0.0.1',0), make_handler(self.parking,'test-secret'))
        thread = threading.Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = 'http://127.0.0.1:'+str(server.server_port)+'/api/history/clear'
        headers = {'Content-Type':'application/json',
                   'Authorization':'Basic '+base64.b64encode(b'admin:test-secret').decode()}
        cases = [({}, {'Content-Type':'application/json'},401),
                 ({'confirm':True},dict(headers,Origin='http://other.invalid'),403),
                 ({},headers,400), ({'confirm':'true'},headers,400)]
        for body,h,status in cases:
            with self.assertRaises(HTTPError) as caught:
                urlopen(Request(url,data=json.dumps(body).encode(),headers=h))
            self.assertEqual(caught.exception.code,status)
            caught.exception.close()
            self.assertIsNotNone(self.ledger.snapshot()['last_exit'])
        with urlopen(Request(url,data=b'{"confirm":true}',headers=headers)) as response:
            self.assertEqual(json.load(response)['deleted'],1)
        self.assertEqual(self.ledger.snapshot()['occupied'],1)

    def test_clear_never_commands_servo(self):
        self.parking.gate_is_open = True
        with patch('logic.service.GateServo') as factory:
            self.parking.clear_history()
        factory.assert_not_called()
        self.assertTrue(self.parking.gate_is_open)
