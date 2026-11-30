"""Registered/visitor operation: all ledgers and hardware here are temporary/mocked."""
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import Future
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from logic.core import Ledger
from logic.service import Parking
from ngoai_vi.audio import event_phrase
from ngoai_vi.lcd import event_lines
from tests.test_helpers import enable_ocr


class HybridLedgerTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name);self.ledger=Ledger(self.root/'parking.sqlite3')

    def test_registered_card_uses_saved_plate_owner_even_when_ocr_differs(self):
        self.ledger.register('04AABBCC','59A1-12345','An')
        result=self.ledger.scan_card('04AABBCC','30A-98765',now=100)
        self.assertEqual((result['plate'],result['owner'],result['card_type']),('59A1-12345','An','registered'))
        exit=self.ledger.scan_card('04AABBCC','12B1-16888',now=111)
        self.assertEqual((exit['action'],exit['plate'],exit['fee']),('exit','59A1-12345',10000))

    def test_new_uid_is_visitor_and_is_not_listed_as_registered(self):
        entry=self.ledger.scan_card('11223344','12-B1 168.88',now=100)
        self.assertEqual((entry['card_type'],entry['plate']),('visitor','12B1-16888'))
        self.assertEqual(self.ledger.snapshot()['cards'],[])
        exit=self.ledger.scan_card('11223344',None,now=121)
        self.assertEqual((exit['visit_id'],exit['fee']),(entry['visit_id'],15000))

    def test_visitor_no_ocr_still_enters_and_exits_by_uid(self):
        entry=self.ledger.scan_card('11223344',None,now=100)
        self.assertEqual(entry['plate'],'Chưa nhận diện')
        exit=self.ledger.scan_card('11223344',None,now=111)
        self.assertEqual((exit['action'],exit['plate'],exit['fee']),('exit','Chưa nhận diện',10000))

    def test_visitor_guess_is_information_not_an_admission_condition(self):
        entry=self.ledger.scan_card('11223344','12-81 168.88',now=100)
        self.assertEqual(entry['plate'],'12-81 168.88')
        self.assertEqual(self.ledger.scan_card('11223344','OTHER',now=110)['action'],'exit')

    def test_visitor_card_can_be_reused_for_new_vehicle_without_stale_plate(self):
        self.ledger.scan_card('11223344','12B1-16888',now=100)
        self.ledger.scan_card('11223344',now=110)
        entry=self.ledger.scan_card('11223344','30A-12345',now=120)
        self.assertEqual((entry['card_type'],entry['plate']),('visitor','30A-12345'))
        self.assertEqual(self.ledger.snapshot()['cards'],[])

    def test_visitor_can_register_without_changing_active_visit_or_fee(self):
        entry=self.ledger.scan_card('11223344','12B1-16888',now=100)
        self.ledger.register('11223344','30A-12345','Binh')
        self.assertEqual(len(self.ledger.snapshot()['cards']),1)
        exit=self.ledger.scan_card('11223344',now=111)
        self.assertEqual((exit['plate'],exit['fee'],exit['visit_id']),('12B1-16888',10000,entry['visit_id']))
        next_entry=self.ledger.scan_card('11223344',None,now=120)
        self.assertEqual((next_entry['plate'],next_entry['card_type']),('30A-12345','registered'))

    def test_same_plate_different_uid_never_exits_someone_elses_visit(self):
        first=self.ledger.scan_card('04AABBCC','12B1-16888',now=100)
        second=self.ledger.scan_card('11223344','12B1-16888',now=101)
        self.assertEqual(second['action'],'entry')
        self.assertNotEqual(first['visit_id'],second['visit_id'])
        self.ledger.scan_card('11223344',None,now=111)
        active=self.ledger.snapshot()['active']
        self.assertEqual([row['uid'] for row in active],['04AABBCC'])

    def test_full_lot_still_allows_existing_uid_to_exit_without_ocr(self):
        settings=self.ledger.settings();settings['capacity']=1;self.ledger.update_settings(settings)
        self.ledger.scan_card('04AABBCC',None,now=100)
        before=self.ledger.snapshot()
        with self.assertRaisesRegex(ValueError,'đầy'):self.ledger.scan_card('11223344',None,now=110)
        self.assertEqual(before,self.ledger.snapshot())
        self.assertEqual(self.ledger.scan_card('04AABBCC',None,now=111)['action'],'exit')

    def test_concurrent_entries_do_not_exceed_capacity(self):
        settings=self.ledger.settings();settings['capacity']=1;self.ledger.update_settings(settings)
        def admit(uid):
            try:return self.ledger.scan_card(uid,None,now=100)
            except ValueError:return None
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(admit,['04AABBCC','11223344']))
        self.assertEqual(sum(result is not None for result in results),1)

    def test_legacy_rows_are_registered_and_original_data_is_preserved(self):
        path=self.root/'legacy.sqlite3'
        with sqlite3.connect(path) as db:
            db.executescript("CREATE TABLE cards(uid TEXT PRIMARY KEY,plate TEXT NOT NULL,owner TEXT NOT NULL);"
                "INSERT INTO cards VALUES('04AABBCC','59A1-12345','An');"
                "CREATE TABLE visits(id INTEGER PRIMARY KEY,uid TEXT NOT NULL REFERENCES cards(uid),"
                "plate TEXT NOT NULL,entered REAL NOT NULL,exited REAL,entry_photo TEXT,exit_photo TEXT,fee INTEGER DEFAULT 0);"
                "INSERT INTO visits VALUES(1,'04AABBCC','OLD',100,120,'entry.jpg','exit.jpg',777);")
        db.close()
        migrated=Ledger(path);state=migrated.snapshot()
        self.assertEqual(state['cards'],[dict(uid='04AABBCC',plate='59A1-12345',owner='An')])
        self.assertEqual((state['last_exit']['fee'],state['last_exit']['entry_photo']),(777,'entry.jpg'))
        self.assertEqual(migrated.scan_card('04AABBCC',None,now=130)['card_type'],'registered')
        self.assertEqual(Ledger(path).snapshot()['cards'],state['cards'])

    def test_unknown_plate_is_announced_clearly_and_exit_still_reads_fee(self):
        self.ledger.scan_card('04AABBCC',None,now=100)
        exit=self.ledger.scan_card('04AABBCC',None,now=111);exit['ok']=True
        phrase=event_phrase(exit)
        self.assertIn('Xe ra.',phrase);self.assertIn('Chưa nhận diện biển số.',phrase)
        self.assertIn('mười nghìn đồng',phrase)
        self.assertEqual(event_lines(exit)[2],'Chua nhan dien')

    def test_invalid_uid_never_creates_a_visit(self):
        with self.assertRaises(ValueError):self.ledger.scan_card('not-a-card',None)
        self.assertEqual(self.ledger.snapshot()['recent'],[])

    def test_current_fee_tariff_and_rounding_are_preserved(self):
        settings=self.ledger.settings();settings.update(free_seconds=5,billing_seconds=10,fee_per_block=7000)
        self.ledger.update_settings(settings)
        for duration,fee in [(0,0),(5,0),(5.1,7000),(15,7000),(15.1,14000)]:
            self.ledger.scan_card('04AABBCC',None,now=100)
            self.assertEqual(self.ledger.scan_card('04AABBCC',None,now=100+duration)['fee'],fee)


class HybridServiceTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name);self.ledger=Ledger(self.root/'parking.sqlite3')
        self.parking=Parking(self.ledger,self.root);self.addCleanup(self.parking.close)
        self.engine=enable_ocr(self.parking,'12B1-16888');self.sequence=0
        def capture(**kwargs):
            self.sequence+=1;name=f'{self.sequence:032x}.jpg';(self.root/name).write_bytes(b'current frame');return name
        self.parking.camera.capture.side_effect=capture
        self.parking.lcd,self.parking.audio,self.parking.gate=Mock(),Mock(),Mock()
        for target in [self.parking.lcd,self.parking.audio,self.parking.gate]:
            done=Future();done.set_result(None);target.submit.return_value=done
        self.parking.wait_delay=Mock()

    def test_registered_ocr_mismatch_does_not_block_outputs(self):
        self.ledger.register('04AABBCC','59A1-12345','An')
        entry=self.parking.scan('04AABBCC')
        self.assertTrue(entry['ok']);self.assertEqual(entry['plate'],'59A1-12345')
        self.assertFalse(entry['ocr']['match']);self.assertTrue(entry['ocr']['accepted'])
        exit=self.parking.scan('04AABBCC')
        self.assertTrue(exit['ok']);self.assertEqual(exit['action'],'exit')
        self.assertEqual(self.parking.gate.submit.call_count,2)

    def test_visitor_unreadable_low_confidence_timeout_error_still_operate_by_card(self):
        for status in ['unreadable','low_confidence','timeout','error']:
            self.engine.recognize.return_value.update(status=status,plate=None,raw='12-81 168.88')
            entry=self.parking.scan('11223344');exit=self.parking.scan('11223344')
            self.assertTrue(entry['ok']);self.assertTrue(exit['ok']);self.assertEqual(exit['action'],'exit')
            self.assertTrue(entry['ocr']['accepted']);self.assertIn('the',entry['warning'].replace('thẻ','the'))
        self.assertEqual(self.parking.gate.submit.call_count,8)
        self.assertEqual(self.ledger.snapshot()['cards'],[])

    def test_exit_preserves_entry_photo_and_plate_even_if_new_ocr_differs(self):
        entry=self.parking.scan('11223344');photo=entry['ocr']['photo']
        self.engine.recognize.return_value['plate']='30A-12345'
        exit=self.parking.scan('11223344')
        self.assertTrue(exit['ok']);self.assertEqual(exit['plate'],entry['plate'])
        self.assertTrue((self.root/photo).is_file());self.assertFalse(exit['ocr']['match'])

    def test_camera_failure_and_missing_ocr_do_not_block_card(self):
        self.ledger.register('04AABBCC','59A1-12345','An')
        self.parking.camera.capture.side_effect=RuntimeError('no camera')
        self.assertTrue(self.parking.scan('04AABBCC')['ok'])
        self.assertEqual(self.parking.state['last_ocr']['status'],'error')
        self.parking.ocr=None
        self.assertEqual(self.parking.scan('04AABBCC')['action'],'exit')
        self.assertEqual(self.parking.gate.submit.call_count,2)

    def test_fresh_capture_is_used_for_automatic_ocr(self):
        self.parking.scan('11223344');self.parking.camera.capture.assert_called_once_with(fresh=True)
        self.engine.recognize.assert_called_once_with(self.root/('0'*31+'1.jpg'),self.parking.stop)

    def test_capacity_error_deletes_only_rejected_photo_and_does_not_open(self):
        settings=self.ledger.settings();settings['capacity']=1;self.ledger.update_settings(settings)
        self.parking.scan('04AABBCC')
        result=self.parking.scan('11223344')
        self.assertFalse(result['ok']);self.assertEqual(len(list(self.root.glob('*.jpg'))),1)
        self.assertEqual(self.parking.gate.submit.call_count,1)

    def test_simulation_needs_only_uid_and_never_reads_camera_or_ocr(self):
        result=self.parking.scan('11223344',simulated=True)
        self.assertTrue(result['ok']);self.assertEqual(result['plate'],'Chưa nhận diện')
        self.parking.camera.capture.assert_not_called();self.engine.recognize.assert_not_called()
        self.parking.gate.submit.assert_not_called();self.parking.audio.submit.assert_not_called()


if __name__=='__main__':unittest.main()
