import csv
import io
import json
import re
from datetime import date, datetime, timedelta

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required

from . import db
from .logic import (
    WEEKDAYS_SHORT,
    activity_series,
    best_day,
    best_streak,
    checkin_for,
    completion,
    current_streak,
    day_detail,
    done_between,
    done_dates,
    habits_due_today,
    is_done,
    is_scheduled,
    last_dots,
    month_matrix,
    schedule_label,
    streak_unit,
    week_start,
    weekly_done,
)
from .models import ICONS, Category, Checkin, Habit

main_bp = Blueprint("main", __name__)

SCHEDULE_TYPES = ("daily", "weekdays", "times")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _today():
    return date.today()


def _parse_date(raw):
    if not raw:
        return None
    raw = raw.strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m"):
        try:
            value = datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
        if fmt == "%d.%m":
            value = value.replace(year=_today().year)
            if value > _today() + timedelta(days=180):
                value = value.replace(year=value.year - 1)
        return value
    return None


def _parse_month(raw):
    if not raw:
        return _today().replace(day=1)
    try:
        year, month = raw.split("-")
        return date(int(year), int(month), 1)
    except (ValueError, TypeError):
        return _today().replace(day=1)


def _parse_int(raw):
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _parse_clock(raw):
    raw = (raw or "").strip()
    if not raw:
        return None
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", raw):
        return None
    return raw


def _user_habits():
    return Habit.query.filter(Habit.user_id == current_user.id)


def _active_habits():
    return _user_habits().filter(Habit.archived.is_(False))


def _user_categories():
    return Category.query.filter(Category.user_id == current_user.id)


def _habit_or_404(habit_id):
    habit = db.session.get(Habit, habit_id)
    if not habit or habit.user_id != current_user.id:
        abort(404)
    return habit


def _category_or_404(category_id):
    category = db.session.get(Category, category_id)
    if not category or category.user_id != current_user.id:
        abort(404)
    return category


def _safe_next(target):
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return None


def _habit_cards(habits, today):
    cards = []
    for habit in habits:
        checkin = checkin_for(habit, today)
        cards.append(
            {
                "habit": habit,
                "streak": current_streak(habit, today),
                "unit": streak_unit(habit),
                "best": best_streak(habit, today),
                "dots": last_dots(habit, today),
                "completion_7": completion(habit, 7, today),
                "completion_30": completion(habit, 30, today),
                "schedule": schedule_label(habit),
                "done": bool(checkin and checkin.done),
                "done_total": habit.checkins.filter(Checkin.done.is_(True)).count(),
                "weekly": weekly_done(habit, today) if habit.schedule_type == "times" else None,
            }
        )
    return cards


def _today_cards(habits, today):
    cards = []
    for item in habits_due_today(habits, today):
        habit = item["habit"]
        cards.append(
            {
                **item,
                "streak": current_streak(habit, today),
                "unit": streak_unit(habit),
                "best": best_streak(habit, today),
                "schedule": schedule_label(habit),
                "completion_7": completion(habit, 7, today),
            }
        )
    cards.sort(key=lambda item: (item["done"], item["habit"].category_id, item["habit"].id))
    return cards


def _summary(cards):
    total = len(cards)
    done = sum(1 for item in cards if item["done"])
    return {
        "total": total,
        "done": done,
        "left": total - done,
        "percent": round(done / total * 100) if total else 0,
    }


def _week_overview(habits, today):
    result = []
    for offset in range(6, -1, -1):
        day = today - timedelta(days=offset)
        due = [habit for habit in habits if is_scheduled(habit, day)]
        done = sum(1 for habit in due if is_done(habit, day))
        result.append(
            {
                "date": day,
                "weekday": WEEKDAYS_SHORT[day.weekday()],
                "done": done,
                "due": len(due),
                "is_today": day == today,
            }
        )
    return result


