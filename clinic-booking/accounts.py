"""حسابات المستخدمين: التسجيل، الدخول، حساب المدير، والحد من محاولات الدخول."""
import sqlite3
import time
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

import booking

MIN_PASSWORD = 8


def register(db, name, email, phone, password, confirm):
    name, email, phone = name.strip(), email.strip().lower(), phone.strip()
    booking.check_name(name)
    booking.check_phone(phone)
    if not email:
        raise ValueError("البريد الإلكتروني مطلوب لتسجيل الدخول")
    booking.check_email(email)
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"كلمة السر يجب ألا تقل عن {MIN_PASSWORD} أحرف")
    if password != confirm:
        raise ValueError("كلمتا السر غير متطابقتين")
    try:
        cursor = db.execute(
            "INSERT INTO users (name, email, phone, password_hash) VALUES (?, ?, ?, ?)",
            (name, email, phone, generate_password_hash(password)))
        db.commit()
    except sqlite3.IntegrityError:
        raise ValueError("هذا البريد مسجل بالفعل، سجّل الدخول")
    return cursor.lastrowid


def authenticate(db, email, password):
    """يرجع المستخدم إن كانت البيانات صحيحة، وإلا None."""
    user = db.execute("SELECT * FROM users WHERE email = ?",
                      (email.strip().lower(),)).fetchone()
    if user is None or not check_password_hash(user["password_hash"], password):
        return None
    return user


def get_user(db, user_id):
    return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def ensure_admin(db, email, password):
    """ينشئ حساب المدير أو يحدّث كلمة سره عند كل تشغيل."""
    email = email.strip().lower()
    hashed = generate_password_hash(password)
    row = db.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
    if row:
        db.execute("UPDATE users SET password_hash = ?, role = 'admin' WHERE id = ?",
                   (hashed, row["id"]))
    else:
        db.execute(
            "INSERT INTO users (name, email, phone, password_hash, role)"
            " VALUES ('مدير العيادة', ?, '-', ?, 'admin')", (email, hashed))
    db.commit()


class LoginLimiter:
    """يمنع تخمين كلمة السر: عدد محدود من المحاولات الخاطئة خلال فترة."""

    def __init__(self, max_attempts=5, window_seconds=15 * 60):
        self.max_attempts = max_attempts
        self.window = window_seconds
        self.failures = {}  # المفتاح -> أوقات المحاولات الخاطئة

    def _recent(self, key):
        now = time.monotonic()
        recent = [t for t in self.failures.get(key, []) if now - t < self.window]
        self.failures[key] = recent
        return recent

    def blocked(self, key):
        return len(self._recent(key)) >= self.max_attempts

    def fail(self, key):
        self._recent(key).append(time.monotonic())

    def reset(self, key):
        self.failures.pop(key, None)


def delete_patient(db, user_id, now=None):
    """يحذف حساب مريض: يلغي حجوزاته القادمة، ويحتفظ بالسابقة في سجل العيادة.

    كل الخطوات في معاملة واحدة (transaction): إما أن تنجح كلها أو لا يتغير شيء.
    """
    now = (now or datetime.now()).strftime("%Y-%m-%d %H:%M")
    user = get_user(db, user_id)
    if user is None:
        raise ValueError("الحساب غير موجود")
    if user["role"] != "patient":
        raise ValueError("لا يمكن حذف حساب المدير")
    with db:  # commit عند النجاح، و rollback تلقائي عند أي خطأ
        cancelled = db.execute(
            "UPDATE appointments SET status = 'cancelled'"
            " WHERE user_id = ? AND status = 'booked' AND (day || ' ' || time) > ?",
            (user_id, now)).rowcount
        db.execute("UPDATE appointments SET user_id = NULL WHERE user_id = ?", (user_id,))
        db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    return user["name"], cancelled
