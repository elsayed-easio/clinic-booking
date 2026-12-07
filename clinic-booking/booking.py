"""منطق الحجز: المواعيد المتاحة، التحقق من البيانات، الحجز والإلغاء."""
import re
import sqlite3
from datetime import date, datetime, timedelta

MAX_DAYS_AHEAD = 30


def all_slots(doctor):
    """كل مواعيد يوم عمل الطبيب، مثل ['10:00', '10:30', ...]."""
    slots = []
    minutes = doctor["start_hour"] * 60
    while minutes + doctor["slot_minutes"] <= doctor["end_hour"] * 60:
        slots.append(f"{minutes // 60:02d}:{minutes % 60:02d}")
        minutes += doctor["slot_minutes"]
    return slots


def parse_day(text, now):
    try:
        day = date.fromisoformat(text)
    except (TypeError, ValueError):
        raise ValueError("التاريخ غير صحيح")
    if day < now.date():
        raise ValueError("لا يمكن الحجز في تاريخ مضى")
    if day > now.date() + timedelta(days=MAX_DAYS_AHEAD):
        raise ValueError(f"الحجز متاح خلال {MAX_DAYS_AHEAD} يومًا فقط")
    return day


def get_doctor(db, doctor_id):
    doctor = db.execute("SELECT * FROM doctors WHERE id = ? AND active = 1",
                        (doctor_id,)).fetchone()
    if doctor is None:
        raise ValueError("اختر طبيبًا من القائمة")
    return doctor


def available_slots(db, doctor_id, day_text, now=None):
    now = now or datetime.now()
    day = parse_day(day_text, now)
    doctor = get_doctor(db, doctor_id)
    rows = db.execute(
        "SELECT time FROM appointments"
        " WHERE doctor_id = ? AND day = ? AND status != 'cancelled'",
        (doctor_id, day.isoformat()))
    taken = {row["time"] for row in rows}  # مجموعة (set)
    return [
        slot for slot in all_slots(doctor)
        if slot not in taken
        and datetime.fromisoformat(f"{day.isoformat()} {slot}") > now
    ]


def check_name(name):
    if len(name) < 3:
        raise ValueError("اكتب الاسم بالكامل")


def check_phone(phone):
    if not re.fullmatch(r"01[0125][0-9]{8}", phone):
        raise ValueError("رقم الموبايل يجب أن يكون 11 رقمًا مصريًا")


def check_email(email):
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("البريد الإلكتروني غير صحيح")


