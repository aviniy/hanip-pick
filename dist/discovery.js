"use strict";

function installSearchHistory({ element, won, restore, focusSearch, onSavedChange }) {
  const recentKey = "hanip.recent-searches.v1";
  const savedKey = "hanip.saved-searches.v1";
  const panel = document.querySelector("#recent-searches");
  const list = document.querySelector("#recent-items");
  const savedPanel = document.querySelector("#saved-searches");
  const savedList = document.querySelector("#saved-items");
  const recentLimit = 8;

  function normalizeEntry(entry) {
    const string = value => typeof value === "string" ? value.slice(0, 100) : "";
    const number = (value, maximum) => Number.isInteger(value) && value > 0 && value <= maximum ? value : null;
    return { query: string(entry.query), region: string(entry.region), district: string(entry.district),
      category: string(entry.category), budget: number(entry.budget, 1000000), verified: entry.verified === true,
      sort: string(entry.sort) || "default",
      partySize: number(entry.partySize, 6), perPerson: number(entry.perPerson, 1000000),
      excluded: Array.isArray(entry.excluded) ? [...new Set(entry.excluded.filter(value => typeof value === "string" && value.length < 40))].slice(0, 20).sort() : [] };
  }

  function loadEntries(key, limit) {
    try {
      const saved = JSON.parse(localStorage.getItem(key) || "[]");
      return Array.isArray(saved) ? saved.filter(entry => entry && typeof entry === "object").map(normalizeEntry)
        .filter(entry => entry.query || entry.budget || entry.partySize || entry.perPerson || entry.excluded.length).slice(0, limit) : [];
    } catch { return []; }
  }

  function persist(key, values) {
    try {
      if (values.length) localStorage.setItem(key, JSON.stringify(values)); else localStorage.removeItem(key);
    } catch { /* Search remains available when storage is unavailable. */ }
  }

  let entries = loadEntries(recentKey, recentLimit);
  let saved = loadEntries(savedKey);
  const identity = entry => JSON.stringify(normalizeEntry(entry));
  const isSaved = entry => saved.some(item => identity(item) === identity(entry));

  function renderHistory() {
    panel.hidden = !entries.length;
    savedPanel.hidden = !saved.length;
    list.replaceChildren(...rows(entries, false));
    savedList.replaceChildren(...rows(saved, true));
  }

  function rows(values, pinned) {
    return values.map(entry => {
      const row = element("li");
      const button = element("button", "recent-chip", entry.query || "메뉴 추천");
      button.type = "button";
      const area = [entry.region, entry.district].filter(Boolean).join(" ");
      const filters = [area, entry.category, entry.budget && `총 ${won(entry.budget)}`,
        entry.partySize && `${entry.partySize}명`, entry.perPerson && `1인 ${won(entry.perPerson)}`,
        entry.excluded.length && `${entry.excluded.join(", ")} 제외`,
        entry.verified && "최소 주문 확인"].filter(Boolean);
      if (filters.length) button.append(element("small", "", ` · ${filters.join(" · ")}`));
      button.addEventListener("click", () => restore(entry));
      row.append(button);
      if (pinned) {
        const remove = element("button", "saved-remove", "×");
        remove.type = "button";
        remove.setAttribute("aria-label", `${entry.query || "메뉴 추천"} 저장 해제`);
        remove.addEventListener("click", () => {
          toggleSaved(entry);
          if (saved.length) savedPanel.querySelector("summary").focus(); else focusSearch();
        });
        row.append(remove);
      }
      return row;
    });
  }

  function remember(entry) {
    entries = [normalizeEntry(entry), ...entries.filter(previous => identity(previous) !== identity(entry))].slice(0, recentLimit);
    persist(recentKey, entries);
    renderHistory();
  }

  function toggleSaved(entry) {
    if (isSaved(entry)) saved = saved.filter(previous => identity(previous) !== identity(entry));
    else {
      saved = [normalizeEntry(entry), ...saved];
      savedPanel.open = true;
    }
    persist(savedKey, saved);
    renderHistory();
    onSavedChange();
  }

  document.querySelector("#clear-recent").addEventListener("click", () => {
    entries = [];
    panel.open = false;
    persist(recentKey, entries);
    renderHistory();
    focusSearch();
  });
  renderHistory();
  return { remember, isSaved, toggleSaved };
}

