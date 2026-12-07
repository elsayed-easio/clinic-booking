"""إرسال تذكيرات المواعيد مرة واحدة ثم الخروج.

على الاستضافة لا يعمل المؤقت الداخلي، فنشغّل هذا الملف كمهمة مجدولة:
    python send_reminders.py
"""
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")  # طباعة العربي في أي تيرمنال

import wsgi  # يقرأ .env ويجهّز قاعدة البيانات  # noqa: F401
from app import DEFAULT_DB
from reminders import send_due_reminders

if __name__ == "__main__":
    log = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reminders.log")
    print("تم إرسال", send_due_reminders(DEFAULT_DB, log), "تذكير")