def _comparison(habits, today):
    yesterday = today - timedelta(days=1)
    done_today = sum(1 for habit in habits if is_done(habit, today))
    done_yesterday = sum(1 for habit in habits if is_done(habit, yesterday))
    diff = done_today - done_yesterday
    if done_today == 0 and done_yesterday == 0:
        return {
            "tone": "neutral",
            "title": "Новый день — чистый лист",
            "text": "Отметьте одну привычку, чтобы запустить серию.",
            "diff": diff,
        }
    if diff > 0:
        return {
            "tone": "good",
            "title": f"Лучше, чем вчера: +{diff}",
            "text": "Хороший темп. Главное — не гнаться за идеалом, а сохранить регулярность.",
            "diff": diff,
        }
    if diff == 0:
        return {
            "tone": "neutral",
            "title": "Столько же, как вчера",
            "text": "Стабильность тоже результат. Можно закрыть ещё одну привычку.",
            "diff": diff,
        }
    return {
        "tone": "soft",
        "title": f"Пока на {-diff} меньше, чем вчера",
        "text": "День ещё не закончен. Выберите самую лёгкую привычку и отметьте её.",
        "diff": diff,
    }


def _chart(series, width=720, height=230):
    left, right, top, bottom = 34, 14, 16, 40
    plot_w = width - left - right
    plot_h = height - top - bottom
    step = plot_w / len(series) if series else plot_w
    max_value = max([item["count"] for item in series] or [1]) or 1
    bars = []
    for index, item in enumerate(series):
        bar_h = plot_h * item["count"] / max_value
        bars.append(
            {
                "x": round(left + step * index + step * 0.22, 1),
                "y": round(top + plot_h - bar_h, 1),
                "w": round(step * 0.56, 1),
                "h": round(bar_h, 1),
                "count": item["count"],
                "label": item["label"],
                "is_today": item["is_today"],
                "show_label": index % 3 == 0 or item["is_today"],
            }
        )
    return {
        "width": width,
        "height": height,
        "left": left,
        "right": right,
        "top": top,
        "bottom": bottom,
        "plot_bottom": top + plot_h,
        "bars": bars,
        "max": max_value,
    }


def _apply_checkin(habit, day, done=None, value=None, note=""):
    if day > _today():
        return None, "Нельзя отмечать привычку на будущую дату."

    checkin = habit.checkins.filter(Checkin.date == day).first()
    if checkin is None:
        checkin = Checkin(habit_id=habit.id, date=day, value=0, done=False)
        db.session.add(checkin)

    if value is not None and habit.measurable:
        value = max(0, min(9999, value))
        checkin.value = value
        checkin.done = value >= max(1, habit.target_value)
    elif done is not None:
        checkin.done = bool(done)
        if checkin.done:
            checkin.value = max(1, habit.target_value) if habit.measurable else 1
        else:
            checkin.value = 0 if habit.measurable else 0
    else:
        checkin.done = not checkin.done
        if checkin.done:
            checkin.value = max(1, habit.target_value) if habit.measurable else 1
        else:
            checkin.value = 0

    db.session.commit()
    return checkin, None


def _habit_stats(habit, today):
    checkin = checkin_for(habit, today)
    return {
        "id": habit.id,
        "done": bool(checkin and checkin.done),
        "value": checkin.value if checkin else 0,
        "streak": current_streak(habit, today),
        "best": best_streak(habit, today),
        "unit": streak_unit(habit),
        "weekly": weekly_done(habit, today) if habit.schedule_type == "times" else None,
        "target": habit.target_value,
        "measurable": habit.measurable,
    }


# ---------------------------------------------------------------------------
# today
# ---------------------------------------------------------------------------

@main_bp.route("/")
@login_required
def today():
    day = _today()
    habits = _active_habits().order_by(Habit.category_id, Habit.id).all()
    cards = _today_cards(habits, day)
    progress = _summary(cards)

    top_streak = None
    if cards:
        top_streak = max(cards, key=lambda item: item["streak"])

    return render_template(
        "today.html",
        day=day,
        cards=cards,
        progress=progress,
        comparison=_comparison(habits, day),
        week=_week_overview(habits, day),
        top_streak=top_streak if top_streak and top_streak["streak"] else None,
        categories=_user_categories().order_by(Category.id).all(),
        habits_total=len(habits),
        done_today=progress["done"],
    )