function installComparison({ element, won, showDetails, focusResults, copyButton }) {
  const maximum = 3;
  const key = "hanip.comparison.v1";
  const selected = new Map();
  const shelf = document.querySelector("#compare-shelf");
  const count = document.querySelector("#compare-count");
  const items = document.querySelector("#compare-items");
  const message = document.querySelector("#compare-message");
  const open = document.querySelector("#open-comparison");
  const clear = document.querySelector("#clear-comparison");
  const nav = document.querySelector("#nav-comparison");
  const navCount = document.querySelector("#nav-compare-count");
  const help = document.querySelector("#comparison-help");
  const comparison = document.querySelector("#compare-dialog");
  const body = document.querySelector("#compare-body");
  const copy = document.querySelector("#compare-copy");
  try {
    const entries = JSON.parse(sessionStorage.getItem(key) || "[]");
    if (Array.isArray(entries)) {
      for (const entry of entries.slice(0, maximum)) {
        const store = entry?.store;
        if (!store || typeof store.id !== "string" || typeof store.name !== "string" || !Array.isArray(store.menus)) continue;
        if (!store.menus.every(menu => menu && typeof menu.label === "string")) continue;
        selected.set(store.id, entry);
      }
    }
  } catch { /* Comparing still works when session storage is unavailable. */ }

  function updateButton(button) {
    const pressed = selected.has(button.dataset.compareId);
    button.setAttribute("aria-pressed", String(pressed));
    button.title = `${button.dataset.storeName} 비교`;
    button.setAttribute("aria-label", button.title);
    button.textContent = pressed ? "비교 담김" : "비교 담기";
  }

  function refresh() {
    try {
      if (selected.size) sessionStorage.setItem(key, JSON.stringify([...selected.values()]));
      else sessionStorage.removeItem(key);
    } catch { /* Keep the current comparison in memory. */ }
    shelf.hidden = !selected.size;
    count.textContent = `${selected.size}/${maximum}`;
    navCount.textContent = String(selected.size);
    navCount.hidden = !selected.size;
    nav.setAttribute("aria-label", selected.size ? `비교함, 가게 ${selected.size}곳` : "비교함");
    if (selected.size) help.hidden = true;
    open.disabled = selected.size < 2;
    items.replaceChildren(...Array.from(selected.values(), ({ store }) => {
      const row = element("li");
      const chip = element("button", "compare-chip", `${store.name} ×`);
      chip.type = "button";
      chip.title = store.name;
      chip.setAttribute("aria-label", `${store.name} 비교에서 빼기`);
      chip.addEventListener("click", () => {
        selected.delete(store.id);
        refresh();
        if (selected.size) clear.focus(); else focusResults();
      });
      row.append(chip);
      return row;
    }));
    document.querySelectorAll("[data-compare-id]").forEach(updateButton);
  }

  function button(store, recommendation, { query, people, budget, status }) {
    const toggle = element("button", "store-details compare-toggle");
    toggle.type = "button";
    toggle.dataset.compareId = store.id;
    toggle.dataset.storeName = store.name;
    toggle.addEventListener("click", () => {
      message.textContent = "";
      if (selected.has(store.id)) selected.delete(store.id);
      else if (selected.size >= maximum) {
        message.textContent = "가게는 최대 3곳까지 비교할 수 있어요. 비교함에서 한 곳을 먼저 빼 주세요.";
        shelf.scrollIntoView({ block: "nearest" });
        return;
      } else {
        selected.set(store.id, { store, recommendation, query, people, budget, status });
      }
      refresh();
    });
    updateButton(toggle);
    return toggle;
  }

  function renderTable() {
    const entries = [...selected.values()];
    const table = element("table", entries.length === maximum ? "compare-table has-three" : "compare-table");
    const header = element("tr");
    const firstColumn = element("th", "", "비교 항목");
    firstColumn.scope = "col";
    header.append(firstColumn);
    for (const { store } of entries) {
      const column = element("th", "", store.name);
      column.scope = "col";
      if (store.address || store.region) column.append(element("small", "", store.address || store.region));
      header.append(column);
    }
    table.createTHead().append(header);
    const rows = table.createTBody();

    function addRow(label, fill) {
      const row = rows.insertRow();
      const title = element("th", "", label);
      title.scope = "row";
      row.append(title);
      for (const entry of entries) fill(row.insertCell(), entry);
    }

    const eligible = entries.filter(({ recommendation }) => Number.isFinite(recommendation?.total_price));
    const lowest = eligible.length > 1 && eligible.every(entry => entry.people === eligible[0].people)
      ? Math.min(...eligible.map(entry => entry.recommendation.total_price)) : null;
    addRow("메뉴", (cell, { store, recommendation }) => {
      const menus = element("ul", "compare-menu");
      if (recommendation?.menus?.length) {
        for (const line of recommendation.menus) {
          const name = line.quantity > 1 ? `${line.name} × ${line.quantity}` : line.name;
          menus.append(element("li", "", name));
        }
      } else {
        for (const line of store.menus.slice(0, 3)) {
          menus.append(element("li", "", line.price ? `${line.label} · ${line.price}` : line.label));
        }
      }
      cell.append(menus.childElementCount ? menus : document.createTextNode("등록된 메뉴 없음"));
    });
    addRow("주문 합계", (cell, { recommendation, status }) => {
      const total = recommendation?.total_price;
      if (!Number.isFinite(total)) {
        cell.textContent = status || "주문 조합 없음";
        return;
      }
      cell.append(element("strong", "", won(total)));
      if (total === lowest) {
        cell.className = "lowest-comparison";
        cell.append(element("small", "", "비교 가게 중 최저"));
      }
    });
    addRow("최소 주문", (cell, { store }) => {
      cell.textContent = Number.isFinite(store.minimum) ? won(store.minimum) : "정보 없음";
      if (Number.isFinite(store.minimum) && store.minimum_source === "verified") {
        cell.append(element("small", "", "수집 시점 확인"));
      }
    });
    addRow("담은 조건", (cell, { query, people, budget }) => {
      cell.textContent = [query || "가게 목록", people > 1 && `${people}명`, budget != null && `총예산 ${won(budget)}`]
        .filter(Boolean).join(" · ");
    });
    addRow("전체 메뉴", (cell, { store, recommendation }) => {
      const details = element("button", "store-details", "전체 메뉴 보기");
      details.type = "button";
      details.addEventListener("click", () => {
        comparison.close();
        showDetails(store, recommendation);
      });
      cell.append(details);
    });
    body.replaceChildren(table);
  }

  clear.addEventListener("click", () => {
    selected.clear();
    message.textContent = "";
    refresh();
    focusResults();
  });
  function showComparison() {
    if (selected.size < 2) return;
    renderTable();
    const text = [...selected.values()].map(({ store, recommendation }) => {
      const menus = recommendation?.menus?.length ? recommendation.menus.map(line => `${line.name} × ${line.quantity}`)
        : store.menus.slice(0, 3).map(line => line.label);
      const total = Number.isFinite(recommendation?.total_price) ? `주문 합계 ${won(recommendation.total_price)}` : "";
      const minimum = Number.isFinite(store.minimum) ? `최소 주문 ${won(store.minimum)}` : "";
      return [store.name, ...menus, total, minimum].filter(Boolean).join("\n");
    }).join("\n\n");
    copy.replaceChildren(copyButton("비교 내용 복사", text));
    comparison.showModal();
    body.scrollLeft = 0;
  }

  open.addEventListener("click", showComparison);
  nav.addEventListener("click", () => {
    if (selected.size > 1) {
      showComparison();
      return;
    }
    if (selected.size === 1) {
      message.textContent = "가게를 한 곳 더 담으면 나란히 비교할 수 있어요.";
      shelf.scrollIntoView({ block: "nearest" });
      shelf.focus({ preventScroll: true });
      return;
    }
    help.textContent = "비교할 가게에서 ‘비교 담기’를 눌러주세요.";
    help.hidden = false;
    focusResults();
  });
  refresh();
  return { button, enableNavigation: () => { nav.hidden = false; } };
}
