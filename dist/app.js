"use strict";

let staticOnly = location.protocol === "file:";
let stores = [];
const searchField = document.querySelector("#query");
const resultsSection = document.querySelector("#results");
const resultsTitle = document.querySelector("#results-title");
const summary = document.querySelector("#summary");
const feedback = document.querySelector("#search-feedback");
const tasteAnalysis = document.querySelector("#taste-analysis");
const comboNote = document.querySelector("#combo-note");
const listHead = document.querySelector("#list-head");
const grid = document.querySelector("#stores");
const categoryField = document.querySelector("#category");
const resultCategories = document.querySelector("#result-categories");
const sortField = document.querySelector("#sort");
const excessOption = sortField.querySelector('option[value="excess"]');
const totalOption = sortField.querySelector('option[value="total"]');
const relevanceOption = sortField.querySelector('option[value="relevance"]');
const regionField = document.querySelector("#region");
const deliveryFilter = document.querySelector("#delivery-only");
const deliveryCount = document.querySelector("#delivery-count");
const pagination = document.querySelector("#pagination");
const dialog = document.querySelector("#info");
const dialogBody = document.querySelector("#dialog-body");
const pageSize = 9;
const amountFormat = new Intl.NumberFormat("ko-KR");

function won(amount) {
  return `${amountFormat.format(amount)}원`;
}

const state = { query: "", rawQuery: "", page: 1, resultCategory: "", response: null, listing: null, pending: null, error: "" };
let activeAccount = null;
let regionPicked = false;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function normalize(value) {
  return value.normalize("NFKC").toLocaleLowerCase("ko").replace(/\s+/g, "");
}

function menuRow(menu, matched = false) {
  const row = element("li", matched ? "menu-row matched" : "menu-row");
  const name = element("span", "menu-name", menu.label);
  if (menu.quantity > 1) name.append(element("small", "menu-quantity", ` × ${menu.quantity}`));
  row.append(name);
  if (menu.price) {
    const price = element("span", "menu-price", menu.price);
    if (menu.unitPrice) price.append(element("small", "unit-price", `개당 ${menu.unitPrice}`));
    row.append(price);
  }
  return row;
}

function minimumLabel(store) {
  const price = store.minimum === null ? "정보 없음" : won(store.minimum);
  return `배달 최소 주문 · ${price}${store.minimum !== null && !store.delivery ? " (기본값)" : ""}`;
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (response.status === 404 && !response.headers.get("Content-Type")?.includes("application/json")) {
    const error = new Error("API를 찾을 수 없어요.");
    error.missingEndpoint = true;
    throw error;
  }
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "요청을 처리할 수 없어요.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function fillDetails(store, preferred, menuError = "") {
  document.querySelector("#dialog-title").textContent = store.name;
  document.querySelector("#dialog-category").textContent = store.category;
  document.querySelector("#dialog-category").className = "card-category";
  const info = element("div", "dialog-meta");
  info.append(element("p", "", store.address || "주소 정보 없음"));
  if (store.hours) info.append(element("p", "", `영업 시간 · ${store.hours.trim()}`));
  if (store.telephone && /^[\d\s()+-]+$/.test(store.telephone)) {
    const phone = element("a", "", store.telephone.trim());
    phone.href = `tel:${store.telephone.replace(/[^+\d]/g, "")}`;
    info.append(phone);
  }
  info.append(element("p", store.delivery ? "minimum verified" : "", minimumLabel(store)));
  if (!staticOnly && store.menus.length) info.append(delivery.orderButton(store));
  for (const item of store.menu_sources || []) {
    let url;
    try { url = new URL(item.source_url); } catch { /* 링크 없는 자료도 출처를 표시한다. */ }
    const source = element(url?.protocol === "https:" ? "a" : "p", "",
      ["메뉴 출처", item.source, item.snapshot_date].filter(Boolean).join(" · "));
    if (source.tagName === "A") source.href = url.href;
    info.append(source);
  }
  if (!store.menu_sources?.length && store.id.startsWith("chungbuk-goodprice-")) {
    const source = element("a", "", "메뉴 가격 출처 · 충청북도 착한가격업소 (2026. 9.)");
    source.href = "https://www.data.go.kr/data/15083301/fileData.do";
    info.append(source);
  }

  const menu = element("ul", "menu-list");
  for (const item of store.menus) menu.append(menuRow(item, preferred.has(item.menu_id) || matchesMenu(item)));
  if (!store.menus.length) menu.append(element("li", "address", "가져온 메뉴 정보가 없습니다."));
  dialogBody.replaceChildren(info, element("h3", "", store.delivery ? "배달 메뉴" : "등록된 메뉴"), menu);
  if (menuError) dialogBody.append(element("p", "search-feedback", menuError));
}

