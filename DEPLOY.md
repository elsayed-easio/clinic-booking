# نشر «عيادتي» على PythonAnywhere (رابط ثابت مجاني)

النتيجة: موقع شغال على مدار الساعة على رابط ثابت مثل
**`https://اسم-المستخدم.pythonanywhere.com`** حتى وجهازك مقفول.

> اختيار PythonAnywhere: الخطة المجانية تحفظ الملفات بشكل دائم، فقاعدة بيانات SQLite
> (`clinic.db`) لا تضيع، والموقع لا «ينام» مثل بعض الخدمات المجانية الأخرى.

الملف اللي هترفعه: **`clinic-booking-deploy.zip`** (في نفس المجلد ده).
فيه الكود فقط — من غير قاعدة بياناتك المحلية ولا أي كلمات سر.

في الخطوات تحت، استبدل `USERNAME` باسم المستخدم بتاعك على PythonAnywhere.

---

## 1) اعمل حساب
1. ادخل https://www.pythonanywhere.com واضغط **Pricing & signup** ← **Create a Beginner account** (مجاني).
2. اسم المستخدم اللي تختاره هيبقى جزء من الرابط، فاختار اسم مناسب (مثلاً `myclinic` ← `myclinic.pythonanywhere.com`).

## 2) ارفع الملف
1. من فوق افتح **Files**.
2. اضغط **Upload a file** واختار `clinic-booking-deploy.zip`.

## 3) فك الضغط وجهّز الإعدادات السرية
1. افتح **Consoles** ← **Bash**.
2. اكتب الأوامر دي سطر سطر:
   ```bash
   unzip clinic-booking-deploy.zip
   cd clinic-booking
   pip3 install --user -r requirements.txt
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
   آخر أمر هيطبع نص عشوائي طويل — انسخه.
3. افتح ملف الإعدادات:
   ```bash
   nano .env
   ```
   - `SECRET_KEY=` ← الصق النص العشوائي.
   - `ADMIN_PASSWORD=` ← اكتب كلمة سر **قوية** للمدير (دي اللي هتدخل بيها لوحة الإدارة).
   - `ADMIN_EMAIL=` ← بريد دخول المدير (ممكن تسيبه زي ما هو).
   - احفظ: `Ctrl+O` ثم `Enter`، واخرج: `Ctrl+X`.

> ⚠️ ملف `.env` فيه أسرارك — ماتبعتهوش لحد ومتنشرهوش.

## 4) اعمل تطبيق الويب
1. افتح **Web** ← **Add a new web app** ← **Next**.
2. اختار **Manual configuration** (مش Flask) ← اختار أحدث إصدار Python متاح ← **Next**.
3. في صفحة التطبيق، تحت **Code**، اضغط على رابط **WSGI configuration file**
   (اسمه زي `/var/www/USERNAME_pythonanywhere_com_wsgi.py`).
4. امسح كل اللي فيه، وحط بداله الـ 3 سطور دول، وغيّر `USERNAME`:
   ```python
   import sys
   sys.path.insert(0, "/home/USERNAME/clinic-booking")
   from wsgi import application
   ```
   ثم **Save**.
5. ارجع لصفحة **Web** وتحت **Static files** ضيف:
   | URL | Directory |
   |---|---|
   | `/static/` | `/home/USERNAME/clinic-booking/static` |
6. تحت **Security** فعّل **Force HTTPS**.
7. اضغط الزرار الأخضر **Reload** فوق.

✅ افتح `https://USERNAME.pythonanywhere.com` — ده الرابط الثابت اللي تبعته لأي حد.

## 5) التذكيرات (اختياري)
على الاستضافة مفيش مؤقت شغال في الخلفية، فبنعمل مهمة مجدولة:
1. افتح **Tasks**.
2. ضيف مهمة يومية (مثلاً الساعة `08:00` UTC) بالأمر:
   ```bash
   cd /home/USERNAME/clinic-booking && python3 send_reminders.py
   ```
المهمة بتبعت تذكير لكل ميعاد خلال الـ 24 ساعة الجاية. لو البريد مش مضبوط في `.env`،
التذكيرات بتتكتب في `reminders.log` عشان تتابعها يدويًا.

---

## حاجات لازم تعرفها
- **الحساب المجاني** لازم تدخل عليه مرة كل 3 شهور وتضغط **Run until 3 months from today** في صفحة Web، وإلا الموقع يتوقف.
- **لو حصل خطأ**: صفحة **Web** ← **Error log** هتقولك السبب. أشهر سبب: نسيت تملا `SECRET_KEY` أو `ADMIN_PASSWORD` في `.env`.
- **تحديث الكود بعدين**: ارفع الملفات الجديدة مكان القديمة (من غير ما تلمس `clinic.db` و `.env`)، واضغط **Reload**.
- **نسخة احتياطية**: نزّل ملف `clinic.db` من **Files** كل فترة — فيه كل الحسابات والحجوزات.
- **بيانات المرضى**: الموقع هيحفظ أسماء وأرقام حقيقية؛ لو هتستخدمه لعيادة فعلية، اكتب للمرضى إزاي بياناتهم هتُستخدم.