# ---------------------------------------------------------------------------
# habits
# ---------------------------------------------------------------------------

@main_bp.route("/habits")
@login_required
def habits():
    status = request.args.get("status") if request.args.get("status") in ("active", "archive") else "active"
    category_id = _parse_int(request.args.get("category"))
    term = (request.args.get("q") or "").strip()

    query = _user_habits()
    query = query.filter(Habit.archived.is_(status == "archive"))
    if category_id:
        query = query.filter(Habit.category_id == category_id)
    if term:
        query = query.filter(Habit.name.ilike(f"%{term}%"))

    items = query.order_by(Habit.category_id, Habit.id).all()
    cards = _habit_cards(items, _today())
    if status == "active":
        cards.sort(key=lambda item: (-item["streak"], -item["completion_30"], item["habit"].id))

    active_count = _active_habits().count()
    archive_count = _user_habits().filter(Habit.archived.is_(True)).count()
    best = max(cards, key=lambda item: item["streak"]) if cards else None

    return render_template(
        "habits.html",
        cards=cards,
        status=status,
        filters={"category": str(category_id) if category_id else "", "q": term},
        categories=_user_categories().order_by(Category.id).all(),
        active_count=active_count,
        archive_count=archive_count,
        best=best if best and best["streak"] else None,
    )


def _habit_form_data(habit=None):
    if habit:
        return {
            "name": habit.name,
            "category": str(habit.category_id),
            "icon": habit.icon,
            "color": habit.color,
            "schedule_type": habit.schedule_type,
            "weekdays": [str(index) for index in sorted(habit.weekday_set)],
            "times_per_week": habit.times_per_week,
            "unit": habit.unit,
            "target_value": habit.target_value,
            "reminder_time": habit.reminder_time or "",
            "allowed_skips": habit.allowed_skips,
        }

    categories = _user_categories().order_by(Category.id).all()
    first = categories[0] if categories else None
    return {
        "name": "",
        "category": str(first.id) if first else "",
        "icon": "🎯",
        "color": first.color if first else "#22c55e",
        "schedule_type": "daily",
        "weekdays": [str(index) for index in range(5)],
        "times_per_week": 3,
        "unit": "",
        "target_value": 1,
        "reminder_time": "",
        "allowed_skips": 0,
    }


def _habit_form_from_request():
    return {
        "name": (request.form.get("name") or "").strip(),
        "category": request.form.get("category", ""),
        "icon": request.form.get("icon") or "🎯",
        "color": request.form.get("color") or "#22c55e",
        "schedule_type": request.form.get("schedule_type") or "daily",
        "weekdays": request.form.getlist("weekdays"),
        "times_per_week": request.form.get("times_per_week", "3"),
        "unit": (request.form.get("unit") or "").strip(),
        "target_value": request.form.get("target_value", "1"),
        "reminder_time": request.form.get("reminder_time", ""),
        "allowed_skips": request.form.get("allowed_skips", "0"),
    }