let detailRequest;
async function showDetails(store, recommendation) {
  const preferred = new Set(recommendation?.menus?.filter(menu => menu.is_preferred).map(menu => menu.menu_id));
  detailRequest?.abort();
  const controller = new AbortController();
  detailRequest = controller;
  fillDetails(store, preferred, staticOnly ? "" : "전체 메뉴를 불러오는 중이에요.");
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  if (staticOnly) return;
  try {
    const { restaurant } = await api(`/api/restaurants/${encodeURIComponent(store.id)}`, { signal: controller.signal });
    if (!controller.signal.aborted) fillDetails(restaurant, preferred);
  } catch {
    if (!controller.signal.aborted) fillDetails(store, preferred, "전체 메뉴를 불러오지 못했어요.");
  }
}

function matchesMenu(menu) {
  return Boolean(state.query) && normalize(menu.label).includes(state.query);
}

function recommend(store) {
  let best = null;
  for (const [key, [total, quantity, additions]] of Object.entries(store.combinations || {})) {
    const index = Number(key);
    if (!matchesMenu(store.menus[index])) continue;
    if (!best || total < best.total || (total === best.total && quantity < best.quantity)) {
      best = { index, total, quantity, additions, excess: total - store.minimum };
    }
  }
  return best;
}

function recommendationMenus(recommendation, store) {
  const remote = Boolean(recommendation.menus);
  const { index, additions } = recommendation;
  const lines = element("ul", "menu-preview");
  if (remote) {
    for (const item of recommendation.menus) {
      lines.append(menuRow({
        label: item.name, quantity: item.quantity, price: won(item.subtotal),
        unitPrice: item.quantity > 1 ? won(item.unit_price) : null,
      }, item.is_preferred));
    }
  } else {
    const quantities = new Map([[index, 1]]);
    for (const [extra, count] of additions) quantities.set(extra, (quantities.get(extra) ?? 0) + count);
    for (const [item, count] of quantities) {
      const { label, lowest } = store.menus[item];
      lines.append(menuRow({
        label, quantity: count, price: won(lowest * count),
        unitPrice: count > 1 ? won(lowest) : null,
      }, item === index));
    }
  }
  return lines;
}

function priceColumn(store, recommendation) {
  const minimumName = store.minimum !== null && !store.delivery ? "최소 주문 (기본값)" : "최소 주문";
  const prices = [[minimumName, store.minimum === null ? "정보 없음" : won(store.minimum), ""]];
  if (recommendation) {
    const total = recommendation.total_price ?? recommendation.total;
    const excess = recommendation.excess_price ?? recommendation.excess;
    prices.push(["합계", won(total), "total-price"], ["초과", excess ? `+${won(excess)}` : "0원", ""]);
    if (state.response?.people > 1) prices.push(["1인당 약", won(recommendation.per_person), ""]);
  }
  const totals = element("dl", recommendation ? "store-prices combo-totals" : "store-prices");
  for (const [label, value, style] of prices) {
    const metric = element("div", style);
    metric.append(element("dt", "", label), element("dd", "", value));
    totals.append(metric);
  }
  return totals;
}

const unavailableReasons = {
  minimum_unknown: "",
  budget: "예산 내 주문 조합 없음",
  name_match: "가게명 검색 결과",
  price_unknown: "확인된 메뉴 가격 없음",
  no_combination: "조건을 충족하는 주문 조합 없음",
};

