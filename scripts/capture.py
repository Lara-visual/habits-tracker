"""Сквозные проверки и скриншоты для кейса «Привычка».

Запуск (из папки cases/03-habits, при работающем run.py):
    ..\\..\\.venv\\Scripts\\python.exe scripts\\capture.py
"""

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:5003"
CASE_DIR = Path(__file__).resolve().parents[1]
ROOT = CASE_DIR.parents[1]
SHOTS = ROOT / "docs" / "screenshots" / "03-habits"
REPORTS = ROOT / "docs" / "testing"
DB_PATH = CASE_DIR / "instance" / "habits.db"

checks = []


def check(name, condition, detail=""):
    checks.append((name, bool(condition), detail))
    status = "OK   " if condition else "FAIL "
    print(status + name + (f" — {detail}" if detail else ""))


def shot(page, name, full_page=True):
    SHOTS.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SHOTS / name), full_page=full_page)
    print(f"     screenshot: {name}")


def login(page, email="demo@example.com", password="demo123"):
    page.goto(f"{BASE}/login")
    page.fill("#email", email)
    page.fill("#password", password)
    page.click("button[type=submit]")
    page.wait_for_url(f"{BASE}/")
    page.wait_for_selector("h1")


def csrf(page):
    return page.locator('meta[name="csrf-token"]').get_attribute("content")


def db_query(sql, params=()):
    conn = sqlite3.connect(DB_PATH)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def no_horizontal_scroll(page):
    return page.evaluate(
        "() => ({scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth})"
    )


