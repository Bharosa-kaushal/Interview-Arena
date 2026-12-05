/*
 * Midnight Aurora theme switcher (dark / light).
 * Loaded in <head> WITHOUT "defer" so the saved theme is applied before the
 * page is painted (no flash of the wrong theme).
 */
(function () {
    "use strict";

    var KEY = "arena-theme";
    var root = document.documentElement;

    function readSaved() {
        try {
            var value = localStorage.getItem(KEY);
            return value === "light" || value === "dark" ? value : null;
        } catch (error) {
            return null;
        }
    }

    function save(theme) {
        try {
            localStorage.setItem(KEY, theme);
        } catch (error) {
            /* private mode: the theme still works, it just is not remembered */
        }
    }

    function updateButtons(theme) {
        var buttons = document.querySelectorAll("[data-theme-toggle]");

        for (var i = 0; i < buttons.length; i++) {
            var next = theme === "dark" ? "light" : "dark";

            buttons[i].textContent = theme === "dark" ? "\u2600 Light" : "\u263E Dark";
            buttons[i].setAttribute("aria-label", "Switch to " + next + " theme");
            buttons[i].setAttribute("title", "Switch to " + next + " theme");
        }
    }

    function apply(theme) {
        root.setAttribute("data-theme", theme);
        updateButtons(theme);
    }

    apply(readSaved() || "dark");

    document.addEventListener("DOMContentLoaded", function () {
        updateButtons(root.getAttribute("data-theme") || "dark");

        document.addEventListener("click", function (event) {
            var button = event.target.closest("[data-theme-toggle]");

            if (!button) return;

            var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";

            apply(next);
            save(next);
        });
    });
})();