function storeRow(store, recommendation, unavailable) {
  const article = element("article", "store-row");
  const heading = element("header", "store-heading");
  heading.append(element("p", "store-category", store.category), element("h3", "", store.name));
  if (store.address) heading.append(element("p", "address", store.address));
  const menu = element("div", "store-menu");
  if (recommendation) {
    menu.append(recommendationMenus(recommendation, store));
    const matched = new Set(recommendation.menus?.filter(item => item.is_preferred)
      .flatMap(item => item.matched_preferences));
    if (matched.size) menu.append(element("p", "menu-note", `조건 일치 · ${[...matched].join(", ")}`));
    if (recommendation.matched_choices?.length) {
      menu.append(element("p", "menu-note", `내 취향 · ${recommendation.matched_choices.join(", ")}`));
    }
  } else {
    const preview = element("ul", "menu-preview");
    const matchedMenus = store.menus.filter(matchesMenu);
    const displayedMenus = matchedMenus.length ? matchedMenus : store.menus;
    for (const menu of displayedMenus.slice(0, 2)) preview.append(menuRow(menu, matchesMenu(menu)));
    if (!displayedMenus.length) preview.append(element("li", "menu-note", "등록된 메뉴 없음"));
    menu.append(preview);
    if (unavailable?.matched_choices?.length) {
      menu.append(element("p", "menu-note", `내 취향 · ${unavailable.matched_choices.join(", ")}`));
    }
    const reason = unavailableReasons[unavailable?.status] ?? (store.minimum === null ? ""
      : matchedMenus.length ? unavailableReasons.price_unknown : unavailableReasons.name_match);
    if (state.query && reason) menu.append(element("p", "menu-note", reason));
  }

  const details = element("button", "store-details", "전체 메뉴");
  details.type = "button";
  details.setAttribute("aria-label", `${store.name} 전체 메뉴`);
  details.addEventListener("click", () => showDetails(store, recommendation));
  const links = element("div", "store-links");
  links.append(details);
  if (!staticOnly && (store.menus.length || recommendation)) links.append(delivery.orderButton(store, recommendation));
  const identity = element("div", "store-identity");
  identity.append(heading);
  if (!staticOnly) identity.append(delivery.storeActions(store, recommendation, !state.query));
  const checkout = element("div", "store-checkout");
  checkout.append(priceColumn(store, recommendation), links);
  article.append(identity, menu, checkout);
  return article;
}

function lowestPrice(store) {
  const matching = store.menus.filter(matchesMenu);
  if (matching.length) return Math.min(...matching.map(menu => menu.lowest ?? Infinity));
  return store.lowest ?? Math.min(...store.menus.map(menu => menu.lowest ?? Infinity));
}

function showResults() {
  const top = resultsSection.getBoundingClientRect().top;
  if (top < 0 || top > window.innerHeight / 2) resultsSection.scrollIntoView({ block: "start" });
  resultsTitle.focus({ preventScroll: true });
}

function pageButton(label, change, disabled) {
  const button = element("button", "details", label);
  button.type = "button";
  button.disabled = disabled;
  button.addEventListener("click", () => {
    if (state.listing) search(false, state.page + change);
    else {
      state.page += change;
      render();
    }
    showResults();
  });
  return button;
}

function renderCategories(orders) {
  const counts = new Map();
  for (const { restaurant } of orders) counts.set(restaurant.category, (counts.get(restaurant.category) ?? 0) + 1);
  resultCategories.hidden = counts.size < 2;
  if (resultCategories.hidden) {
    state.resultCategory = "";
    resultCategories.replaceChildren();
    return;
  }
  const categories = [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], "ko"));
  const buttons = [["", orders.length], ...categories].map(([name, count]) => {
    const button = element("button", "", `${name || "전체"} ${count}`);
    button.type = "button";
    button.setAttribute("aria-pressed", String(state.resultCategory === name));
    button.addEventListener("click", () => {
      state.resultCategory = name;
      state.page = 1;
      render();
      resultCategories.querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
    });
    return button;
  });
  resultCategories.replaceChildren(...buttons);
}

