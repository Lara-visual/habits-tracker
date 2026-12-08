"""Расчёты расписания, серий и статистики привычек."""

from calendar import monthrange
from datetime import date, timedelta

from .models import Checkin, Habit

WEEKDAYS_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]


def week_start(day):
    return day - timedelta(days=day.weekday())


def is_scheduled(habit, day):
    if habit.schedule_type == "daily":
        return True
    if habit.schedule_type == "weekdays":
        return day.weekday() in habit.weekday_set
    return True  # times: любой день недели подходит


def done_dates(habit):
    rows = habit.checkins.filter(Checkin.done.is_(True)).all()
    return {row.date for row in rows}


def habit_start(habit, done=None):
    """Начало истории: дата создания или первый бэкфилл-чек-ин."""
    created = habit.created_at.date() if habit.created_at else date.today()
    if done is None:
        done = done_dates(habit)
    return min([created, *done]) if done else created


def checkin_for(habit, day):
    return habit.checkins.filter(Checkin.date == day).first()


def is_done(habit, day):
    checkin = checkin_for(habit, day)
    return bool(checkin and checkin.done)


def done_between(habit, start, end):
    return (
        habit.checkins.filter(
            Checkin.done.is_(True), Checkin.date >= start, Checkin.date <= end
        ).count()
    )


def weekly_done(habit, day):
    start = week_start(day)
    return done_between(habit, start, day)


def schedule_label(habit):
    if habit.schedule_type == "daily":
        return "Каждый день"
    if habit.schedule_type == "weekdays":
        days = [
            WEEKDAYS_SHORT[index]
            for index in range(7)
            if index in habit.weekday_set
        ]
        return ", ".join(days) if days else "Дни не выбраны"
    value = habit.times_per_week
    return f"{value} {plural(value, 'раз', 'раза', 'раз')} в неделю"


def plural(value, one, few, many):
    value = abs(int(value or 0))
    if value % 10 == 1 and value % 100 != 11:
        return one
    if 2 <= value % 10 <= 4 and not 12 <= value % 100 <= 14:
        return few
    return many


def streak_unit(habit):
    return "нед." if habit.schedule_type == "times" else "дн."


def current_streak(habit, today):
    done = done_dates(habit)
    if habit.schedule_type == "times":
        return _times_streak(habit, done, today)

    skips_left = habit.allowed_skips
    streak = 0
    day = today
    if not is_scheduled(habit, day) or day not in done:
        day -= timedelta(days=1)

    created = habit_start(habit, done)
    guard = 0
    while day >= created and guard < 800:
        guard += 1
        if is_scheduled(habit, day):
            if day in done:
                streak += 1
            else:
                if skips_left <= 0:
                    break
                skips_left -= 1
        day -= timedelta(days=1)
    return streak


def _times_streak(habit, done, today):
    target = max(1, habit.times_per_week)
    streak = 0
    skips_left = habit.allowed_skips
    start = week_start(today)
    guard = 0
    while guard < 104:
        guard += 1
        end = min(start + timedelta(days=6), today)
        count = sum(1 for day in done if start <= day <= end)
        if count >= target:
            streak += 1
        elif start == week_start(today):
            pass  # текущая неделя ещё идёт
        else:
            if skips_left <= 0:
                break
            skips_left -= 1
        start -= timedelta(days=7)
    return streak


def best_streak(habit, today):
    done = done_dates(habit)
    if habit.schedule_type == "times":
        return _best_times_streak(habit, done, today)

    created = habit_start(habit, done)
    day = created
    streak = 0
    skips_left = habit.allowed_skips
    best = 0
    while day <= today:
        if is_scheduled(habit, day):
            if day in done:
                streak += 1
                skips_left = habit.allowed_skips
                best = max(best, streak)
            elif day == today:
                pass
            else:
                if skips_left <= 0:
                    streak = 0
                else:
                    skips_left -= 1
        day += timedelta(days=1)
    return best


def _best_times_streak(habit, done, today):
    target = max(1, habit.times_per_week)
    best = 0
    streak = 0
    start = week_start(today)
    while start <= today:
        end = min(start + timedelta(days=6), today)
        count = sum(1 for day in done if start <= day <= end)
        if count >= target:
            streak += 1
            best = max(best, streak)
        elif start != week_start(today):
            streak = 0
        start += timedelta(days=7)
    return best


def completion(habit, days, today):
    start = today - timedelta(days=days - 1)
    if habit.schedule_type == "times":
        expected = max(1, round(habit.times_per_week * days / 7))
        done = done_between(habit, start, today)
        return min(100, round(done / expected * 100)) if expected else 0

    created = habit_start(habit)
    cursor = max(start, created)
    scheduled = 0
    done = 0
    done_set = done_dates(habit)
    while cursor <= today:
        if is_scheduled(habit, cursor):
            scheduled += 1
            if cursor in done_set:
                done += 1
        cursor += timedelta(days=1)
    return round(done / scheduled * 100) if scheduled else 0