def _validate_habit(form):
    errors = []
    name = form["name"]
    if len(name) < 2:
        errors.append("Название привычки должно содержать минимум 2 символа.")
    if len(name) > 255:
        errors.append("Название привычки не должно превышать 255 символов.")

    category = None
    category_id = _parse_int(form.get("category"))
    if category_id:
        category = _user_categories().filter(Category.id == category_id).first()
    if not category:
        errors.append("Выберите категорию.")

    icon = form.get("icon") or "🎯"
    if icon not in ICONS:
        errors.append("Выберите иконку из списка.")

    color = form.get("color") or "#22c55e"
    if not HEX_RE.match(color):
        errors.append("Цвет должен быть в формате #22c55e.")

    schedule_type = form.get("schedule_type")
    if schedule_type not in SCHEDULE_TYPES:
        errors.append("Некорректная периодичность.")

    weekdays = []
    for raw in form.get("weekdays") or []:
        value = _parse_int(raw)
        if value is not None and 0 <= value <= 6 and value not in weekdays:
            weekdays.append(value)
    if schedule_type == "weekdays" and not weekdays:
        errors.append("Выберите хотя бы один день недели.")

    times = _parse_int(form.get("times_per_week"))
    if schedule_type == "times" and (times is None or not 1 <= times <= 7):
        errors.append("Количество раз в неделю должно быть от 1 до 7.")

    unit = form.get("unit") or ""
    if len(unit) > 30:
        errors.append("Единица измерения не должна превышать 30 символов.")

    target = _parse_int(form.get("target_value"))
    if target is None or not 1 <= target <= 10000:
        errors.append("Целевое значение должно быть от 1 до 10 000.")

    reminder = form.get("reminder_time")
    reminder_time = _parse_clock(reminder)
    if reminder and not reminder_time:
        errors.append("Время напоминания укажите в формате ЧЧ:ММ.")

    skips = _parse_int(form.get("allowed_skips"))
    if skips is None or not 0 <= skips <= 7:
        errors.append("Допустимые пропуски — от 0 до 7.")

    if errors:
        return None, errors

    return {
        "name": name,
        "category_id": category.id,
        "icon": icon,
        "color": color,
        "schedule_type": schedule_type,
        "weekdays": ",".join(str(index) for index in sorted(weekdays)),
        "times_per_week": times if times else 3,
        "unit": unit,
        "target_value": target if unit else 1,
        "reminder_time": reminder_time,
        "allowed_skips": skips,
    }, []


@main_bp.route("/habits/new", methods=["GET", "POST"])
@login_required
def habit_new():
    form = _habit_form_data()
    if request.method == "POST":
        form.update(_habit_form_from_request())
        data, errors = _validate_habit(form)
        if errors:
            for error in errors:
                flash(error, "error")
        else:
            habit = Habit(user_id=current_user.id, **data)
            db.session.add(habit)
            db.session.commit()
            flash(f"Привычка «{habit.name}» создана. Отметьте первый шаг!", "success")
            return redirect(url_for("main.today"))

    return render_template(
        "habit_form.html",
        form=form,
        mode="new",
        habit=None,
        categories=_user_categories().order_by(Category.id).all(),
        icons=ICONS,
        today=_today(),
    )


@main_bp.route("/habits/<int:habit_id>/edit", methods=["GET", "POST"])
@login_required
def habit_edit(habit_id):
    habit = _habit_or_404(habit_id)
    form = _habit_form_data(habit)

    if request.method == "POST":
        form.update(_habit_form_from_request())
        data, errors = _validate_habit(form)
        if errors:
            for error in errors:
                flash(error, "error")
        else:
            for key, value in data.items():
                setattr(habit, key, value)
            db.session.commit()
            flash("Изменения сохранены.", "success")
            return redirect(url_for("main.habit_detail", habit_id=habit.id))

    return render_template(
        "habit_form.html",
        form=form,
        mode="edit",
        habit=habit,
        categories=_user_categories().order_by(Category.id).all(),
        icons=ICONS,
        today=_today(),
    )