function render() {
  const response = state.response;
  const listing = state.listing;
  const home = response?.view === "feed";
  const recommendations = new Map(response?.results.map(choice => [choice.restaurant_id, choice]));
  const statuses = new Map(response?.unavailable.map(entry => [entry.restaurant.id, entry]));
  const matching = response ? [
    ...response.results.map(choice => choice.restaurant),
    ...response.unavailable.map(choice => choice.restaurant),
  ] : listing ? listing.restaurants : stores.filter(store => {
    if (regionField.value && store.region !== regionField.value) return false;
    if (categoryField.value && store.category !== categoryField.value) return false;
    return !state.query || normalize(store.name).includes(state.query) ||
      store.menus.some(matchesMenu);
  });
  if (home) {
    const score = store => recommendations.get(store.id)?.match_score ?? statuses.get(store.id)?.matched_choices.length ?? 0;
    matching.sort((a, b) => score(b) - score(a));
  }
  const withDelivery = matching.filter(store => store.delivery && store.minimum !== null);
  deliveryCount.textContent = `${amountFormat.format(listing?.verified_total ?? withDelivery.length)}곳`;
  renderCategories(home ? [] : response?.results ?? []);
  const available = deliveryFilter.checked ? withDelivery : matching;
  const filtered = state.resultCategory ? available.filter(store => store.category === state.resultCategory) : available;
  if (staticOnly && state.query) {
    for (const store of filtered) {
      const choice = recommend(store);
      if (choice) recommendations.set(store.id, choice);
    }
  }
  excessOption.disabled = excessOption.hidden = !state.query;
  totalOption.disabled = totalOption.hidden = staticOnly || !state.query;
  relevanceOption.disabled = relevanceOption.hidden = staticOnly || !state.query;
  const hasRecommendations = filtered.some(store => recommendations.has(store.id));
  comboNote.hidden = !hasRecommendations;
  resultsTitle.textContent = home ? [response.region, "내 취향 추천"].filter(Boolean).join(" ")
    : response ? [response.region, "검색 결과"].filter(Boolean).join(" ")
    : hasRecommendations ? "추천 가게" : "가게 목록";
  sortField.options[0].textContent = response ? ({
    total_price: response.results.length ? "주문 합계 낮은순 (자동)" : "메뉴 가격 낮은순 (자동)",
    minimum_order: "최소 주문순 (자동)",
  }[response.sort] ?? "추천순") : "등록순";

  const byName = (a, b) => a.name.localeCompare(b.name, "ko");
  if (!listing && sortField.value === "name") filtered.sort(byName);
  if (!listing && sortField.value === "price") filtered.sort((a, b) => lowestPrice(a) - lowestPrice(b) || byName(a, b));
  if (!listing && sortField.value === "minimum") filtered.sort((a, b) =>
    (a.minimum ?? Infinity) - (b.minimum ?? Infinity) || byName(a, b)
  );
  if (state.query && ["excess", "total", "relevance"].includes(sortField.value)) {
    filtered.sort((a, b) => {
      const first = recommendations.get(a.id);
      const second = recommendations.get(b.id);
      if (!first || !second) return Number(!first) - Number(!second) || byName(a, b);
      const firstTotal = first.total_price ?? first.total;
      const secondTotal = second.total_price ?? second.total;
      const excess = (first.excess_price ?? first.excess) - (second.excess_price ?? second.excess);
      const relevance = (second.relevance_score ?? 0) - (first.relevance_score ?? 0);
      if (sortField.value === "total") return firstTotal - secondTotal || excess || relevance || byName(a, b);
      if (sortField.value === "relevance") return relevance || excess || firstTotal - secondTotal || byName(a, b);
      return excess || relevance || firstTotal - secondTotal || byName(a, b);
    });
  }

  const resultCount = listing?.total ?? filtered.length;
  const start = listing ? 0 : (state.page - 1) * pageSize;
  const end = Math.min(start + pageSize, filtered.length);
  listHead.hidden = !filtered.length;
  const recommendedCount = filtered.filter(store => recommendations.has(store.id)).length;
  if (state.pending) {
    summary.textContent = state.query ? "검색 중" : "가게 불러오는 중";
  } else if (state.error) {
    summary.textContent = state.error;
  } else {
    const label = staticOnly ? "오프라인 자료 " : response?.selection_limited ? "추천 후보 중 " : "";
    summary.textContent = `${label}${amountFormat.format(resultCount)}곳`;
    if (state.query && recommendedCount !== filtered.length) {
      summary.textContent += ` · 주문 조합 ${recommendedCount}곳`;
    }
  }
  grid.replaceChildren(...filtered.slice(start, end).map(store =>
    storeRow(store, recommendations.get(store.id), statuses.get(store.id))));
  if (!filtered.length && !state.pending && !state.error) {
    const empty = element("p", "empty");
    const beforeVerifiedFilter = listing?.unfiltered_total ?? matching.length;
    if (deliveryFilter.checked && beforeVerifiedFilter && !withDelivery.length) {
      const showAll = element("button", "details", `가게 ${amountFormat.format(beforeVerifiedFilter)}곳 보기`);
      showAll.type = "button";
      showAll.addEventListener("click", () => deliveryFilter.click());
      empty.append(element("strong", "", "배달 최소 주문금액을 확인한 가게가 없어요."), showAll);
    } else {
      empty.append(element("strong", "", state.query ? "검색 결과 없음" : "표시할 가게 없음"),
        document.createTextNode(state.query ? "검색어나 지역을 바꿔 보세요." : "지역이나 음식 종류를 바꿔 보세요."));
    }
    grid.append(empty);
  }

  const pages = Math.ceil(resultCount / pageSize);
  pagination.replaceChildren();
  if (pages > 1) pagination.append(
    pageButton("이전", -1, state.page === 1),
    element("span", "", `${state.page} / ${pages}`),
    pageButton("다음", 1, state.page === pages)
  );
}

