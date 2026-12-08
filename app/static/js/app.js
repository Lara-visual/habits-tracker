(function () {
  "use strict";

  var csrfMeta = document.querySelector('meta[name="csrf-token"]');
  var csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

  function apiPost(url, payload) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify(payload || {}),
    }).then(function (response) {
      return response.json().catch(function () {
        return { ok: false, error: "Сервер вернул некорректный ответ." };
      });
    });
  }

  // ---------- mobile sidebar ----------
  var sidebar = document.querySelector("[data-sidebar]");
  var overlay = document.querySelector("[data-overlay]");
  var menuToggle = document.querySelector("[data-menu-toggle]");

  function closeMenu() {
    if (sidebar) sidebar.classList.remove("is-open");
    if (overlay) overlay.classList.remove("is-open");
  }

  if (menuToggle && sidebar) {
    menuToggle.addEventListener("click", function () {
      sidebar.classList.toggle("is-open");
      if (overlay) overlay.classList.toggle("is-open");
    });
  }

  if (overlay) overlay.addEventListener("click", closeMenu);
  if (sidebar) {
    sidebar.querySelectorAll("a").forEach(function (link) {
      link.addEventListener("click", closeMenu);
    });
  }

  // ---------- flash messages ----------
  document.querySelectorAll("[data-flash-close]").forEach(function (button) {
    button.addEventListener("click", function () {
      var flash = button.closest(".flash");
      if (flash) flash.remove();
    });
  });

  document.querySelectorAll(".flash").forEach(function (flash) {
    window.setTimeout(function () {
      flash.style.transition = "opacity 0.3s ease";
      flash.style.opacity = "0";
      window.setTimeout(function () {
        flash.remove();
      }, 320);
    }, 6000);
  });

  // ---------- destructive actions ----------
  document.querySelectorAll("form[data-confirm]").forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (!window.confirm(form.getAttribute("data-confirm"))) {
        event.preventDefault();
      }
    });
  });

  // ---------- theme ----------
  var root = document.documentElement;

  function applyTheme(theme) {
    root.setAttribute("data-theme", theme);
    try {
      localStorage.setItem("habit-theme", theme);
    } catch (error) {
      /* приватный режим */
    }
  }

  try {
    var stored = localStorage.getItem("habit-theme");
    if (stored === "light" || stored === "dark") {
      root.setAttribute("data-theme", stored);
    }
  } catch (error) {
    /* приватный режим */
  }

  document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
    button.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      applyTheme(next);
      apiPost("/api/theme", { theme: next }).catch(function () {
        /* тема уже применена локально */
      });
    });
  });

  // ---------- checkins without reload ----------
  function setProgress(summary) {
    if (!summary) return;
    var done = document.querySelector("[data-progress-done]");
    var total = document.querySelector("[data-progress-total]");
    var percent = document.querySelector("[data-progress-percent]");
    var ring = document.querySelector("[data-progress-ring]");
    var title = document.querySelector("[data-progress-title]");

    if (done) done.textContent = String(summary.done);
    if (total) total.textContent = String(summary.total);
    if (percent) percent.textContent = String(summary.percent);
    if (ring) ring.style.setProperty("--pct", String(summary.percent));
    if (title) {
      if (!summary.total) title.textContent = "Пока пусто";
      else if (!summary.left) title.textContent = "День закрыт";
      else title.textContent = "Осталось " + summary.left;
    }
  }

  function setStreak(row, habit) {
    if (!habit) return;
    var chip = row.querySelector(".streak-chip");
    if (chip) {
      chip.classList.toggle("is-zero", !habit.streak);
      var textNode = null;
      Array.prototype.forEach.call(chip.childNodes, function (node) {
        if (node.nodeType === 3 && node.nodeValue.trim()) textNode = node;
      });
      if (textNode) textNode.nodeValue = " " + habit.streak + " " + habit.unit + " ";
      else chip.appendChild(document.createTextNode(habit.streak + " " + habit.unit));
    }

    var dots = row.querySelectorAll(".dot-row .dot");
    var dot = dots[dots.length - 1];
    if (dot) {
      dot.classList.remove("is-done", "is-today", "is-missed", "is-off");
      dot.classList.add(habit.done ? "is-done" : "is-today");
    }
  }

  function markRow(row, saved) {
    var isDone = saved.done;
    row.classList.toggle("is-done", isDone);

    var check = row.querySelector(".habit-check");
    if (check) {
      check.classList.toggle("is-checked", isDone);
      var doneInput = check.form ? check.form.querySelector('input[name="done"]') : null;
      if (doneInput) doneInput.value = isDone ? "0" : "1";
      check.setAttribute("aria-pressed", isDone ? "true" : "false");
    }

    var valueInput = row.querySelector('.measure-form input[name="value"]');
    if (valueInput && typeof saved.value === "number") {
      valueInput.value = String(saved.value);
    }
  }

  function bindCheckinForm(form) {
    form.addEventListener("submit", function (event) {
      if (!window.fetch || !csrfToken) return; // обычная отправка, если API недоступен
      event.preventDefault();

      var data = new FormData(form);
      var payload = {
        habit_id: Number(data.get("habit_id")),
        date: data.get("date"),
      };
      if (data.get("done") !== null) payload.done = data.get("done") === "1";
      if (data.get("value") !== null && data.get("value") !== "") {
        payload.value = Number(data.get("value"));
      }

      var row = form.closest("[data-habit-row]");
      var buttons = form.querySelectorAll("button");
      buttons.forEach(function (button) {
        button.disabled = true;
      });
      form.classList.add("is-busy");

      apiPost("/api/checkin", payload)
        .then(function (response) {
          if (!response || !response.ok) {
            throw new Error((response && response.error) || "Не удалось сохранить отметку.");
          }
          if (row) {
            markRow(row, response.checkin);
            setStreak(row, response.habit);
          }
          setProgress(response.today);

          var live = document.querySelector("[data-live]");
          if (live) {
            live.textContent = response.checkin.done
              ? "Отметка сохранена."
              : "Отметка снята.";
          }
        })
        .catch(function (error) {
          window.alert(error.message || "Не удалось сохранить отметку. Проверьте соединение.");
        })
        .finally(function () {
          buttons.forEach(function (button) {
            button.disabled = false;
          });
          form.classList.remove("is-busy");
        });
    });
  }

  document.querySelectorAll("[data-checkin-form]").forEach(bindCheckinForm);

  // ---------- PWA ----------
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js").catch(function () {
        /* без service worker приложение всё равно работает */
      });
    });
  }

  var deferredPrompt = null;
  var installButtons = document.querySelectorAll("[data-install-pwa]");

  window.addEventListener("beforeinstallprompt", function (event) {
    event.preventDefault();
    deferredPrompt = event;
    installButtons.forEach(function (button) {
      button.hidden = false;
    });
  });

  installButtons.forEach(function (button) {
    button.addEventListener("click", function () {
      if (!deferredPrompt) {
        window.alert(
          "Установка недоступна в этом браузере. Откройте меню браузера и выберите «Установить приложение»."
        );
        return;
      }
      deferredPrompt.prompt();
      deferredPrompt.userChoice.finally(function () {
        deferredPrompt = null;
      });
    });
  });
})();