@main_bp.route("/habits/<int:habit_id>")
@login_required
def habit_detail(habit_id):
    habit = _habit_or_404(habit_id)
    day = _today()
    month = _parse_month(request.args.get("month"))
    matrix = month_matrix([habit], month.year, month.month, day)
    done_set = done_dates(habit)

    selected_day = _parse_date(request.args.get("day"))
    if not selected_day or selected_day.month != month.month or selected_day > day:
        selected_day = day if day.month == month.month else month
    selected_checkin = checkin_for(habit, selected_day)

    series = []
    start = day - timedelta(days=29)
    for offset in range(30):
        current = start + timedelta(days=offset)
        series.append(
            {
                "date": current,
                "label": current.strftime("%d.%m"),
                "count": 1 if is_done(habit, current) else 0,
                "is_today": current == day,
            }
        )

    history = (
        habit.checkins.filter(Checkin.done.is_(True))
        .order_by(Checkin.date.desc())
        .limit(12)
        .all()
    )

    return render_template(
        "habit_detail.html",
        habit=habit,
        day=day,
        month=month,
        matrix=matrix,
        done_set=done_set,
        streak=current_streak(habit, day),
        best=best_streak(habit, day),
        unit=streak_unit(habit),
        c7=completion(habit, 7, day),
        c15=completion(habit, 15, day),
        c30=completion(habit, 30, day),
        total_done=habit.checkins.filter(Checkin.done.is_(True)).count(),
        schedule=schedule_label(habit),
        chart=_chart(series),
        series=series,
        history=history,
        selected_day=selected_day,
        selected_checkin=selected_checkin,
        weekly=weekly_done(habit, day) if habit.schedule_type == "times" else None,
    )


@main_bp.route("/habits/<int:habit_id>/archive", methods=["POST"])
@login_required
def habit_archive(habit_id):
    habit = _habit_or_404(habit_id)
    habit.archived = not habit.archived
    db.session.commit()
    if habit.archived:
        flash(f"Привычка «{habit.name}» перенесена в архив. История сохранена.", "info")
    else:
        flash(f"Привычка «{habit.name}» возвращена в работу.", "success")
    return redirect(_safe_next(request.form.get("next")) or url_for("main.habits"))


@main_bp.route("/habits/<int:habit_id>/delete", methods=["POST"])
@login_required
def habit_delete(habit_id):
    habit = _habit_or_404(habit_id)
    name = habit.name
    db.session.delete(habit)
    db.session.commit()
    flash(f"Привычка «{name}» и её история удалены.", "info")
    return redirect(url_for("main.habits"))


# ---------------------------------------------------------------------------
# checkins
# ---------------------------------------------------------------------------

@main_bp.route("/checkin", methods=["POST"])
@login_required
def checkin():
    habit = _habit_or_404(_parse_int(request.form.get("habit_id")) or 0)
    day = _parse_date(request.form.get("date")) or _today()
    value_raw = request.form.get("value")
    value = _parse_int(value_raw) if value_raw not in (None, "") else None
    done_raw = request.form.get("done")
    done = None
    if done_raw in ("0", "1"):
        done = done_raw == "1"
    if value is not None:
        done = None

    record, error = _apply_checkin(habit, day, done=done, value=value)
    if error:
        flash(error, "error")
    elif record.done:
        flash(f"«{habit.name}» отмечена на {day.strftime('%d.%m.%Y')}.", "success")
    else:
        flash(f"Отметка «{habit.name}» снята.", "info")

    return redirect(_safe_next(request.form.get("next")) or url_for("main.today"))


@main_bp.route("/api/checkin", methods=["POST"])
@login_required
def api_checkin():
    payload = request.get_json(silent=True) or {}
    habit = _habit_or_404(_parse_int(payload.get("habit_id")) or 0)
    day = _parse_date(payload.get("date")) or _today()
    done = payload.get("done")
    if done is not None:
        done = bool(done)
    value = payload.get("value")
    value = _parse_int(value) if value is not None else None

    record, error = _apply_checkin(habit, day, done=done, value=value)
    if error:
        return jsonify({"ok": False, "error": error}), 400

    habits = _active_habits().all()
    cards = _today_cards(habits, _today())
    summary = _summary(cards)

    return jsonify(
        {
            "ok": True,
            "checkin": {
                "habit_id": habit.id,
                "date": record.date.isoformat(),
                "done": record.done,
                "value": record.value,
            },
            "habit": _habit_stats(habit, _today()),
            "today": summary,
            "percent": summary["percent"],
        }
    )


