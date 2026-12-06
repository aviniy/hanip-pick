"use strict";

const dishShortcuts = document.querySelectorAll(".dish-links [data-query]");

function markSelectedMenu(query) {
  for (const link of dishShortcuts) {
    if (query === link.dataset.query) link.setAttribute("aria-current", "true");
    else link.removeAttribute("aria-current");
  }
}
