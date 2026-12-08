"""Быстрый smoke-прогон страниц кейса 03."""

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:5003"
PAGES = [
    "/",
    "/habits",
    "/habits?status=archive",
    "/habits/new",
    "/calendar",
    "/stats",
    "/categories",
    "/settings",
]


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_context(viewport={"width": 1440, "height": 1000}).new_page()
        page.goto(f"{BASE}/login")
        page.fill("#email", "demo@example.com")
        page.fill("#password", "demo123")
        page.click("button[type=submit]")
        page.wait_for_url(f"{BASE}/")
        print("login ok:", page.url)
        for path in PAGES:
            response = page.goto(BASE + path)
            h1 = page.locator("h1").first.inner_text() if page.locator("h1").count() else "(no h1)"
            print(f"{path:30} {response.status}  {h1}")
        # карточка привычки
        page.goto(BASE + "/habits")
        href = page.locator(".habit-card-title a").first.get_attribute("href")
        response = page.goto(BASE + href)
        print(f"{href:30} {response.status}  {page.locator('h1').first.inner_text()}")
        browser.close()
        browser.close()


if __name__ == "__main__":
    main()