# ---------------------------------------------------------------------------
# calendar
# ---------------------------------------------------------------------------

@main_bp.route("/calendar")
@login_required
def calendar_view():
    day = _today()
    month = _parse_month(request.args.get("month"))
    habits = _active_habits().order_by(Habit.category_id, Habit.id).all()
    matrix = month_matrix(habits, month.year, month.month, day)

    selected_day = _parse_date(request.args.get("day"))
    if not selected_day or selected_day.month != month.month or selected_day > day:
        selected_day = day if day.month == month.month else matrix["first_day"]
    detail = day_detail(habits, selected_day)
    done_count = sum(1 for item in detail if item["done"])
    due_count = sum(1 for item in detail if item["scheduled"])

    return render_template(
        "calendar.html",
        day=day,
        month=month,
        matrix=matrix,
        habits=habits,
        selected_day=selected_day,
        detail=detail,
        done_count=done_count,
        due_count=due_count,
        weekdays=WEEKDAYS_SHORT,
    )


# ---------------------------------------------------------------------------
# stats
# ---------------------------------------------------------------------------

@main_bp.route("/stats")
@login_required
def stats():
    day = _today()
    all_habits = _user_habits().order_by(Habit.id).all()
    active = [habit for habit in all_habits if not habit.archived]

    series = activity_series(all_habits, day, 30)
    chart = _chart(series)
    total_done = (
        Checkin.query.join(Habit)
        .filter(Habit.user_id == current_user.id, Checkin.done.is_(True))
        .count()
    )
    last30 = sum(item["count"] for item in series)

    rows = (
        Checkin.query.join(Habit)
        .filter(Habit.user_id == current_user.id, Checkin.done.is_(True))
        .all()
    )
    week_counts = {}
    month_counts = {}
    for row in rows:
        start = week_start(row.date)
        week_counts[start] = week_counts.get(start, 0) + 1
        key = (row.date.year, row.date.month)
        month_counts[key] = month_counts.get(key, 0) + 1

    best_week = None
    if week_counts:
        start, count = max(week_counts.items(), key=lambda item: (item[1], item[0]))
        best_week = {"start": start, "end": start + timedelta(days=6), "count": count}

    month_names = [
        "январь", "февраль", "март", "апрель", "май", "июнь",
        "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
    ]
    best_month = None
    if month_counts:
        key, count = max(month_counts.items(), key=lambda item: (item[1], item[0]))
        best_month = {"label": f"{month_names[key[1] - 1]} {key[0]}", "count": count}

    top_habits = []
    for habit in active:
        top_habits.append(
            {
                "habit": habit,
                "streak": current_streak(habit, day),
                "unit": streak_unit(habit),
                "completion_30": completion(habit, 30, day),
                "total": habit.checkins.filter(Checkin.done.is_(True)).count(),
            }
        )
    top_habits.sort(key=lambda item: (-item["streak"], -item["completion_30"], item["habit"].id))

    start30 = day - timedelta(days=29)
    category_stats = []
    for category in _user_categories().order_by(Category.id).all():
        habits = [habit for habit in all_habits if habit.category_id == category.id]
        count = sum(
            done_between(habit, start30, day) for habit in habits
        )
        if habits:
            category_stats.append(
                {
                    "category": category,
                    "habits": len(habits),
                    "checkins": count,
                }
            )
    category_stats.sort(key=lambda item: -item["checkins"])

    best = best_day(all_habits)
    active_days = len({row.date for row in rows})

    return render_template(
        "stats.html",
        day=day,
        chart=chart,
        series=series,
        total_done=total_done,
        last30=last30,
        avg_day=round(last30 / 30, 1),
        active_count=len(active),
        archive_count=len(all_habits) - len(active),
        active_days=active_days,
        best_day=best,
        best_week=best_week,
        best_month=best_month,
        top_habits=top_habits[:6],
        category_stats=category_stats,
        max_category=max([item["checkins"] for item in category_stats] or [1]) or 1,
        month_matrix=month_matrix(active, day.year, day.month, day),
        month=day.replace(day=1),
    )