function searchFeedback(message = "") {
  feedback.hidden = !message;
  feedback.textContent = message;
}

function showAnalysis(response) {
  const keys = {
    preferred_categories: "종류", preferred_ingredients: "재료", preferred_flavors: "맛",
    preferred_cooking_methods: "조리", preferred_menus: "메뉴",
    excluded_ingredients: "제외 재료", excluded_flavors: "제외 맛", excluded_menus: "제외 메뉴",
    requirements: "요청",
  };
  const labels = Object.entries(keys).filter(([key]) => response.analysis[key]?.length)
    .map(([key, label]) => `${label} ${response.analysis[key].join(", ")}`);
  if (response.budget !== null) labels.push(`예산 ${won(response.budget)}`);
  if (response.people > 1 || response.per_person_budget !== null && response.per_person_budget !== undefined) {
    labels.push(`${response.people}명` + (response.per_person_budget != null ? ` · 1인 예산 ${won(response.per_person_budget)}` : ""));
  }
  if (response.sort === "total_price") labels.push(response.results.length ? "주문 합계 낮은순" : "메뉴 가격 낮은순");
  if (response.sort === "minimum_order") labels.push("최소 주문금액 낮은순");
  tasteAnalysis.textContent = labels.join(" · ");
  tasteAnalysis.hidden = !labels.length;
}

async function search(scroll = false, page = 1, keepResultCategory = false) {
  const selectedCategory = keepResultCategory ? state.resultCategory : "";
  state.pending?.abort();
  state.pending = null;
  state.response = null;
  state.listing = null;
  state.error = "";
  state.resultCategory = "";
  if (staticOnly && state.query && sortField.value === "default") sortField.value = "excess";
  if (!state.query && ["excess", "total", "relevance"].includes(sortField.value)) sortField.value = "default";
  state.page = page;
  tasteAnalysis.hidden = true;
  searchFeedback();
  const home = !state.query && Boolean(activeAccount?.choices || activeAccount?.preference || delivery.hasExclusions());
  if (staticOnly) {
    render();
    if (scroll && state.query) showResults();
    return;
  }

  const controller = new AbortController();
  state.pending = controller;
  render();
  if (scroll) showResults();
  try {
    const filters = { region: regionField.value, category: categoryField.value };
    if (!state.query && !home) {
      const params = new URLSearchParams({ ...filters, page, limit: pageSize, sort: sortField.value,
        verified: deliveryFilter.checked ? "1" : "0" });
      const listing = await api(`/api/restaurants?${params}`, { signal: controller.signal });
      if (!controller.signal.aborted) {
        state.listing = listing;
        state.page = listing.page;
      }
      return;
    }
    const feedFilters = { ...filters, verified: deliveryFilter.checked ? "1" : "0" };
    const result = home ? await api(`/api/feed?${new URLSearchParams(feedFilters)}`, {
      signal: controller.signal, cache: "no-store",
    }) : await api("/api/recommend", {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: controller.signal,
      body: JSON.stringify({
        query: state.rawQuery, ...filters, verified: deliveryFilter.checked,
        sort: { minimum: "minimum_order", excess: "excess_price", total: "total_price",
          relevance: "relevance" }[sortField.value],
      }),
    });
    if (controller.signal.aborted) return;
    state.response = result;
    if (selectedCategory && result.results.some(choice => choice.restaurant.category === selectedCategory)) {
      state.resultCategory = selectedCategory;
    }
    if (home) return;
    showAnalysis(result);
    const exclusion = ["excluded_ingredients", "excluded_flavors", "excluded_menus"]
      .some(key => result.analysis[key]?.length);
    if (exclusion) searchFeedback("제외 조건은 메뉴명과 분류를 기준으로 적용됩니다.");
  } catch (error) {
    if (controller.signal.aborted) return;
    state.error = error.status === 400 ? error.message : "가게 목록을 불러오지 못했어요. 잠시 후 다시 시도해 주세요.";
  } finally {
    if (!controller.signal.aborted) {
      state.pending = null;
      render();
    }
  }
}

