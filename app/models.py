from datetime import date, datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from . import db

DEFAULT_CATEGORIES = [
    ("Здоровье", "🩺", "#22c55e"),
    ("Спорт", "🏃", "#0ea5e9"),
    ("Питание", "🍎", "#f97316"),
    ("Сон", "🌙", "#6366f1"),
    ("Работа", "💼", "#64748b"),
    ("Образование", "📚", "#a855f7"),
    ("Дом", "🏠", "#14b8a6"),
    ("Творчество", "🎨", "#ec4899"),
    ("Вредные привычки", "🚭", "#ef4444"),
]

ICONS = ["💧", "🏃", "📖", "🧘", "🌿", "🍎", "🛏️", "🧹", "💪", "✍️", "🎯", "🌞"]


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    theme = db.Column(db.String(10), nullable=False, default="light")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    categories = db.relationship(
        "Category", backref="user", lazy="dynamic", cascade="all, delete-orphan"
    )
    habits = db.relationship(
        "Habit", backref="user", lazy="dynamic", cascade="all, delete-orphan"
    )

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Category(db.Model):
    __tablename__ = "categories"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    icon = db.Column(db.String(16), nullable=False, default="🎯")
    color = db.Column(db.String(20), nullable=False, default="#22c55e")
    is_system = db.Column(db.Boolean, nullable=False, default=False)

    habits = db.relationship("Habit", backref="category", lazy="dynamic")


class Habit(db.Model):
    __tablename__ = "habits"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    category_id = db.Column(db.Integer, db.ForeignKey("categories.id"), nullable=False)
    name = db.Column(db.String(255), nullable=False)
    icon = db.Column(db.String(16), nullable=False, default="🎯")
    color = db.Column(db.String(20), nullable=False, default="#22c55e")
    schedule_type = db.Column(db.String(12), nullable=False, default="daily")  # daily/weekdays/times
    weekdays = db.Column(db.String(20), nullable=False, default="")  # 0..6 через запятую
    times_per_week = db.Column(db.Integer, nullable=False, default=3)
    unit = db.Column(db.String(30), nullable=False, default="")  # пусто = чекбокс
    target_value = db.Column(db.Integer, nullable=False, default=1)
    reminder_time = db.Column(db.String(5), nullable=True)
    allowed_skips = db.Column(db.Integer, nullable=False, default=0)
    archived = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    checkins = db.relationship(
        "Checkin", backref="habit", lazy="dynamic", cascade="all, delete-orphan"
    )

    @property
    def weekday_set(self):
        if not self.weekdays:
            return set()
        result = set()
        for chunk in self.weekdays.split(","):
            chunk = chunk.strip()
            if chunk.isdigit() and 0 <= int(chunk) <= 6:
                result.add(int(chunk))
        return result

    @property
    def measurable(self):
        return bool(self.unit)


class Checkin(db.Model):
    __tablename__ = "checkins"
    __table_args__ = (db.UniqueConstraint("habit_id", "date", name="uq_checkin_habit_date"),)

    id = db.Column(db.Integer, primary_key=True)
    habit_id = db.Column(db.Integer, db.ForeignKey("habits.id"), nullable=False)
    date = db.Column(db.Date, nullable=False, default=date.today, index=True)
    value = db.Column(db.Integer, nullable=False, default=1)
    done = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