def book(db, doctor_id, day, time, name, phone, email="", now=None, user_id=None):
    name, phone, email = name.strip(), phone.strip(), email.strip()
    check_name(name)
    check_phone(phone)
    check_email(email)
    if time not in available_slots(db, doctor_id, day, now):
        raise ValueError("هذا الميعاد غير متاح، اختر ميعادًا آخر")
    try:
        cursor = db.execute(
            "INSERT INTO appointments"
            " (doctor_id, user_id, patient_name, phone, email, day, time)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (doctor_id, user_id, name, phone, email, day, time))
        db.commit()
    except sqlite3.IntegrityError:
        raise ValueError("تم حجز هذا الميعاد للتو، اختر ميعادًا آخر")
    return cursor.lastrowid


def user_appointments(db, user_id):
    return db.execute(
        "SELECT a.*, d.name AS doctor_name, d.specialty FROM appointments a"
        " JOIN doctors d ON d.id = a.doctor_id"
        " WHERE a.user_id = ? ORDER BY a.day DESC, a.time DESC", (user_id,)).fetchall()


def cancel_own(db, user_id, appointment_id, now=None):
    """المريض يلغي حجزه هو فقط، وقبل موعده."""
    now = now or datetime.now()
    row = db.execute("SELECT * FROM appointments WHERE id = ? AND user_id = ?",
                     (appointment_id, user_id)).fetchone()
    if row is None:
        raise ValueError("الحجز غير موجود")
    if row["status"] != "booked":
        raise ValueError("لا يمكن إلغاء هذا الحجز")
    if datetime.fromisoformat(f"{row['day']} {row['time']}") <= now:
        raise ValueError("لا يمكن إلغاء ميعاد بدأ أو انتهى")
    db.execute("UPDATE appointments SET status = 'cancelled' WHERE id = ?",
               (appointment_id,))
    db.commit()


def day_stats(db, day):
    counts = {"booked": 0, "done": 0, "cancelled": 0}
    for row in db.execute("SELECT status, COUNT(*) AS n FROM appointments"
                          " WHERE day = ? GROUP BY status", (day,)):
        counts[row["status"]] = row["n"]
    counts["total"] = counts["booked"] + counts["done"]
    return counts


def day_schedule(db, day):
    return db.execute(
        "SELECT a.*, d.name AS doctor_name FROM appointments a"
        " JOIN doctors d ON d.id = a.doctor_id"
        " WHERE a.day = ? ORDER BY a.time, d.name", (day,)).fetchall()


def set_status(db, appointment_id, status):
    if status not in ("booked", "done", "cancelled"):
        raise ValueError("حالة غير معروفة")
    try:
        db.execute("UPDATE appointments SET status = ? WHERE id = ?",
                   (status, appointment_id))
        db.commit()
    except sqlite3.IntegrityError:
        raise ValueError("الميعاد محجوز لمريض آخر")


def upcoming(db, now=None, limit=50):
    """الحجوزات القادمة (من الآن) لكل الأطباء."""
    now = now or datetime.now()
    return db.execute(
        "SELECT a.*, d.name AS doctor_name FROM appointments a"
        " JOIN doctors d ON d.id = a.doctor_id"
        " WHERE a.status = 'booked' AND (a.day || ' ' || a.time) > ?"
        " ORDER BY a.day, a.time LIMIT ?",
        (now.strftime("%Y-%m-%d %H:%M"), limit)).fetchall()


def patients(db, search="", now=None):
    """كل المرضى المسجلين مع عدد حجوزاتهم وأقرب ميعاد قادم."""
    now = (now or datetime.now()).strftime("%Y-%m-%d %H:%M")
    like = f"%{search.strip()}%"
    return db.execute(
        "SELECT u.id, u.name, u.email, u.phone, u.created_at,"
        " (SELECT COUNT(*) FROM appointments a WHERE a.user_id = u.id) AS total,"
        " (SELECT a.day || ' ' || a.time FROM appointments a"
        "   WHERE a.user_id = u.id AND a.status = 'booked'"
        "   AND (a.day || ' ' || a.time) > ? ORDER BY a.day, a.time LIMIT 1) AS next_visit"
        " FROM users u WHERE u.role = 'patient'"
        " AND (u.name LIKE ? OR u.phone LIKE ? OR u.email LIKE ?)"
        " ORDER BY u.created_at DESC", (now, like, like, like)).fetchall()


def patient_appointments(db, user_id):
    """كل حجوزات مريض مرتبة بالتاريخ ثم الساعة (من الأقدم للأحدث)."""
    return db.execute(
        "SELECT a.*, d.name AS doctor_name, d.specialty FROM appointments a"
        " JOIN doctors d ON d.id = a.doctor_id"
        " WHERE a.user_id = ? ORDER BY a.day, a.time", (user_id,)).fetchall()


SLOT_CHOICES = (10, 15, 20, 30, 45, 60)


def add_doctor(db, name, specialty, start_hour, end_hour, slot_minutes):
    """يضيف طبيبًا جديدًا بعد التحقق من كل البيانات."""
    name, specialty = (name or "").strip(), (specialty or "").strip()
    if len(name) < 3:
        raise ValueError("اكتب اسم الطبيب بالكامل")
    if len(specialty) < 2:
        raise ValueError("اكتب التخصص")
    try:
        start, end, slot = int(start_hour), int(end_hour), int(slot_minutes)
    except (TypeError, ValueError):
        raise ValueError("مواعيد العمل غير صحيحة")
    if not (0 <= start < end <= 24):
        raise ValueError("ساعة النهاية يجب أن تكون بعد ساعة البداية")
    if slot not in SLOT_CHOICES:
        raise ValueError("مدة الكشف غير مسموحة")
    if (end - start) * 60 < slot:
        raise ValueError("فترة العمل أقصر من مدة كشف واحد")
    if db.execute("SELECT 1 FROM doctors WHERE name = ? AND active = 1", (name,)).fetchone():
        raise ValueError("يوجد طبيب بنفس الاسم")
    cursor = db.execute(
        "INSERT INTO doctors (name, specialty, start_hour, end_hour, slot_minutes)"
        " VALUES (?, ?, ?, ?, ?)", (name, specialty, start, end, slot))
    db.commit()
    return cursor.lastrowid


def doctors_overview(db, now=None):
    """كل الأطباء مع عدد مواعيد اليوم وعدد الحجوزات القادمة."""
    now = now or datetime.now()
    return db.execute(
        "SELECT d.*,"
        " (SELECT COUNT(*) FROM appointments a WHERE a.doctor_id = d.id"
        "   AND a.status = 'booked' AND (a.day || ' ' || a.time) > ?) AS upcoming"
        " FROM doctors d WHERE d.active = 1 ORDER BY d.id",
        (now.strftime("%Y-%m-%d %H:%M"),)).fetchall()


def delete_doctor(db, doctor_id, now=None):
    """حذف ناعم: يختفي الطبيب من الحجز، وتُلغى حجوزاته القادمة، ويبقى سجله القديم."""
    now = (now or datetime.now()).strftime("%Y-%m-%d %H:%M")
    doctor = db.execute("SELECT * FROM doctors WHERE id = ? AND active = 1",
                        (doctor_id,)).fetchone()
    if doctor is None:
        raise ValueError("الطبيب غير موجود")
    with db:  # معاملة واحدة: إما كل الخطوات أو لا شيء
        cancelled = db.execute(
            "UPDATE appointments SET status = 'cancelled'"
            " WHERE doctor_id = ? AND status = 'booked' AND (day || ' ' || time) > ?",
            (doctor_id, now)).rowcount
        db.execute("UPDATE doctors SET active = 0 WHERE id = ?", (doctor_id,))
    return doctor["name"], cancelled
