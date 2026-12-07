"""كل ما يخص قاعدة البيانات (SQLite)."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS doctors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    specialty TEXT NOT NULL,
    start_hour INTEGER NOT NULL,
    end_hour INTEGER NOT NULL,
    slot_minutes INTEGER NOT NULL,
    active INTEGER NOT NULL DEFAULT 1   -- 0 = محذوف (نحتفظ به لسجل الحجوزات القديمة)
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
    phone TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'patient',   -- patient أو admin
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doctor_id INTEGER NOT NULL REFERENCES doctors(id),
    user_id INTEGER REFERENCES users(id),
    patient_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    email TEXT,
    day TEXT NOT NULL,
    time TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'booked',
    reminder_sent INTEGER NOT NULL DEFAULT 0
);

-- يمنع حجز نفس الميعاد مرتين حتى لو ضغط اثنان في نفس اللحظة
CREATE UNIQUE INDEX IF NOT EXISTS one_booking_per_slot
ON appointments (doctor_id, day, time) WHERE status != 'cancelled';
"""

SAMPLE_DOCTORS = [
    ("د. أحمد سمير", "أسنان", 10, 16, 30),
    ("د. منى عادل", "جلدية", 12, 18, 20),
    ("د. كريم حسن", "باطنة", 17, 22, 30),
]


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row  # للوصول للأعمدة بالاسم مثل القاموس
    db.execute("PRAGMA foreign_keys = ON")
    return db


def init_db(path):
    db = connect(path)
    db.executescript(SCHEMA)
    # قواعد البيانات القديمة (قبل الحسابات) ليس فيها عمود user_id
    columns = {row["name"] for row in db.execute("PRAGMA table_info(appointments)")}
    if "user_id" not in columns:
        db.execute("ALTER TABLE appointments ADD COLUMN user_id INTEGER REFERENCES users(id)")
    db.execute("CREATE INDEX IF NOT EXISTS appointments_by_user ON appointments (user_id)")
    # قواعد البيانات القديمة (قبل حذف الأطباء) ليس فيها عمود active
    doctor_columns = {row["name"] for row in db.execute("PRAGMA table_info(doctors)")}
    if "active" not in doctor_columns:
        db.execute("ALTER TABLE doctors ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
    if db.execute("SELECT COUNT(*) FROM doctors").fetchone()[0] == 0:
        db.executemany(
            "INSERT INTO doctors (name, specialty, start_hour, end_hour, slot_minutes)"
            " VALUES (?, ?, ?, ?, ?)", SAMPLE_DOCTORS)
    db.commit()
    db.close()
