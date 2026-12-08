from urllib.parse import urlsplit

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from . import db
from .models import DEFAULT_CATEGORIES, Category, User

auth_bp = Blueprint("auth", __name__)


def _safe_next(target):
    if not target:
        return None
    host = urlsplit(request.host_url)
    test = urlsplit(target)
    if test.scheme in ("http", "https") and test.netloc != host.netloc:
        return None
    return target


def create_default_categories(user_id):
    for name, icon, color in DEFAULT_CATEGORIES:
        db.session.add(
            Category(
                user_id=user_id,
                name=name,
                icon=icon,
                color=color,
                is_system=True,
            )
        )


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.today"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            login_user(user, remember=bool(request.form.get("remember")))
            next_url = _safe_next(request.args.get("next")) or _safe_next(request.form.get("next"))
            return redirect(next_url or url_for("main.today"))
        flash("Неверный email или пароль.", "error")

    return render_template("auth/login.html", next=request.args.get("next", ""))


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.today"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("password2", "")

        errors = []
        if len(name) < 2:
            errors.append("Имя должно содержать минимум 2 символа.")
        if "@" not in email or "." not in email:
            errors.append("Укажите корректный email.")
        if User.query.filter_by(email=email).first():
            errors.append("Пользователь с таким email уже зарегистрирован.")
        if len(password) < 6:
            errors.append("Пароль должен быть не короче 6 символов.")
        if password != confirm:
            errors.append("Пароли не совпадают.")

        if errors:
            for error in errors:
                flash(error, "error")
            return render_template("auth/register.html", name=name, email=email)

        user = User(name=name, email=email, theme="light")
        user.set_password(password)
        db.session.add(user)
        db.session.flush()
        create_default_categories(user.id)
        db.session.commit()

        login_user(user)
        flash(f"Добро пожаловать, {user.name}! Начните с одной привычки.", "success")
        return redirect(url_for("main.habit_new"))

    return render_template("auth/register.html")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("Вы вышли из аккаунта.", "info")
    return redirect(url_for("auth.login"))
