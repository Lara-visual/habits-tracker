"""Демо-данные трекера «Привычка».

Запуск из папки cases/03-habits:
    flask seed --reset
"""

import random
from datetime import date, datetime, time, timedelta

import click
from flask.cli import with_appcontext

from . import db
from .auth import create_default_categories
from .logic import is_scheduled, week_start
from .models import Category, Checkin, Habit, User

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "demo123"
DEMO_NAME = "Анна Смирнова"

HABITS = [
    {
        "name": "Пить 8 стаканов воды",
        "category": "Здоровье",
        "icon": "💧",
        "color": "#0ea5e9",
        "schedule_type": "daily",
        "unit": "стаканов",
        "target_value": 8,
        "reminder_time": "10:00",
        "probability": 0.86,
    },
    {
        "name": "Утренняя зарядка",
        "category": "Спорт",
        "icon": "🏃",
        "color": "#22c55e",
        "schedule_type": "weekdays",
        "weekdays": "0,1,2,3,4",
        "reminder_time": "07:30",
        "probability": 0.82,
    },
    {
        "name": "Читать 20 минут",
        "category": "Образование",
        "icon": "📖",
        "color": "#a855f7",
        "schedule_type": "daily",
        "unit": "минут",
        "target_value": 20,
        "probability": 0.74,
    },
    {
        "name": "Медитация",
        "category": "Здоровье",
        "icon": "🧘",
        "color": "#14b8a6",
        "schedule_type": "times",
        "times_per_week": 4,
        "reminder_time": "21:00",
        "probability": 0.9,
    },
    {
        "name": "Прогулка на свежем воздухе",
        "category": "Спорт",
        "icon": "🌿",
        "color": "#10b981",
        "schedule_type": "daily",
        "probability": 0.88,
    },
    {
        "name": "День без сахара",
        "category": "Питание",
        "icon": "🍎",
        "color": "#f97316",
        "schedule_type": "daily",
        "allowed_skips": 1,
        "probability": 0.63,
    },
    {
        "name": "Сон до 23:00",
        "category": "Сон",
        "icon": "🌙",
        "color": "#6366f1",
        "schedule_type": "weekdays",
        "weekdays": "0,1,2,3,4",
        "allowed_skips": 1,
        "probability": 0.76,
    },
    {
        "name": "Английский по 15 минут",
        "category": "Образование",
        "icon": "✍️",
        "color": "#8b5cf6",
        "schedule_type": "times",
        "times_per_week": 5,
        "unit": "минут",
        "target_value": 15,
        "probability": 0.8,
    },
    {
        "name": "Уборка квартиры",
        "category": "Дом",
        "icon": "🧹",
        "color": "#14b8a6",
        "schedule_type": "weekdays",
        "weekdays": "5",
        "probability": 0.9,
    },
    {
        "name": "Отказ от курения",
        "category": "Вредные привычки",
        "icon": "🚭",
        "color": "#ef4444",
        "schedule_type": "daily",
        "probability": 0.96,
        "recent_days": 24,
    },
    {
        "name": "Дневник благодарности",
        "category": "Творчество",
        "icon": "🎯",
        "color": "#ec4899",
        "schedule_type": "daily",
        "probability": 0.7,
        "archived": True,
    },
]


