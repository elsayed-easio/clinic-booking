"""نقطة تشغيل الموقع: python app.py"""
import os
import secrets
from datetime import date, datetime, timedelta
from functools import wraps

from flask import (Flask, abort, flash, g, jsonify, redirect, render_template,
                   request, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix

import accounts
import booking
import database
import reminders

# مسار ثابت بجوار الكود، حتى لا تتغير قاعدة البيانات حسب المجلد الذي نشغّل منه
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.environ.get("DB_PATH") or os.path.join(BASE_DIR, "clinic.db")

STATUS_NAMES = {"booked": "محجوز", "done": "تم الكشف", "cancelled": "ملغي"}


def create_app(db_path=None, admin_password=None, admin_email=None):
    db_path = db_path or DEFAULT_DB
    app = Flask(__name__)
    app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      # على الاستضافة (HTTPS) لا يُرسَل الكوكي إلا عبر اتصال مشفّر
                      SESSION_COOKIE_SECURE=os.environ.get("HTTPS") == "1")
    if os.environ.get("BEHIND_PROXY") == "1":
        # الاستضافة تمرر الطلبات عبر بروكسي: نأخذ IP الزائر الحقيقي منه
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    password = admin_password or os.environ.get("ADMIN_PASSWORD")
    admin_email = admin_email or os.environ.get("ADMIN_EMAIL", "admin@clinic.local")
    if not password:
        password = secrets.token_urlsafe(8)
        print(f"\n>>> دخول الإدارة: {admin_email} / {password}\n")

    database.init_db(db_path)
    setup_db = database.connect(db_path)
    accounts.ensure_admin(setup_db, admin_email, password)
    setup_db.close()
    limiter = accounts.LoginLimiter()

    def get_db():
        if "db" not in g:
            g.db = database.connect(db_path)
        return g.db

    @app.teardown_appcontext
    def close_db(_error):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    @app.before_request
    def check_csrf_and_load_user():
        if request.method == "POST":
            sent = request.form.get("csrf", "")
            if not session.get("csrf") or not secrets.compare_digest(sent, session["csrf"]):
                abort(400)
        user_id = session.get("user_id")
        g.user = accounts.get_user(get_db(), user_id) if user_id else None
        if user_id and g.user is None:
            session.clear()

    @app.context_processor
    def template_globals():
        if "csrf" not in session:
            session["csrf"] = secrets.token_hex(16)
        return {"csrf": session["csrf"], "user": g.get("user"),
                "status_names": STATUS_NAMES}

    def login_required(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if g.user is None:
                flash("سجّل الدخول أولاً للمتابعة", "info")
                return redirect(url_for("login", next=request.path))
            return view(*args, **kwargs)
        return wrapper

    def admin_required(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("login", next=request.path))
            if g.user["role"] != "admin":
                abort(403)
            return view(*args, **kwargs)
        return wrapper

    def start_session(user):
        csrf = session.get("csrf")
        session.clear()  # جلسة جديدة بعد الدخول
        session["user_id"] = user["id"]
        session["csrf"] = csrf or secrets.token_hex(16)

    def safe_next(default):
        target = request.args.get("next", "")
        if target.startswith("/") and not target.startswith("//"):
            return target
        return default

    @app.route("/", methods=["GET", "POST"])
    def home():
        if request.method == "POST":
            if g.user is None:
                return redirect(url_for("login", next=url_for("home")))
            form = request.form
            try:
                number = booking.book(
                    get_db(), form.get("doctor_id", type=int), form.get("day", ""),
                    form.get("time", ""), form.get("name", ""),
                    form.get("phone", ""), form.get("email", ""),
                    user_id=g.user["id"])
                flash(f"تم الحجز بنجاح ✅ رقم الحجز: {number}", "success")
                return redirect(url_for("my_appointments"))
            except ValueError as error:
                flash(str(error), "error")
        doctors = get_db().execute("SELECT * FROM doctors WHERE active = 1").fetchall()
        today = date.today()
        defaults = {}
        if g.user is not None and g.user["role"] == "patient":
            defaults = {"name": g.user["name"], "phone": g.user["phone"],
                        "email": g.user["email"]}
        return render_template(
            "book.html", doctors=doctors, today=today.isoformat(),
            last=(today + timedelta(days=booking.MAX_DAYS_AHEAD)).isoformat(),
            form=request.form if request.method == "POST" else defaults)

    @app.route("/slots")
    def slots():
        try:
            free = booking.available_slots(
                get_db(), request.args.get("doctor_id", type=int),
                request.args.get("day", ""))
        except ValueError as error:
            return jsonify(error=str(error)), 400
        return jsonify(slots=free)

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if g.user is not None:
            return redirect(url_for("home"))
        if request.method == "POST":
            form = request.form
            try:
                user_id = accounts.register(
                    get_db(), form.get("name", ""), form.get("email", ""),
                    form.get("phone", ""), form.get("password", ""),
                    form.get("confirm", ""))
                start_session(accounts.get_user(get_db(), user_id))
                flash("أهلاً بك! تم إنشاء حسابك بنجاح", "success")
                return redirect(safe_next(url_for("home")))
            except ValueError as error:
                flash(str(error), "error")
        return render_template("register.html", form=request.form)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            key = f"{request.remote_addr}|{email}"
            if limiter.blocked(key):
                flash("محاولات كثيرة خاطئة. حاول مرة أخرى بعد 15 دقيقة", "error")
                return render_template("login.html", email=email), 429
            user = accounts.authenticate(get_db(), email, request.form.get("password", ""))
            if user is None:
                limiter.fail(key)
                flash("البريد أو كلمة السر غير صحيحة", "error")
                return render_template("login.html", email=email)
            limiter.reset(key)
            start_session(user)
            default = url_for("admin") if user["role"] == "admin" else url_for("home")
            return redirect(safe_next(default))
        return render_template("login.html", email="")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("تم تسجيل الخروج", "info")
        return redirect(url_for("home"))

    @app.route("/my")
    @login_required
    def my_appointments():
        now = datetime.now()
        upcoming, past = [], []
        for a in booking.user_appointments(get_db(), g.user["id"]):
            when = datetime.fromisoformat(f"{a['day']} {a['time']}")
            (upcoming if when > now and a["status"] == "booked" else past).append(a)
        upcoming.reverse()  # الأقرب أولاً
        return render_template("my.html", upcoming=upcoming, past=past)

    @app.route("/my/cancel/<int:appointment_id>", methods=["POST"])
    @login_required
    def cancel_my(appointment_id):
        try:
            booking.cancel_own(get_db(), g.user["id"], appointment_id)
            flash("تم إلغاء الحجز", "success")
        except ValueError as error:
            flash(str(error), "error")
        return redirect(url_for("my_appointments"))

    @app.route("/admin")
    @admin_required
    def admin():
        day = request.args.get("day") or datetime.now().date().isoformat()
        try:
            date.fromisoformat(day)
        except ValueError:
            day = datetime.now().date().isoformat()
        db = get_db()
        patients = db.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'patient'").fetchone()[0]
        return render_template("admin.html", day=day, patients=patients,
                               stats=booking.day_stats(db, day),
                               appointments=booking.day_schedule(db, day),
                               upcoming=booking.upcoming(db))

    @app.route("/admin/patients")
    @admin_required
    def admin_patients():
        search = request.args.get("q", "")
        return render_template("patients.html", search=search,
                               patients=booking.patients(get_db(), search))

    @app.route("/admin/doctors", methods=["GET", "POST"])
    @admin_required
    def admin_doctors():
        form = {}
        if request.method == "POST":
            form = request.form
            try:
                booking.add_doctor(get_db(), form.get("name"), form.get("specialty"),
                                   form.get("start_hour"), form.get("end_hour"),
                                   form.get("slot_minutes"))
                flash(f"تمت إضافة {form.get('name', '').strip()} ✅", "success")
                return redirect(url_for("admin_doctors"))
            except ValueError as error:
                flash(str(error), "error")
        return render_template("doctors.html", form=form,
                               doctors=booking.doctors_overview(get_db()),
                               slot_choices=booking.SLOT_CHOICES)

    @app.route("/admin/doctors/<int:doctor_id>/delete", methods=["POST"])
    @admin_required
    def delete_doctor(doctor_id):
        try:
            name, cancelled = booking.delete_doctor(get_db(), doctor_id)
            message = f"تم حذف {name}"
            if cancelled:
                message += f"، وإلغاء {cancelled} حجز قادم"
            flash(message, "success")
        except ValueError as error:
            flash(str(error), "error")
        return redirect(url_for("admin_doctors"))

    @app.route("/admin/patients/<int:user_id>")
    @admin_required
    def admin_patient(user_id):
        patient = accounts.get_user(get_db(), user_id)
        if patient is None or patient["role"] != "patient":
            abort(404)
        appointments = booking.patient_appointments(get_db(), user_id)
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        return render_template("patient.html", patient=patient, now=now,
                               appointments=appointments)

    @app.route("/admin/patients/<int:user_id>/delete", methods=["POST"])
    @admin_required
    def delete_patient(user_id):
        try:
            name, cancelled = accounts.delete_patient(get_db(), user_id)
        except ValueError as error:
            flash(str(error), "error")
            return redirect(url_for("admin_patients"))
        message = f"تم حذف حساب {name}"
        if cancelled:
            message += f"، وإلغاء {cancelled} حجز قادم"
        flash(message, "success")
        return redirect(url_for("admin_patients"))

    @app.route("/admin/status/<int:appointment_id>", methods=["POST"])
    @admin_required
    def status(appointment_id):
        try:
            booking.set_status(get_db(), appointment_id, request.form.get("status"))
        except ValueError as error:
            flash(str(error), "error")
        return redirect(url_for("admin", day=request.form.get("day")))

    @app.errorhandler(403)
    def forbidden(_error):
        return render_template("error.html", code=403,
                               message="هذه الصفحة للإدارة فقط"), 403

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404,
                               message="الصفحة غير موجودة"), 404

    return app


if __name__ == "__main__":
    application = create_app()
    reminders.start_scheduler(DEFAULT_DB)
    application.run(host="127.0.0.1", port=5000)