def habits_due_today(habits, today):
    items = []
    for habit in habits:
        if habit.archived:
            continue
        if not is_scheduled(habit, today):
            continue
        checkin = checkin_for(habit, today)
        items.append(
            {
                "habit": habit,
                "checkin": checkin,
                "done": bool(checkin and checkin.done),
                "value": checkin.value if checkin else (habit.target_value if habit.measurable else 0),
                "weekly": weekly_done(habit, today) if habit.schedule_type == "times" else None,
            }
        )
    return items


def day_status(habit, day, today):
    if habit.schedule_type == "times":
        if is_done(habit, day):
            return "done"
        if day == today:
            return "today"
        return "free"
    if not is_scheduled(habit, day):
        return "off"
    if is_done(habit, day):
        return "done"
    if day == today:
        return "today"
    return "missed"


def last_dots(habit, today, days=7):
    result = []
    for offset in range(days - 1, -1, -1):
        day = today - timedelta(days=offset)
        result.append(
            {
                "date": day,
                "weekday": WEEKDAYS_SHORT[day.weekday()],
                "status": day_status(habit, day, today),
                "is_today": day == today,
            }
        )
    return result


def activity_series(habits, today, days=30):
    start = today - timedelta(days=days - 1)
    habits_ids = [habit.id for habit in habits]
    counts = {}
    if habits_ids:
        rows = (
            Checkin.query.filter(
                Checkin.habit_id.in_(habits_ids),
                Checkin.done.is_(True),
                Checkin.date >= start,
                Checkin.date <= today,
            ).all()
        )
        for row in rows:
            counts[row.date] = counts.get(row.date, 0) + 1
    return [
        {
            "date": day,
            "count": counts.get(day, 0),
            "label": day.strftime("%d.%m"),
            "is_today": day == today,
        }
        for day in (start + timedelta(days=index) for index in range(days))
    ]


def month_matrix(habits, year, month, today):
    first_day = date(year, month, 1)
    days_in_month = monthrange(year, month)[1]
    start = first_day - timedelta(days=first_day.weekday())
    last_day = date(year, month, days_in_month)
    end = last_day + timedelta(days=(6 - last_day.weekday()))

    checkin_rows = []
    habit_ids = [habit.id for habit in habits]
    if habit_ids:
        checkin_rows = (
            Checkin.query.filter(
                Checkin.habit_id.in_(habit_ids),
                Checkin.done.is_(True),
                Checkin.date >= start,
                Checkin.date <= end,
            ).all()
        )
    done_map = {}
    for row in checkin_rows:
        done_map.setdefault(row.date, set()).add(row.habit_id)

    due_map = {}
    day = start
    while day <= end:
        if day > today:
            due_map[day] = []
        else:
            due_map[day] = [
                habit.id for habit in habits if is_scheduled(habit, day)
            ]
        day += timedelta(days=1)

    weeks = []
    week = []
    day = start
    while day <= end:
        due = len(due_map[day])
        done = len(done_map.get(day, set()) & set(due_map[day]))
        if due:
            ratio = done / due
            if done == 0:
                intensity = 0
            elif ratio < 0.34:
                intensity = 1
            elif ratio < 0.67:
                intensity = 2
            elif ratio < 1:
                intensity = 3
            else:
                intensity = 4
        else:
            intensity = -1  # нет привычек по расписанию

        week.append(
            {
                "date": day,
                "day": day.day,
                "in_month": day.month == month,
                "is_today": day == today,
                "future": day > today,
                "due": due,
                "done": done,
                "intensity": intensity,
            }
        )
        if len(week) == 7:
            weeks.append(week)
            week = []
        day += timedelta(days=1)

    return {
        "weeks": weeks,
        "first_day": first_day,
        "last_day": last_day,
        "prev": (first_day - timedelta(days=1)).strftime("%Y-%m"),
        "next": (last_day + timedelta(days=1)).strftime("%Y-%m"),
    }


def day_detail(habits, day):
    items = []
    for habit in habits:
        scheduled = is_scheduled(habit, day)
        checkin = checkin_for(habit, day)
        items.append(
            {
                "habit": habit,
                "scheduled": scheduled,
                "checkin": checkin,
                "done": bool(checkin and checkin.done),
            }
        )
    return items


def best_day(habits):
    ids = [habit.id for habit in habits]
    if not ids:
        return None
    rows = (
        Checkin.query.filter(Checkin.habit_id.in_(ids), Checkin.done.is_(True)).all()
    )
    counts = {}
    for row in rows:
        counts[row.date] = counts.get(row.date, 0) + 1
    if not counts:
        return None
    day, count = max(counts.items(), key=lambda item: (item[1], item[0]))
    return {"date": day, "count": count}
