"""التذكير التلقائي قبل الميعاد بـ 24 ساعة."""
import os
import smtplib
import threading
import time
from datetime import datetime, timedelta
from email.message import EmailMessage

import database

CHECK_EVERY_SECONDS = 60


def send_email(to, text):
    message = EmailMessage()
    message["Subject"] = "تذكير بميعاد العيادة"
    message["From"] = os.environ["SMTP_USER"]
    message["To"] = to
    message.set_content(text)
    with smtplib.SMTP_SSL(os.environ["SMTP_HOST"], 465, timeout=20) as server:
        server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        server.send_message(message)


def deliver(appointment, log_path):
    """يرسل بالبريد إن كان مُعدًّا، وإلا يسجل التذكير في ملف."""
    text = (f"أهلاً {appointment['patient_name']}، نذكرك بميعادك مع "
            f"{appointment['doctor_name']} يوم {appointment['day']} "
            f"الساعة {appointment['time']}.")
    if appointment["email"] and os.environ.get("SMTP_HOST"):
        send_email(appointment["email"], text)
    else:
        with open(log_path, "a", encoding="utf-8") as log:
            log.write(f"[لم يُرسل - للمتابعة يدويًا] {appointment['phone']}: {text}\n")


def send_due_reminders(db_path, log_path="reminders.log", now=None):
    now = now or datetime.now()
    limit = now + timedelta(hours=24)
    db = database.connect(db_path)
    rows = db.execute(
        "SELECT a.*, d.name AS doctor_name FROM appointments a"
        " JOIN doctors d ON d.id = a.doctor_id"
        " WHERE a.status = 'booked' AND a.reminder_sent = 0"
        " AND (a.day || ' ' || a.time) > ? AND (a.day || ' ' || a.time) <= ?",
        (now.strftime("%Y-%m-%d %H:%M"), limit.strftime("%Y-%m-%d %H:%M"))).fetchall()
    count = 0
    for appointment in rows:
        try:
            deliver(appointment, log_path)
        except (OSError, KeyError, smtplib.SMTPException) as error:
            print("فشل التذكير، ستتم إعادة المحاولة:", error)
            continue
        db.execute("UPDATE appointments SET reminder_sent = 1 WHERE id = ?",
                   (appointment["id"],))
        db.commit()
        count += 1
    db.close()
    return count


def start_scheduler(db_path):
    def loop():
        while True:
            try:
                send_due_reminders(db_path)
            except Exception as error:  # حتى لا يتوقف المؤقت أبدًا
                print("خطأ في التذكيرات:", error)
            time.sleep(CHECK_EVERY_SECONDS)

    threading.Thread(target=loop, daemon=True).start()