# ---------------------------------------------------------------------------
# categories
# ---------------------------------------------------------------------------

@main_bp.route("/categories", methods=["GET", "POST"])
@login_required
def categories():
    if request.method == "POST":
        action = request.form.get("action")

        try:
            if action == "create":
                name = (request.form.get("name") or "").strip()
                icon = request.form.get("icon") or "🎯"
                color = request.form.get("color") or "#22c55e"
                if len(name) < 2:
                    raise ValueError("Название категории должно содержать минимум 2 символа.")
                if len(name) > 120:
                    raise ValueError("Название категории слишком длинное.")
                if not HEX_RE.match(color):
                    raise ValueError("Некорректный цвет категории.")
                db.session.add(
                    Category(
                        user_id=current_user.id,
                        name=name,
                        icon=icon if icon in ICONS else "🎯",
                        color=color,
                        is_system=False,
                    )
                )
                db.session.commit()
                flash("Категория добавлена.", "success")

            elif action == "update":
                category = _category_or_404(_parse_int(request.form.get("category_id")) or 0)
                name = (request.form.get("name") or "").strip()
                color = request.form.get("color") or category.color
                if len(name) < 2:
                    raise ValueError("Название категории должно содержать минимум 2 символа.")
                if not HEX_RE.match(color):
                    raise ValueError("Некорректный цвет категории.")
                category.name = name
                category.color = color
                icon = request.form.get("icon")
                if icon in ICONS:
                    category.icon = icon
                db.session.commit()
                flash("Категория обновлена.", "success")

            elif action == "delete":
                category = _category_or_404(_parse_int(request.form.get("category_id")) or 0)
                if category.habits.count() > 0:
                    raise ValueError(
                        "Нельзя удалить категорию, пока в ней есть привычки. "
                        "Сначала перенесите или удалите их."
                    )
                db.session.delete(category)
                db.session.commit()
                flash("Категория удалена.", "info")

            else:
                raise ValueError("Неизвестное действие.")

        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")

        return redirect(url_for("main.categories"))

    items = []
    for category in _user_categories().order_by(Category.id).all():
        items.append(
            {
                "category": category,
                "habits_total": category.habits.count(),
                "habits_active": category.habits.filter(Habit.archived.is_(False)).count(),
            }
        )

    return render_template(
        "categories.html",
        items=items,
        icons=ICONS,
        active_count=_active_habits().count(),
    )


# ---------------------------------------------------------------------------
# settings
# ---------------------------------------------------------------------------

@main_bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    if request.method == "POST":
        action = request.form.get("action")

        try:
            if action == "profile":
                name = (request.form.get("name") or "").strip()
                if len(name) < 2:
                    raise ValueError("Имя должно содержать минимум 2 символа.")
                current_user.name = name
                db.session.commit()
                flash("Имя обновлено.", "success")

            elif action == "theme":
                theme = request.form.get("theme")
                if theme not in ("light", "dark"):
                    raise ValueError("Неизвестная тема.")
                current_user.theme = theme
                db.session.commit()
                flash("Тема сохранена.", "success")

            elif action == "password":
                current = request.form.get("current_password", "")
                new = request.form.get("new_password", "")
                confirm = request.form.get("confirm_password", "")
                if not current_user.check_password(current):
                    raise ValueError("Текущий пароль указан неверно.")
                if len(new) < 6:
                    raise ValueError("Новый пароль должен быть не короче 6 символов.")
                if new != confirm:
                    raise ValueError("Новые пароли не совпадают.")
                current_user.set_password(new)
                db.session.commit()
                flash("Пароль изменён.", "success")

            elif action == "clear_data":
                if request.form.get("confirm") != "yes":
                    raise ValueError("Подтвердите удаление данных.")
                Checkin.query.filter(
                    Checkin.habit_id.in_(
                        db.session.query(Habit.id).filter(Habit.user_id == current_user.id)
                    )
                ).delete(synchronize_session=False)
                Habit.query.filter(Habit.user_id == current_user.id).delete()
                db.session.commit()
                flash("Все привычки и отметки удалены. Категории сохранены.", "info")

            else:
                raise ValueError("Неизвестное действие.")

        except ValueError as error:
            db.session.rollback()
            flash(str(error), "error")

        return redirect(url_for("main.settings"))

    total_checkins = (
        Checkin.query.join(Habit)
        .filter(Habit.user_id == current_user.id, Checkin.done.is_(True))
        .count()
    )
    return render_template(
        "settings.html",
        counts={
            "habits": _user_habits().count(),
            "active": _active_habits().count(),
            "archive": _user_habits().filter(Habit.archived.is_(True)).count(),
            "checkins": total_checkins,
            "categories": _user_categories().count(),
        },
    )