document.querySelector("#search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  state.rawQuery = searchField.value.trim();
  state.query = normalize(state.rawQuery);
  search(true);
});
const groupExample = document.querySelector("#group-example");
groupExample.hidden = staticOnly;
for (const shortcut of document.querySelectorAll("[data-query]")) {
  shortcut.addEventListener("click", () => {
    searchField.value = shortcut.dataset.query;
    document.querySelector("#search-form").requestSubmit();
  });
}
searchField.addEventListener("input", () => {
  if (searchField.value.trim()) return;
  state.rawQuery = state.query = "";
  search();
});
regionField.addEventListener("change", () => {
  regionPicked = true;
  search();
});
categoryField.addEventListener("change", () => search());
for (const field of [deliveryFilter, sortField]) {
  field.addEventListener("change", () => {
    state.page = 1;
    if (!staticOnly && (field === deliveryFilter || state.query || !state.response)) search(false, 1, true);
    else render();
  });
}
dialog.addEventListener("click", (event) => {
  if (event.target === dialog) dialog.close();
});
dialog.addEventListener("close", () => detailRequest?.abort());

function applyAccount(account) {
  const previousRegion = regionField.value;
  const changedDefault = account && activeAccount?.username === account.username && activeAccount.region !== account.region;
  activeAccount = account;
  delivery.setAccount(account);
  if (!regionPicked || changedDefault) {
    regionField.value = account?.region || "";
    regionPicked = false;
  }
  if (!state.query || regionField.value !== previousRegion) search();
  else render();
}

const accounts = installAccounts([], applyAccount, api);
const delivery = installDelivery({
  accounts, api, element, won, render, minimumLabel,
  refreshFeed: () => { if (!state.query) search(); },
  enabled: !staticOnly,
});
function setFilters(regions, categories) {
  for (const [field, options] of [[regionField, regions], [categoryField, categories.sort((a, b) => a.localeCompare(b, "ko"))]]) {
    const value = field.value;
    field.replaceChildren(field.options[0], ...options.map(option => new Option(option, option)));
    if (options.includes(value)) field.value = value;
  }
  accounts.setRegions(regions);
}

async function loadCatalog() {
  summary.textContent = "가게 불러오는 중";
  if (!staticOnly) {
    try {
      const [regions, categories] = await Promise.all([api("/api/regions"), api("/api/categories")]);
      setFilters(regions.regions, categories.categories);
      search();
      accounts.load();
      return;
    } catch {
      staticOnly = true;
    }
  }
  groupExample.hidden = true;
  document.querySelector("#activity-nav").hidden = true;
  const script = document.createElement("script");
  script.src = "catalog.js?v=offline-minimum-2";
  script.onload = () => {
    stores = window.catalog.stores;
    setFilters(window.catalog.regions, [...new Set(stores.map(store => store.category))]);
    search();
  };
  script.onerror = () => { summary.textContent = "저장된 가게 목록을 불러오지 못했어요."; };
  document.head.append(script);
}

loadCatalog();