def _value_for(habit, rng):
    if not habit.unit:
        return 1
    target = max(1, habit.target_value)
    if rng.random() < 0.72:
        return target
    return max(1, target - rng.randint(0, max(1, target // 3)))


def _seed_days(habit, today, rng, start, stop_after=None):
    """Создать отметки по расписанию привычки."""
    first = start
    last = today if stop_after is None else min(today, stop_after)
    if last < first:
        return []

    created = []
    if habit.schedule_type == "times":
        target = max(1, habit.times_per_week)
        cursor = week_start(first)
        while cursor <= last:
            week_days = [
                cursor + timedelta(days=offset)
                for offset in range(7)
                if first <= cursor + timedelta(days=offset) <= last
            ]
            # Текущую неделю не закрываем полностью — пусть будет что отметить.
            quota = target if cursor + timedelta(days=6) < today else max(1, target - 1)
            quota = min(quota, len(week_days))
            chosen = sorted(rng.sample(week_days, quota)) if quota else []
            for day in chosen:
                created.append((day, _value_for(habit, rng)))
            cursor += timedelta(days=7)
        return created

    day = first
    while day <= last:
        if is_scheduled(habit, day):
            recent = (today - day).days <= int(getattr(habit, "_seed_recent_days", 0) or 0)
            probability = 0.97 if recent else habit_probability(habit)
            if rng.random() < probability:
                created.append((day, _value_for(habit, rng)))
        day += timedelta(days=1)
    return created


def habit_probability(habit):
    return getattr(habit, "_seed_probability", 0.75)


@click.command("seed")
@click.option("--reset", is_flag=True, help="Удалить существующую базу и создать заново.")
@with_appcontext
def seed_command(reset):
    """Заполнить базу демонстрационными привычками и отметками."""
    if reset:
        db.drop_all()
        db.create_all()
        click.echo("База очищена.")
    else:
        db.create_all()

    if User.query.filter_by(email=DEMO_EMAIL).first():
        click.echo("Демо-пользователь уже существует. Запустите: flask seed --reset")
        return

    today = date.today()
    rng = random.Random(20250308)

    user = User(name=DEMO_NAME, email=DEMO_EMAIL, theme="light")
    user.set_password(DEMO_PASSWORD)
    db.session.add(user)
    db.session.flush()
    create_default_categories(user.id)
    db.session.flush()

    categories = {
        category.name: category
        for category in Category.query.filter_by(user_id=user.id).all()
    }

    total_checkins = 0
    for index, config in enumerate(HABITS):
        category = categories.get(config["category"])
        if category is None:
            continue

        archived = bool(config.get("archived"))
        days_back = 92 if archived else 59
        created_at = datetime.combine(today - timedelta(days=days_back), time(9, 0))

        habit = Habit(
            user_id=user.id,
            category_id=category.id,
            name=config["name"],
            icon=config["icon"],
            color=config["color"],
            schedule_type=config["schedule_type"],
            weekdays=config.get("weekdays", ""),
            times_per_week=config.get("times_per_week", 3),
            unit=config.get("unit", ""),
            target_value=config.get("target_value", 1),
            reminder_time=config.get("reminder_time"),
            allowed_skips=config.get("allowed_skips", 0),
            archived=archived,
            created_at=created_at,
        )
        habit._seed_probability = config.get("probability", 0.75)
        habit._seed_recent_days = config.get("recent_days", 0)
        db.session.add(habit)
        db.session.flush()

        if archived:
            stop_after = today - timedelta(days=24)
            entries = _seed_days(habit, today, rng, created_at.date(), stop_after=stop_after)
        else:
            entries = _seed_days(habit, today, rng, created_at.date())

        for day, value in entries:
            db.session.add(
                Checkin(
                    habit_id=habit.id,
                    date=day,
                    value=value,
                    done=True,
                    created_at=datetime.combine(day, time(20, 15)),
                )
            )
            total_checkins += 1

        # Оставим на сегодня несколько незакрытых привычек для живого демо.
        if not archived and habit.name in ("Читать 20 минут", "Медитация", "День без сахара"):
            db.session.query(Checkin).filter(
                Checkin.habit_id == habit.id, Checkin.date == today
            ).delete()
            total_checkins -= 1

        if habit.name == "Пить 8 стаканов воды":
            db.session.query(Checkin).filter(
                Checkin.habit_id == habit.id, Checkin.date == today
            ).delete()
            db.session.add(
                Checkin(
                    habit_id=habit.id,
                    date=today,
                    value=3,
                    done=False,
                    created_at=datetime.combine(today, time(12, 40)),
                )
            )

        # Длинная серия для «Отказа от курения».
        if habit.name == "Отказ от курения":
            for offset in range(1, 24):
                day = today - timedelta(days=offset)
                exists = Checkin.query.filter_by(habit_id=habit.id, date=day).first()
                if exists:
                    exists.done = True
                    exists.value = 1
                else:
                    db.session.add(
                        Checkin(habit_id=habit.id, date=day, value=1, done=True)
                    )
                    total_checkins += 1

    db.session.commit()

    counts = {
        "habits": Habit.query.filter_by(user_id=user.id).count(),
        "active": Habit.query.filter_by(user_id=user.id, archived=False).count(),
        "checkins": Checkin.query.join(Habit)
        .filter(Habit.user_id == user.id, Checkin.done.is_(True))
        .count(),
        "categories": Category.query.filter_by(user_id=user.id).count(),
    }
    click.echo(
        f"Готово: {counts['habits']} привычек ({counts['active']} активных), "
        f"{counts['checkins']} отметок, {counts['categories']} категорий."
    )
    click.echo(f"Демо-доступ: {DEMO_EMAIL} / {DEMO_PASSWORD}")