@main_bp.route("/api/theme", methods=["POST"])
@login_required
def api_theme():
    payload = request.get_json(silent=True) or {}
    theme = payload.get("theme")
    if theme not in ("light", "dark"):
        return jsonify({"ok": False, "error": "Неизвестная тема."}), 400
    current_user.theme = theme
    db.session.commit()
    return jsonify({"ok": True, "theme": theme})


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------

@main_bp.route("/export.json")
@login_required
def export_json():
    habits = _user_habits().order_by(Habit.id).all()
    payload = {
        "exported_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "user": {"name": current_user.name, "email": current_user.email},
        "categories": [
            {"id": item.id, "name": item.name, "icon": item.icon, "color": item.color}
            for item in _user_categories().order_by(Category.id).all()
        ],
        "habits": [
            {
                "id": habit.id,
                "name": habit.name,
                "category_id": habit.category_id,
                "icon": habit.icon,
                "color": habit.color,
                "schedule_type": habit.schedule_type,
                "weekdays": sorted(habit.weekday_set),
                "times_per_week": habit.times_per_week,
                "unit": habit.unit,
                "target_value": habit.target_value,
                "reminder_time": habit.reminder_time,
                "allowed_skips": habit.allowed_skips,
                "archived": habit.archived,
                "created_at": habit.created_at.isoformat(timespec="seconds") if habit.created_at else None,
                "checkins": [
                    {
                        "date": row.date.isoformat(),
                        "value": row.value,
                        "done": row.done,
                    }
                    for row in habit.checkins.order_by(Checkin.date).all()
                ],
            }
            for habit in habits
        ],
    }
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    return Response(
        body,
        content_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="habits-{_today().isoformat()}.json"'
        },
    )


@main_bp.route("/export.csv")
@login_required
def export_csv():
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(["Привычка", "Категория", "Дата", "Выполнено", "Значение", "Единица"])
    rows = (
        Checkin.query.join(Habit)
        .filter(Habit.user_id == current_user.id)
        .order_by(Checkin.date, Habit.id)
        .all()
    )
    for row in rows:
        habit = row.habit
        writer.writerow(
            [
                habit.name,
                habit.category.name if habit.category else "",
                row.date.strftime("%d.%m.%Y"),
                "да" if row.done else "нет",
                row.value,
                habit.unit,
            ]
        )
    body = "\ufeff" + buffer.getvalue()
    return Response(
        body,
        content_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="habits-{_today().isoformat()}.csv"'
        },
    )


# ---------------------------------------------------------------------------
# PWA
# ---------------------------------------------------------------------------

@main_bp.route("/manifest.webmanifest")
def manifest():
    return send_from_directory(
        current_app.static_folder,
        "manifest.webmanifest",
        mimetype="application/manifest+json",
    )


@main_bp.route("/sw.js")
def service_worker():
    response = send_from_directory(
        current_app.static_folder,
        "sw.js",
        mimetype="application/javascript",
    )
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response


@main_bp.route("/offline")
def offline():
    return render_template("offline.html")