def check_viewport(page, width, height, pages):
    page.set_viewport_size({"width": width, "height": height})
    for path, label in pages:
        page.goto(BASE + path)
        page.wait_for_timeout(250)
        m = no_horizontal_scroll(page)
        check(
            f"{label} {width}px без горизонтального скролла",
            m["scroll"] <= m["client"] + 1,
            str(m),
        )


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)

    stamp = date.today().strftime("%Y%m%d")
    habit_name = f"QA привычка {stamp}"
    habit_name_edit = habit_name + " обновлённая"
    category_name = f"QA категория {stamp}"
    qa_email = f"qa+{stamp}@example.com"

    demo_habit_id = db_query(
        "select id from habits where name = ? and archived = 0 order by id limit 1",
        ("Пить 8 стаканов воды",),
    )[0][0]

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)

        # ---------- anonymous ----------
        anon = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
        response = anon.goto(f"{BASE}/")
        check("Гость перенаправляется на вход", "/login" in anon.url, anon.url)
        anon.goto(f"{BASE}/login")
        check("Страница входа открывается", anon.locator("h2").inner_text() == "Вход")
        shot(anon, "01-login.png", full_page=False)
        response = anon.goto(f"{BASE}/habits/{demo_habit_id}")
        check("Гость не имеет доступа к карточке привычки", "/login" in response.url, response.url)
        anon.close()

        # ---------- demo desktop ----------
        context = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        login(page)

        check("Вход демо-пользователя", "Анна" in page.locator(".user-meta").inner_text())
        check("Заголовок «Сегодня»", "Привет" in page.locator("h1").inner_text())
        check("Прогресс дня отображается", page.locator("[data-progress-ring]").count() == 1)
        check("Блок сравнения отображается", page.locator(".recommendation").count() == 1)
        check("Список привычек на сегодня отображается", page.locator(".habit-item").count() >= 1)
        shot(page, "02-today.png")

        # toggle checkin via AJAX on today
        first_row = page.locator(".habit-item").first
        habit_id_attr = first_row.get_attribute("data-habit-row")
        was_done = "is-done" in (first_row.get_attribute("class") or "")
        first_row.locator(".habit-check, .measure-form button[type=submit]").first.click()
        page.wait_for_timeout(900)
        first_row = page.locator(f'.habit-item[data-habit-row="{habit_id_attr}"]')
        now_done = "is-done" in (first_row.get_attribute("class") or "")
        check("Отметка на сегодня переключается без перезагрузки", was_done != now_done, f"{was_done}->{now_done}")
        # revert to keep state predictable
        first_row.locator(".habit-check, .measure-form button[type=submit]").first.click()
        page.wait_for_timeout(900)

        # create habit
        page.goto(f"{BASE}/habits/new")
        check("Форма новой привычки открывается", page.locator("h1").inner_text().strip() == "Какая привычка?")
        page.fill("#name", habit_name)
        health_value = page.locator('#category option', has_text='Здоровье').first.get_attribute('value')
        page.select_option("#category", value=health_value)
        page.check('input[name="schedule_type"][value="daily"]', force=True)
        page.fill("#unit", "страниц")
        page.fill("#target_value", "5")
        page.fill("#reminder_time", "21:30")
        page.fill("#allowed_skips", "1")
        page.click('main form button[type=submit]')
        page.wait_for_selector(".flash-success")
        check("Привычка создаётся", "создана" in page.locator(".flash-success").inner_text().lower())
        shot(page, "03-habits-after-create.png")

        habit_id = db_query("select id from habits where name = ?", (habit_name,))[0][0]

        # edit habit
        page.goto(f"{BASE}/habits/{habit_id}/edit")
        page.fill("#name", habit_name_edit)
        page.check('input[name="schedule_type"][value="weekdays"]', force=True)
        for i in range(7):
            cb = page.locator(f'input[name="weekdays"][value="{i}"]')
            if cb.is_checked():
                cb.uncheck(force=True)
        for i in [0, 2, 4]:
            page.check(f'input[name="weekdays"][value="{i}"]', force=True)
        page.click('main form button[type=submit]')
        page.wait_for_selector(".flash-success")
        check("Привычка редактируется", "сохранены" in page.locator(".flash-success").inner_text().lower())
        schedule = db_query("select schedule_type, weekdays from habits where id = ?", (habit_id,))[0]
        check("Расписание по дням сохраняется", schedule == ("weekdays", "0,2,4"), str(schedule))

        # detail + past day checkin
        page.goto(f"{BASE}/habits/{habit_id}")
        check("Карточка привычки открывается", habit_name_edit in page.locator("h1").inner_text())
        shot(page, "04-habit-detail.png")
        past = (date.today() - timedelta(days=1)).isoformat()
        resp = context.request.post(
            f"{BASE}/api/checkin",
            data=json.dumps({"habit_id": habit_id, "date": past, "done": True}),
            headers={"X-CSRFToken": csrf(page), "Content-Type": "application/json"},
        )
        payload = resp.json()
        check("API checkin для прошлого дня работает", resp.status == 200 and payload.get("ok"), str(resp.status))
        exists = db_query(
            "select done from checkins where habit_id = ? and date = ?",
            (habit_id, past),
        )
        check("Отметка прошлого дня записана в БД", bool(exists) and exists[0][0] == 1, str(exists))

        # measurable value via API
        resp = context.request.post(
            f"{BASE}/api/checkin",
            data=json.dumps({"habit_id": habit_id, "date": date.today().isoformat(), "value": 5}),
            headers={"X-CSRFToken": csrf(page), "Content-Type": "application/json"},
        )
        payload = resp.json()
        check("Измеримая отметка сохраняет значение", resp.status == 200 and payload.get("checkin", {}).get("value") == 5, str(payload.get("checkin")))

        # habits list and filters
        page.goto(f"{BASE}/habits")
        check("Список привычек открывается", page.locator(".habit-card").count() >= 5)
        page.fill("#q", "QA")
        page.click('.filter-bar button[type=submit]')
        page.wait_for_timeout(400)
        check("Поиск по привычкам работает", page.locator(".habit-card", has_text="QA").count() >= 1)
        shot(page, "05-habits.png")

        # calendar
        page.goto(f"{BASE}/calendar")
        check("Календарь открывается", "календарь" in page.locator("h1").inner_text().lower() or page.locator(".heatmap").count() == 1)
        check("Теплокарта отрисована", page.locator(".heat-cell").count() >= 28)
        shot(page, "06-calendar.png")
        # click past day cell
        past_cell = page.locator(".heat-cell:not(.is-out):not(.is-future)").nth(1)
        past_cell.click()
        page.wait_for_timeout(300)
        check("Выбор дня в календаре работает", page.locator(".day-panel-title h2").count() == 1)

        # stats
        page.goto(f"{BASE}/stats")
        check("Статистика открывается", page.locator("h1").inner_text() == "Статистика")
        check("Карточки статистики есть", page.locator(".stat-card").count() >= 4)
        check("График активности есть", page.locator(".chart-wrap svg").count() >= 1)
        shot(page, "07-stats.png")

        # categories
        page.goto(f"{BASE}/categories")
        check("Категории открываются", page.locator("h1").inner_text() == "Категории")
        page.fill("#new-name", category_name)
        page.select_option("#new-icon", "🎯")
        page.click('.category-form button[type=submit]')
        page.wait_for_selector(".flash-success")
        check("Категория создаётся", page.locator(".category-item-body strong", has_text=category_name).count() == 1)
        cat_id = db_query("select id from categories where name = ?", (category_name,))[0][0]
        # delete empty category
        page.locator(f'input[name="category_id"][value="{cat_id}"] + input[name="name"]').first  # ensure exists
        page.on("dialog", lambda d: d.accept())
        delete_form = page.locator(f'form:has(input[name="action"][value="delete"]) input[name="category_id"][value="{cat_id}"]')
        delete_form.locator("xpath=..").locator('button[type=submit]').click()
        page.wait_for_selector(".flash")
        check("Пустая категория удаляется", db_query("select id from categories where id = ?", (cat_id,)) == [])
        shot(page, "08-categories.png")

        # settings
        page.goto(f"{BASE}/settings")
        check("Настройки открываются", page.locator("h1").inner_text() == "Настройки")
        page.check('.theme-choices input[name="theme"][value="dark"]', force=True)
        page.locator('form:has(input[name="action"][value="theme"]) button[type=submit]').click()
        page.wait_for_selector(".flash-success")
        check("Тёмная тема сохраняется", page.locator("html").get_attribute("data-theme") == "dark")
        shot(page, "09-settings-dark.png")
        page.click("[data-theme-toggle]")
        page.wait_for_timeout(400)
        check("Переключатель темы работает", page.locator("html").get_attribute("data-theme") == "light")

        # export
        resp = context.request.get(f"{BASE}/export.json")
        check("Экспорт JSON отдаётся", resp.status == 200, str(resp.status))
        exported = resp.json()
        check("Экспорт JSON содержит привычки", "habits" in exported and len(exported["habits"]) >= 1)
        check("Экспорт JSON не содержит паролей", "password" not in json.dumps(exported).lower())
        resp = context.request.get(f"{BASE}/export.csv")
        check("Экспорт CSV отдаётся", resp.status == 200 and "text/csv" in resp.headers.get("content-type", ""), str(resp.status))

        # PWA
        resp = context.request.get(f"{BASE}/manifest.webmanifest")
        manifest = resp.json()
        check("Манифест отдаётся", resp.status == 200 and manifest.get("short_name") == "Привычка")
        check("Манифест содержит иконки", {i["sizes"] for i in manifest.get("icons", [])} >= {"192x192", "512x512"})
        resp = context.request.get(f"{BASE}/sw.js")
        check("Service worker отдаётся", resp.status == 200 and "CACHE" in resp.text())
        check("Service-Worker-Allowed равен /", resp.headers.get("service-worker-allowed") == "/")
        resp = context.request.get(f"{BASE}/offline")
        check("Офлайн-страница открывается", resp.status == 200 and "Нет соединения" in resp.text())
        for icon in ("icon-192.png", "icon-512.png", "icon-maskable-512.png", "icon.svg"):
            status = context.request.get(f"{BASE}/static/img/{icon}").status
            check(f"Иконка {icon} доступна", status == 200, str(status))

        # archive and delete QA habit
        page.goto(f"{BASE}/habits/{habit_id}")
        page.locator('form[action*="/archive"] button[type=submit]').first.click()
        page.wait_for_selector(".flash")
        archived = db_query("select archived from habits where id = ?", (habit_id,))[0][0]
        check("Привычка архивируется", archived == 1, str(archived))
        page.goto(f"{BASE}/habits?status=archive")
        check("Архивная привычка видна в архиве", page.locator(".habit-card", has_text=habit_name_edit).count() == 1)
        page.locator(f'.habit-card:has-text("{habit_name_edit}") form[action*="/delete"] button[type=submit]').click()
        page.wait_for_selector(".flash")
        check("Архивная привычка удаляется", db_query("select id from habits where id = ?", (habit_id,)) == [])

        # 404
        response = page.goto(f"{BASE}/habits/999999")
        check("Несуществующая привычка отдаёт 404", response.status == 404, str(response.status))
        shot(page, "10-404.png", full_page=False)

        # ---------- isolation ----------
        second = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
        second.goto(f"{BASE}/register")
        second.fill("#name", "QA User")
        second.fill("#email", qa_email)
        second.fill("#password", "qapass123")
        second.fill("#password2", "qapass123")
        second.click("button[type=submit]")
        second.wait_for_url(f"{BASE}/habits/new")
        check("Регистрация создаёт отдельный аккаунт", "QA" in second.locator(".user-meta, .topbar-avatar").first.inner_text() or second.url.endswith("/habits/new"))
        second.goto(f"{BASE}/habits")
        check("Новый аккаунт не видит чужие привычки", second.locator(".habit-card").count() == 0, str(second.locator(".habit-card").count()))
        response = second.goto(f"{BASE}/habits/{demo_habit_id}")
        check("Чужая привычка недоступна (404)", response.status == 404, str(response.status))
        resp = second.context.request.get(f"{BASE}/export.json")
        exp = resp.json()
        check("Экспорт нового аккаунта не содержит чужих привычек", len(exp.get("habits", [])) == 0)
        second.close()

        # ---------- responsive ----------
        responsive_pages = [
            ("/", "Сегодня"),
            ("/habits", "Привычки"),
            ("/calendar", "Календарь"),
            ("/stats", "Статистика"),
            ("/categories", "Категории"),
            ("/settings", "Настройки"),
        ]
        for width, height in [(1440, 1000), (1024, 900), (768, 900), (375, 812), (360, 800)]:
            check_viewport(page, width, height, responsive_pages)

        page.set_viewport_size({"width": 375, "height": 812})
        page.goto(f"{BASE}/")
        check("Мобильная нижняя навигация видна", page.locator(".bottom-nav").is_visible())
        shot(page, "11-mobile-today.png")
        page.goto(f"{BASE}/habits")
        shot(page, "12-mobile-habits.png")
        page.goto(f"{BASE}/calendar")
        shot(page, "13-mobile-calendar.png")
        page.goto(f"{BASE}/stats")
        shot(page, "14-mobile-stats.png")
        page.goto(f"{BASE}/")
        page.click("[data-menu-toggle]")
        page.wait_for_selector(".sidebar.is-open")
        check("Мобильное меню открывается", "is-open" in (page.locator("[data-sidebar]").get_attribute("class") or ""))
        shot(page, "15-mobile-menu.png", full_page=False)
        page.set_viewport_size({"width": 360, "height": 800})
        page.goto(f"{BASE}/offline")
        shot(page, "16-mobile-offline.png", full_page=False)

        browser.close()

    # cleanup QA users/categories leftovers
    conn = sqlite3.connect(DB_PATH)
    try:
        qa_users = conn.execute("select id from users where email like 'qa+%@example.com'").fetchall()
        for (uid,) in qa_users:
            conn.execute("delete from checkins where habit_id in (select id from habits where user_id=?)", (uid,))
            conn.execute("delete from habits where user_id=?", (uid,))
            conn.execute("delete from categories where user_id=?", (uid,))
            conn.execute("delete from users where id=?", (uid,))
        conn.execute("delete from habits where name like 'QA привычка %'")
        conn.execute("delete from categories where name like 'QA категория %'")
        conn.commit()
    finally:
        conn.close()

    passed = sum(1 for _, ok, _ in checks if ok)
    lines = [
        "# Тестирование MVP №3 «Привычка»",
        "",
        f"Дата прогона: {date.today().strftime('%d.%m.%Y')}",
        f"Проверок: {len(checks)}, успешно: {passed}, ошибок: {len(checks) - passed}.",
        "",
        "| № | Проверка | Результат | Комментарий |",
        "|---|----------|-----------|-------------|",
    ]
    for i, (name, ok, detail) in enumerate(checks, 1):
        lines.append(f"| {i} | {name} | {'✅' if ok else '❌'} | {detail} |")
    lines += ["", "Скриншоты: `docs/screenshots/03-habits/`.", ""]
    (REPORTS / "03-habits-test-report.md").write_text("\n".join(lines), encoding="utf-8")

    print(f"\nИтого: {passed}/{len(checks)} проверок прошли.")
    if passed != len(checks):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
