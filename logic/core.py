"""Persistent parking ledger. All mutations use SQLite transactions."""
from config.settings import parking as config
import math
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from logic.plate_ocr import normalize_plate

DEFAULT_SETTINGS = config.DEFAULT_SETTINGS


def normalize_uid(value):
    """Chuẩn hóa UID dạng hex, bỏ dấu phân cách và giới hạn số byte hợp lệ."""
    uid = re.sub(r"[ :\-]", "", str(value)).upper()
    if not re.fullmatch(rf"(?:[0-9A-F]{{2}}){{{config.UID_MIN_BYTES},{config.UID_MAX_BYTES}}}", uid):
        raise ValueError(f"UID cần {config.UID_MIN_BYTES}–{config.UID_MAX_BYTES} byte dạng hex, ví dụ 04AABBCC.")
    return uid


class Ledger:
    def __init__(self, path):
        """Tạo schema nếu thiếu; chỉ chèn mặc định chưa có để giữ cấu hình đã lưu."""
        self.path = str(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS cards(
                    uid TEXT PRIMARY KEY, plate TEXT NOT NULL, owner TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS visitor_cards(
                    uid TEXT PRIMARY KEY REFERENCES cards(uid));
                CREATE TABLE IF NOT EXISTS visits(
                    id INTEGER PRIMARY KEY, uid TEXT NOT NULL REFERENCES cards(uid),
                    plate TEXT NOT NULL, entered REAL NOT NULL, exited REAL,
                    entry_photo TEXT, exit_photo TEXT, fee INTEGER DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS one_active_visit
                    ON visits(uid) WHERE exited IS NULL;
                CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value INTEGER NOT NULL);
                DELETE FROM settings WHERE key IN ('hourly_fee','free_minutes','threshold_cm','require_vehicle');
            """)
            db.executemany('INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)', DEFAULT_SETTINGS.items())

    @contextmanager
    def connect(self):
        """Mỗi thao tác dùng kết nối riêng; tự commit/rollback và luôn đóng SQLite."""
        db = sqlite3.connect(self.path, timeout=config.DB_TIMEOUT_SECONDS)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            with db:
                yield db
        finally:
            db.close()

    def settings(self):
        """Lấy cấu hình đang áp dụng trong SQLite, không đọc lại mặc định từ mã."""
        with self.connect() as db:
            return dict(db.execute('SELECT key,value FROM settings').fetchall())

    def update_settings(self, data):
        """Kiểm tra đủ trường và giới hạn; không hạ sức chứa dưới số xe đang đỗ."""
        limits = config.SETTING_LIMITS
        if set(data) != set(limits):
            raise ValueError('Thiếu hoặc thừa mục cấu hình.')
        for key, value in data.items():
            if type(value) is not int or not limits[key][0] <= value <= limits[key][1]:
                raise ValueError('Giá trị không hợp lệ: ' + key)
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            count = db.execute('SELECT count(*) FROM visits WHERE exited IS NULL').fetchone()[0]
            if data['capacity'] < count:
                raise ValueError('Sức chứa không thể nhỏ hơn số xe đang đỗ.')
            db.executemany('UPDATE settings SET value=? WHERE key=?', [(v,k) for k,v in data.items()])

    def register(self, uid, plate, owner=''):
        """Đăng ký hoặc cập nhật thẻ; bỏ nhãn vãng lai nhưng giữ nguyên lượt cũ."""
        uid = normalize_uid(uid)
        plate, owner = str(plate).strip().upper(), str(owner).strip()
        if not plate or len(plate)>config.PLATE_MAX_LENGTH or len(owner)>config.OWNER_MAX_LENGTH:
            raise ValueError(f'Nhập biển số tối đa {config.PLATE_MAX_LENGTH} ký tự, tên tối đa {config.OWNER_MAX_LENGTH} ký tự.')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('INSERT INTO cards VALUES(?,?,?) ON CONFLICT(uid) DO UPDATE SET plate=excluded.plate,owner=excluded.owner', (uid,plate,owner))
            db.execute('DELETE FROM visitor_cards WHERE uid=?', (uid,))
        return uid

    def scan(self, uid, photo=None, now=None):
        """Lối gọi tương thích để xử lý thẻ không kèm kết quả OCR."""
        return self.scan_card(uid, photo=photo, now=now)

    def scan_plate(self, uid, plate, photo=None, now=None):
        """Lối gọi xử lý thẻ có biển số OCR dự kiến."""
        return self.scan_card(uid, ocr_plate=plate, photo=photo, now=now)

    def scan_card(self, uid, ocr_plate=None, photo=None, now=None):
        """Registered and visitor cards share a UID-only entry/exit ledger."""
        uid = normalize_uid(uid)
        now = time.time() if now is None else now
        if type(now) not in (int, float) or not math.isfinite(now):
            raise ValueError('Thời điểm lượt xe không hợp lệ.')
        candidate = str(ocr_plate).strip().upper() if isinstance(ocr_plate, str) else ''
        candidate = (normalize_plate(candidate) or candidate[:config.PLATE_MAX_LENGTH]) if re.search(r'[A-Z0-9]', candidate) else ''
        with self.connect() as db:
            # Giữ khóa ghi từ lúc đọc thẻ/sức chứa đến lúc commit: hai xe không lấy cùng chỗ.
            db.execute('BEGIN IMMEDIATE')
            card = db.execute('SELECT * FROM cards WHERE uid=?', (uid,)).fetchone()
            visitor = db.execute('SELECT 1 FROM visitor_cards WHERE uid=?', (uid,)).fetchone()
            registered = card is not None and visitor is None
            card_type = 'registered' if registered else 'visitor'
            owner = card['owner'] if registered else ''
            visit = db.execute('SELECT * FROM visits WHERE uid=? AND exited IS NULL', (uid,)).fetchone()
            settings = dict(db.execute('SELECT key,value FROM settings').fetchall())
            # Xử lý xe ra trước nhánh kiểm tra bãi đầy; UID quyết định lượt, OCR không quyết định.
            if visit:
                duration = max(0, now - visit['entered'])
                billable = max(0, duration - settings['free_seconds'])
                # Dùng biểu phí tại lúc ra và làm tròn lên từng block, không làm tròn tiền trung gian.
                fee = math.ceil(billable/settings['billing_seconds'])*settings['fee_per_block']
                db.execute('UPDATE visits SET exited=?,exit_photo=?,fee=? WHERE id=?',
                           (now, photo, fee, visit['id']))
                return dict(action='exit', plate=visit['plate'], uid=uid, fee=fee,
                            visit_id=visit['id'], card_type=card_type, owner=owner,
                            entered=visit['entered'], exited=now)
            count = db.execute('SELECT count(*) FROM visits WHERE exited IS NULL').fetchone()[0]
            if count >= settings['capacity']:
                raise ValueError('Bãi đã đầy. Xe đang đỗ vẫn có thể ra.')
            plate = card['plate'] if registered else (candidate or 'Chưa nhận diện')
            if card is None:
                db.execute('INSERT INTO cards(uid,plate,owner) VALUES(?,?,?)', (uid, plate, ''))
                db.execute('INSERT INTO visitor_cards(uid) VALUES(?)', (uid,))
            cursor = db.execute('INSERT INTO visits(uid,plate,entered,entry_photo) VALUES(?,?,?,?)',
                                (uid, plate, now, photo))
            return dict(action='entry', plate=plate, uid=uid, fee=0, visit_id=cursor.lastrowid,
                        card_type=card_type, owner=owner, entered=now, exited=None)

    def clear_history(self):
        """Delete completed visits atomically; retain active parking sessions."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute('SELECT entry_photo,exit_photo FROM visits WHERE exited IS NOT NULL').fetchall()
            photos = {name for row in rows for name in row if name}
            deleted = db.execute('DELETE FROM visits WHERE exited IS NOT NULL').rowcount
            # Keep any photo still referenced by an active visit.
            remaining = {name for row in db.execute('SELECT entry_photo,exit_photo FROM visits') for name in row if name}
        return deleted, photos-remaining

    def reset_all(self):
        """Reset business data in one transaction, retaining the database schema."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            counts = {name: db.execute('SELECT count(*) FROM '+name).fetchone()[0]
                      for name in ('visits', 'visitor_cards', 'cards')}
            # Children precede their parents because foreign keys stay enabled.
            for name in ('visits', 'visitor_cards', 'cards', 'settings'):
                db.execute('DELETE FROM '+name)
            db.executemany('INSERT INTO settings(key,value) VALUES(?,?)', DEFAULT_SETTINGS.items())
        return counts

    def snapshot(self):
        """Tổng hợp xe, lịch sử và phí đã ghi nhận cho giao diện quản lý."""
        with self.connect() as db:
            active = [dict(r) for r in db.execute('SELECT * FROM visits WHERE exited IS NULL ORDER BY entered DESC')]
            recent = [dict(r) for r in db.execute('SELECT * FROM visits ORDER BY id DESC LIMIT ?', (config.HISTORY_LIMIT,))]
            cards = [dict(r) for r in db.execute(
                'SELECT * FROM cards WHERE uid NOT IN (SELECT uid FROM visitor_cards) ORDER BY plate')]
            revenue = db.execute('SELECT coalesce(sum(fee),0) FROM visits WHERE exited IS NOT NULL').fetchone()[0]
            row=db.execute('SELECT * FROM visits WHERE exited IS NOT NULL ORDER BY exited DESC,id DESC LIMIT 1').fetchone()
            last_exit=dict(row) if row else None
        settings = self.settings()
        return dict(settings=settings, active=active, recent=recent, cards=cards,
                    occupied=len(active), available=max(0,settings['capacity']-len(active)), revenue=revenue,
                    last_exit=last_exit)
