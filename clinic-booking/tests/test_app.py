import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import accounts
import booking
import database
import reminders
from app import create_app


class ClinicTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "test.db")
        database.init_db(self.path)
        self.db = database.connect(self.path)
        self.now = datetime(2027, 1, 10, 9, 0)

    def tearDown(self):
        self.db.close()
        self.folder.cleanup()

    def book(self, time="10:00"):
        return booking.book(self.db, 1, "2027-01-10", time, "محمد علي",
                            "01012345678", now=self.now)

    def test_no_double_booking_and_cancel_frees_slot(self):
        number = self.book()
        with self.assertRaises(ValueError):
            self.book()
        booking.set_status(self.db, number, "cancelled")
        self.book()

    def test_bad_input(self):
        for args in [("2027-01-09", "10:00", "01012345678"),
                     ("2027-01-10", "03:00", "01012345678"),
                     ("2027-01-10", "10:00", "123")]:
            with self.assertRaises(ValueError):
                booking.book(self.db, 1, args[0], args[1], "محمد علي", args[2], now=self.now)

    def test_reminder_sent_once(self):
        os.environ.pop("SMTP_HOST", None)
        self.book()
        log = os.path.join(self.folder.name, "r.log")
        self.assertEqual(reminders.send_due_reminders(self.path, log, self.now), 1)
        self.assertEqual(reminders.send_due_reminders(self.path, log, self.now), 0)

    def test_cancel_own_only(self):
        alice = accounts.register(self.db, "علياء أحمد", "a@x.com", "01012345678",
                                  "password1", "password1")
        bob = accounts.register(self.db, "باسم علي", "b@x.com", "01112345678",
                                "password2", "password2")
        number = booking.book(self.db, 1, "2027-01-10", "10:00", "علياء أحمد",
                              "01012345678", now=self.now, user_id=alice)
        with self.assertRaises(ValueError):
            booking.cancel_own(self.db, bob, number, now=self.now)
        booking.cancel_own(self.db, alice, number, now=self.now)
        self.assertEqual(booking.user_appointments(self.db, alice)[0]["status"], "cancelled")

    def test_register_rules(self):
        accounts.register(self.db, "علياء أحمد", "A@x.com", "01012345678", "password1", "password1")
        with self.assertRaises(ValueError):  # نفس البريد بحروف مختلفة
            accounts.register(self.db, "علياء", "a@X.com", "01012345678", "password1", "password1")
        with self.assertRaises(ValueError):  # كلمة سر قصيرة
            accounts.register(self.db, "سامي", "s@x.com", "01012345678", "short", "short")
        self.assertIsNotNone(accounts.authenticate(self.db, "a@x.com", "password1"))
        self.assertIsNone(accounts.authenticate(self.db, "a@x.com", "wrong-pass"))

    def token(self, client, url="/login"):
        page = client.get(url).get_data(as_text=True)
        return re.search(r'name="csrf" value="(\w+)"', page).group(1)

    def test_web_flow(self):
        client = create_app(self.path, "secret-admin", "boss@clinic.test").test_client()
        token = self.token(client, "/")
        day = (datetime.now() + timedelta(days=1)).date().isoformat()
        booking_form = {"csrf": token, "doctor_id": 1, "day": day, "time": "10:00",
                        "name": "سارة محمود", "phone": "01112345678"}
        # بدون حساب: يُطلب تسجيل الدخول ولا يتم الحجز
        self.assertIn("/login", client.post("/", data=booking_form).headers["Location"])
        self.assertEqual(client.get("/my").status_code, 302)

        reply = client.post("/register", data={
            "csrf": token, "name": "سارة محمود", "email": "sara@x.com",
            "phone": "01112345678", "password": "sara-pass", "confirm": "sara-pass"},
            follow_redirects=True)
        self.assertIn("تم إنشاء حسابك", reply.get_data(as_text=True))
        reply = client.post("/", data=booking_form, follow_redirects=True)
        self.assertIn("تم الحجز بنجاح", reply.get_data(as_text=True))
        self.assertIn("د. أحمد سمير", client.get("/my").get_data(as_text=True))
        self.assertEqual(client.get("/admin").status_code, 403)  # المريض ليس مديرًا
        self.assertEqual(client.get("/admin/patients").status_code, 403)

        client.post("/logout", data={"csrf": token})
        token = self.token(client)  # الخروج يمسح الجلسة، فنأخذ رمز CSRF جديدًا
        client.post("/login", data={"csrf": token, "email": "boss@clinic.test",
                                    "password": "secret-admin"})
        self.assertIn("سارة محمود", client.get(f"/admin?day={day}").get_data(as_text=True))
        # المريض وحجزه القادم يظهران حتى لو كان الحجز في يوم آخر
        today_page = client.get("/admin").get_data(as_text=True)
        self.assertIn("الحجوزات القادمة", today_page)
        self.assertIn("<title>لوحة الإدارة · عيادتي</title>", today_page)
        self.assertIn(day, today_page)
        patients = client.get("/admin/patients?q=sara").get_data(as_text=True)
        self.assertIn("سارة محمود", patients)
        self.assertIn(f"{day} · 10:00", patients)
        self.assertNotIn("سارة محمود", client.get("/admin/patients?q=nobody").get_data(as_text=True))
        self.assertEqual(client.post("/", data={}).status_code, 400)  # بدون CSRF

    def test_login_lockout(self):
        client = create_app(self.path, "secret-admin", "boss@clinic.test").test_client()
        token = self.token(client)
        bad = {"csrf": token, "email": "boss@clinic.test", "password": "nope"}
        for _ in range(5):
            self.assertEqual(client.post("/login", data=bad).status_code, 200)
        good = dict(bad, password="secret-admin")
        self.assertEqual(client.post("/login", data=good).status_code, 429)

    def test_delete_patient(self):
        uid = accounts.register(self.db, "علياء أحمد", "a@x.com", "01012345678",
                                "password1", "password1")
        past = booking.book(self.db, 1, "2027-01-10", "10:00", "علياء أحمد",
                            "01012345678", now=self.now, user_id=uid)
        future = booking.book(self.db, 1, "2027-01-12", "11:00", "علياء أحمد",
                              "01012345678", now=self.now, user_id=uid)
        later = self.now + timedelta(days=1)  # الحجز الأول أصبح ماضيًا
        name, cancelled = accounts.delete_patient(self.db, uid, now=later)
        self.assertEqual((name, cancelled), ("علياء أحمد", 1))
        self.assertIsNone(accounts.get_user(self.db, uid))
        rows = {r["id"]: r for r in self.db.execute("SELECT * FROM appointments")}
        self.assertEqual((rows[past]["status"], rows[past]["user_id"]), ("booked", None))
        self.assertEqual(rows[future]["status"], "cancelled")
        self.assertIn("11:00", booking.available_slots(self.db, 1, "2027-01-12", later))
        admin = self.db.execute("SELECT id FROM users WHERE role = 'admin'").fetchone()
        if admin:
            with self.assertRaises(ValueError):
                accounts.delete_patient(self.db, admin["id"])

    def test_admin_patient_page_and_delete(self):
        app = create_app(self.path, "secret-admin", "boss@clinic.test")
        patient, admin = app.test_client(), app.test_client()
        token = self.token(patient, "/register")
        evil = "x'); alert('hack"
        patient.post("/register", data={
            "csrf": token, "name": evil, "email": "p@x.com", "phone": "01112345678",
            "password": "pass-1234", "confirm": "pass-1234"})
        uid = self.db.execute("SELECT id FROM users WHERE email = 'p@x.com'").fetchone()[0]
        base = (datetime.now() + timedelta(days=2)).date()
        for day, time in [(base + timedelta(days=1), "10:00"), (base, "11:00"), (base, "10:30")]:
            booking.book(self.db, 1, day.isoformat(), time, "مريض", "01112345678", user_id=uid)
        # المريض لا يستطيع رؤية الصفحة ولا الحذف
        self.assertEqual(patient.get(f"/admin/patients/{uid}").status_code, 403)
        self.assertEqual(patient.post(f"/admin/patients/{uid}/delete",
                                      data={"csrf": token}).status_code, 403)

        atoken = self.token(admin)
        admin.post("/login", data={"csrf": atoken, "email": "boss@clinic.test",
                                   "password": "secret-admin"})
        page = admin.get(f"/admin/patients/{uid}").get_data(as_text=True)
        rows = re.findall(r'(\d{4}-\d\d-\d\d)</a></td>\s*<td class="time">(\d\d:\d\d)', page)
        nxt = (base + timedelta(days=1)).isoformat()
        self.assertEqual(rows, [(base.isoformat(), "10:30"), (base.isoformat(), "11:00"),
                                (nxt, "10:00")])  # بالتاريخ ثم الساعة
        self.assertNotIn("x'); alert", page)    # الاسم لا يُحقن كـ JavaScript
        self.assertIn("x&#39;); alert", page)
        self.assertIn("onsubmit=\"return confirm(this.dataset.confirm)\"", page)

        reply = admin.post(f"/admin/patients/{uid}/delete", data={"csrf": atoken},
                           follow_redirects=True).get_data(as_text=True)
        self.assertIn("وإلغاء 3 حجز قادم", reply)
        self.assertEqual(admin.get(f"/admin/patients/{uid}").status_code, 404)
        # المريض المحذوف يخرج تلقائيًا
        self.assertEqual(patient.get("/my").status_code, 302)

    def test_add_doctor_rules(self):
        bad = [("د", "أطفال", 9, 17, 30),          # اسم قصير
               ("د. سارة", "", 9, 17, 30),          # بدون تخصص
               ("د. سارة", "أطفال", 17, 9, 30),     # النهاية قبل البداية
               ("د. سارة", "أطفال", 9, 17, 7),      # مدة غير مسموحة
               ("د. سارة", "أطفال", "x", 17, 30),   # ساعة ليست رقمًا
               ("د. أحمد سمير", "أسنان", 9, 17, 30)]  # اسم مكرر
        for args in bad:
            with self.assertRaises(ValueError, msg=args):
                booking.add_doctor(self.db, *args)
        new_id = booking.add_doctor(self.db, " د. سارة ", "أطفال", "9", "11", "45")
        # من 9 إلى 11 وكل كشف 45 دقيقة: 09:00 و 09:45 فقط (10:30 + 45 > 11:00)
        self.assertEqual(booking.available_slots(self.db, new_id, "2027-01-11", self.now),
                         ["09:00", "09:45"])

    def test_delete_doctor(self):
        past = self.book("10:00")
        future = booking.book(self.db, 1, "2027-01-12", "11:00", "محمد علي",
                              "01012345678", now=self.now)
        other = booking.book(self.db, 2, "2027-01-12", "13:00", "محمد علي",
                             "01012345678", now=self.now)
        later = self.now + timedelta(days=1)
        self.assertEqual(booking.delete_doctor(self.db, 1, now=later), ("د. أحمد سمير", 1))
        status = {r["id"]: r["status"] for r in self.db.execute("SELECT * FROM appointments")}
        self.assertEqual((status[past], status[future], status[other]),
                         ("booked", "cancelled", "booked"))
        with self.assertRaises(ValueError):  # لا يمكن الحجز مع طبيب محذوف
            booking.book(self.db, 1, "2027-01-12", "12:00", "محمد علي", "01012345678", now=later)
        with self.assertRaises(ValueError):  # ولا حذفه مرتين
            booking.delete_doctor(self.db, 1)
        self.assertEqual([d["id"] for d in booking.doctors_overview(self.db, later)], [2, 3])
        # جدول اليوم القديم ما زال يعرض اسم الطبيب
        self.assertEqual(booking.day_schedule(self.db, "2027-01-10")[0]["doctor_name"],
                         "د. أحمد سمير")
        # يمكن إضافة طبيب جديد بنفس اسم طبيب محذوف
        booking.add_doctor(self.db, "د. أحمد سمير", "أسنان", 10, 16, 30)

    def test_admin_doctors_page(self):
        app = create_app(self.path, "secret-admin", "boss@clinic.test")
        patient, admin = app.test_client(), app.test_client()
        token = self.token(patient, "/register")
        patient.post("/register", data={
            "csrf": token, "name": "مريض عادي", "email": "p@x.com", "phone": "01112345678",
            "password": "pass-1234", "confirm": "pass-1234"})
        self.assertEqual(patient.get("/admin/doctors").status_code, 403)
        self.assertEqual(patient.post("/admin/doctors/1/delete",
                                      data={"csrf": token}).status_code, 403)

        atoken = self.token(admin)
        admin.post("/login", data={"csrf": atoken, "email": "boss@clinic.test",
                                   "password": "secret-admin"})
        reply = admin.post("/admin/doctors", data={
            "csrf": atoken, "name": "د. سارة <b>", "specialty": "أطفال",
            "start_hour": "9", "end_hour": "13", "slot_minutes": "20"},
            follow_redirects=True).get_data(as_text=True)
        self.assertIn("تمت إضافة", reply)
        self.assertIn("د. سارة &lt;b&gt;", reply)   # الاسم يُعرض كنص لا كـ HTML
        self.assertIn("د. سارة &lt;b&gt;", patient.get("/").get_data(as_text=True))

        reply = admin.post("/admin/doctors", data={
            "csrf": atoken, "name": "د. خطأ", "specialty": "أطفال",
            "start_hour": "15", "end_hour": "10", "slot_minutes": "20"},
            follow_redirects=True).get_data(as_text=True)
        self.assertIn("ساعة النهاية يجب أن تكون بعد ساعة البداية", reply)
        self.assertIn('value="د. خطأ"', reply)  # البيانات تبقى في النموذج بعد الخطأ

        reply = admin.post("/admin/doctors/2/delete", data={"csrf": atoken},
                           follow_redirects=True).get_data(as_text=True)
        self.assertIn("تم حذف د. منى عادل", reply)
        self.assertNotIn("د. منى عادل", patient.get("/").get_data(as_text=True))
        tomorrow = (datetime.now() + timedelta(days=1)).date().isoformat()
        self.assertEqual(patient.get(f"/slots?doctor_id=2&day={tomorrow}").status_code, 400)

    def test_old_database_upgrade(self):
        old = os.path.join(self.folder.name, "old.db")
        db = database.connect(old)
        db.executescript(
            "CREATE TABLE doctors (id INTEGER PRIMARY KEY, name TEXT, specialty TEXT,"
            " start_hour INTEGER, end_hour INTEGER, slot_minutes INTEGER);"
            "INSERT INTO doctors VALUES (1, 'د. قديم', 'باطنة', 9, 12, 30);"
            "CREATE TABLE appointments (id INTEGER PRIMARY KEY, doctor_id INTEGER,"
            " patient_name TEXT, phone TEXT, email TEXT, day TEXT, time TEXT,"
            " status TEXT DEFAULT 'booked', reminder_sent INTEGER DEFAULT 0);"
            "INSERT INTO appointments (doctor_id, patient_name, phone, day, time)"
            " VALUES (1, 'قديم', '01012345678', '2027-01-10', '10:00');")
        db.close()
        database.init_db(old)
        db = database.connect(old)
        row = db.execute("SELECT * FROM appointments").fetchone()
        self.assertEqual((row["patient_name"], row["user_id"]), ("قديم", None))
        self.assertEqual(db.execute("SELECT active FROM doctors").fetchone()[0], 1)
        db.close()

if __name__ == "__main__":
    unittest.main()
