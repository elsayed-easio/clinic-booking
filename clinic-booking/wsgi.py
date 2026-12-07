"""نقطة الدخول على الاستضافة (PythonAnywhere وغيرها).

الإعدادات السرية تُقرأ من ملف .env بجوار هذا الملف (انظر .env.example).
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)


def load_env(path):
    """يقرأ سطور KEY=VALUE من ملف .env إلى متغيرات البيئة."""
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as env:
        for line in env:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


load_env(os.path.join(BASE_DIR, ".env"))

for required in ("SECRET_KEY", "ADMIN_PASSWORD"):
    if not os.environ.get(required):
        raise RuntimeError(f"أضف {required} في ملف .env قبل تشغيل الموقع")

from app import create_app  # noqa: E402

application = create_app()
