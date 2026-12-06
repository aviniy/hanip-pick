"use strict";

let staticOnly = location.protocol === "file:";
let stores = [];
const searchForm = document.querySelector("#search-form");
const searchField = document.querySelector("#query");
const clearQuery = document.querySelector("#clear-query");
const budgetField = document.querySelector("#search-budget");
const districtControl = document.querySelector("#district-control");
const districtField = document.querySelector("#district");
const partyField = document.querySelector("#party-size");
const personBudgetField = document.querySelector("#person-budget");
const advancedFilters = document.querySelector("#advanced-filters");
const ingredientFields = [...document.querySelectorAll(".ingredient-options input")];
const budgetPresets = [...document.querySelectorAll("[data-budget]")];
const verifiedField = document.querySelector("#verified-only");
const filterPanel = document.querySelector("#filter-panel");
const filterToggle = document.querySelector("#toggle-filters");
const filterCount = document.querySelector("#filter-count");
const applyBudget = document.querySelector("#apply-budget");
const resetFilters = document.querySelector("#reset-filters");
const saveButton = document.querySelector("#save-search");
const pickButton = document.querySelector("#pick-store");
const resultsSection = document.querySelector("#results");
const menuDiscovery = document.querySelector("#menu-discovery");
const resultsTitle = document.querySelector("#results-title");
const summary = document.querySelector("#summary");
const aiSearchWait = document.querySelector("#ai-search-wait");
const searchWaitMessage = aiSearchWait.querySelector("p").textContent;
const searchWaitDelay = 220;
const feedback = document.querySelector("#search-feedback");
const tasteAnalysis = document.querySelector("#taste-analysis");
const comboNote = document.querySelector("#combo-note");
const grid = document.querySelector("#stores");
const categoryField = document.querySelector("#category");
const browseCategories = document.querySelector("#browse-categories");
const resultCategories = document.querySelector("#result-categories");
const sortField = document.querySelector("#sort");
const excessOption = sortField.querySelector('option[value="excess"]');
const totalOption = sortField.querySelector('option[value="total"]');
const relevanceOption = sortField.querySelector('option[value="relevance"]');
const regionField = document.querySelector("#region");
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
let catalogReady = false;
let districtRequest;
let completedSearch;
let pickCandidates = [];
let lastPick;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function normalize(value) {
  return value.normalize("NFKC").toLocaleLowerCase("ko").replace(/\s+/g, "");
}

function selectedBudget(field = budgetField) {
  return !staticOnly && field.value && field.validity.valid ? field.valueAsNumber : null;
}

function recommendationFilters() {
  return {
    budget: selectedBudget(),
    partySize: !staticOnly ? Number(partyField.value) || null : null,
    perPerson: selectedBudget(personBudgetField),
    excluded: staticOnly ? [] : ingredientFields.filter(field => field.checked).map(field => field.value).sort(),
  };
}

function searchSettings() {
  return { query: state.rawQuery, region: regionField.value, district: districtField.value,
    category: categoryField.value, verified: !staticOnly && verifiedField.checked, sort: sortField.value,
    ...recommendationFilters() };
}

function hasRecommendationFilters({ budget, partySize, perPerson, excluded }) {
  return Boolean(budget || partySize || perPerson || excluded.length);
}

function updateFilterControls() {
  const settings = searchSettings();
  const count = [settings.region, settings.district, settings.category, settings.budget, settings.partySize,
    settings.perPerson, settings.excluded.length, settings.verified].filter(Boolean).length;
  filterCount.hidden = !count;
  filterCount.textContent = String(count);
  resetFilters.hidden = !(count || budgetField.value || personBudgetField.value || sortField.value !== "default");
  applyBudget.hidden = state.query || !hasRecommendationFilters(settings);
  for (const preset of budgetPresets) preset.setAttribute("aria-pressed", String(Number(preset.dataset.budget) === settings.budget));
}

function readSearchField() {
  state.rawQuery = searchField.value.trim();
  state.query = normalize(state.rawQuery) || (hasRecommendationFilters(recommendationFilters()) ? "뭐먹지?" : "");
  clearQuery.hidden = !searchField.value;
}

function saveSearchAddress(push = false) {
  if (staticOnly || !catalogReady) return;
  const url = new URL(location.href);
  const filters = searchSettings();
  const values = { q: filters.query, region: filters.region, district: filters.district, category: filters.category,
    budget: state.query ? filters.budget : null, party: state.query ? filters.partySize : null,
    per: state.query ? filters.perPerson : null, without: state.query ? filters.excluded.join(",") : "",
    verified: filters.verified ? "1" : "",
    sort: sortField.value === "default" ? "" : sortField.value };
  for (const [name, value] of Object.entries(values)) {
    if (value) url.searchParams.set(name, value); else url.searchParams.delete(name);
  }
  if (url.href !== location.href) window.history[push ? "pushState" : "replaceState"](null, "", url);
}

function setSelect(field, value) {
  field.value = Array.from(field.options).some(option => option.value === value) ? value : field.options[0].value;
}

function readBudget(value) {
  const budget = Number(value);
  return Number.isInteger(budget) && budget > 0 && budget <= 1000000 ? String(budget) : "";
}

function restoreAdvanced({ partySize, perPerson, excluded = [] }) {
  setSelect(partyField, String(partySize || ""));
  personBudgetField.value = readBudget(perPerson);
  for (const field of ingredientFields) field.checked = excluded.includes(field.value);
  advancedFilters.open = Boolean(partyField.value || personBudgetField.value || excluded.some(Boolean));
}

async function loadDistricts(preferred = "") {
  districtRequest?.abort();
  districtField.replaceChildren(new Option("전체 시·군·구", ""));
  districtField.disabled = true;
  const region = regionField.value;
  districtControl.hidden = staticOnly || !region;
  if (districtControl.hidden) return true;

  const request = new AbortController();
  districtRequest = request;
  try {
    const { districts } = await api(`/api/districts?${new URLSearchParams({ region })}`, { signal: request.signal });
    if (request.signal.aborted || regionField.value !== region) return false;
    districtField.append(...districts.map(name => new Option(name, name)));
    districtField.disabled = !districts.length;
    districtControl.hidden = !districts.length;
    setSelect(districtField, preferred);
    return true;
  } catch {
    if (request.signal.aborted) return false;
    districtField.options[0].textContent = "시·군·구 불러오기 실패";
    return true;
  }
}

function restoreSearchAddress() {
  const params = new URLSearchParams(location.search);
  searchField.value = (params.get("q") || "").slice(0, 100);
  setSelect(regionField, params.get("region"));
  setSelect(categoryField, params.get("category"));
  setSelect(sortField, params.get("sort"));
  budgetField.value = readBudget(params.get("budget"));
  restoreAdvanced({ partySize: params.get("party"), perPerson: params.get("per"),
    excluded: (params.get("without") || "").split(",") });
  verifiedField.checked = params.get("verified") === "1";
  readSearchField();
  if (state.query || regionField.value || categoryField.value || verifiedField.checked) regionPicked = true;
  return loadDistricts(params.get("district"));
}

function menuRow(menu, matched = false) {
  const row = element("li", matched ? "menu-row matched" : "menu-row");
  const name = element("span", "menu-name", menu.label);
  if (menu.quantity > 1 || (menu.quantity === 1 && state.response?.people > 1)) {
    name.append(element("small", "menu-quantity", ` × ${menu.quantity}`));
  }
  row.append(name);
  if (menu.price) {
    const price = element("span", "menu-price", menu.price);
    if (menu.unitPrice) price.append(element("small", "unit-price", `개당 ${menu.unitPrice}`));
    row.append(price);
  }
  return row;
}

function minimumLabel(store) {
  if (!Number.isFinite(store.minimum)) return "최소 주문금액 정보 없음";
  return `배달 최소 주문 · ${won(store.minimum)}`;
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

function copyButton(label, content) {
  const button = element("button", "store-details copy-details", label);
  button.type = "button";
  button.setAttribute("aria-live", "polite");
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(content);
      button.textContent = "복사했어요";
    } catch {
      button.textContent = "클립보드 복사 실패";
    }
  });
  return button;
}

function fillDetails(store, preferred, menuError = "", recommendation = null) {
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
  info.append(element("p", "minimum", minimumLabel(store)));
  if (store.address) info.append(copyButton("주소 복사", store.address));
  if (!staticOnly && store.menus.length && !recommendation) info.append(delivery.orderButton(store));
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
  const menuCount = element("p", "quiet", "");
  menuCount.setAttribute("role", "status");
  function listMenus(query = "", pricedOnly = false) {
    const term = normalize(query);
    const items = store.menus.filter(item => (!term || normalize(item.label).includes(term)) &&
      (!pricedOnly || Number.isFinite(item.lowest)));
    menu.replaceChildren(...items.map(item => menuRow(item, preferred.has(item.menu_id) || matchesMenu(item))));
    if (!items.length) menu.append(element("li", "address", store.menus.length ? "조건에 맞는 메뉴가 없어요." : "가져온 메뉴 정보가 없습니다."));
    menuCount.textContent = `${items.length}개 메뉴`;
  }
  listMenus();
  const content = [info];
  if (recommendation?.menus?.length) {
    const combo = element("section", "detail-combination");
    const total = `주문 합계 ${won(recommendation.total_price)}`;
    const text = [store.name, ...recommendation.menus.map(line => `${line.name} × ${line.quantity} · ${won(line.unit_price * line.quantity)}`), total].join("\n");
    const actions = element("div", "detail-combination-actions");
    actions.append(copyButton("조합 복사", text));
    if (!staticOnly) actions.append(delivery.orderButton(store, recommendation));
    combo.append(element("h3", "", "추천 주문 조합"), recommendationMenus(recommendation, store),
      element("strong", "", total), actions);
    content.push(combo);
  }
  content.push(element("h3", "", store.delivery ? "배달 메뉴" : "등록된 메뉴"));
  if (store.menus.length && !menuError) {
    const tools = element("div", "detail-menu-tools");
    const query = element("input");
    query.type = "search";
    query.placeholder = "이 가게 메뉴에서 찾기";
    query.setAttribute("aria-label", "이 가게 메뉴에서 찾기");
    const priced = element("input");
    priced.type = "checkbox";
    const label = element("label");
    label.append(priced, document.createTextNode("가격이 있는 메뉴만"));
    query.addEventListener("input", () => listMenus(query.value, priced.checked));
    priced.addEventListener("change", () => listMenus(query.value, priced.checked));
    tools.append(query, label, menuCount);
    content.push(tools);
  }
  content.push(menu);
  dialogBody.replaceChildren(...content);
  if (menuError) dialogBody.append(element("p", "search-feedback", menuError));
}

let detailRequest;
async function showDetails(store, recommendation) {
  const preferred = new Set(recommendation?.menus?.filter(menu => menu.is_preferred).map(menu => menu.menu_id));
  detailRequest?.abort();
  const controller = new AbortController();
  detailRequest = controller;
  fillDetails(store, preferred, staticOnly ? "" : "전체 메뉴를 불러오는 중이에요.", recommendation);
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  if (staticOnly) return;
  try {
    const { restaurant } = await api(`/api/restaurants/${encodeURIComponent(store.id)}`, { signal: controller.signal });
    if (!controller.signal.aborted) fillDetails(restaurant, preferred, "", recommendation);
  } catch {
    if (!controller.signal.aborted) fillDetails(store, preferred, "전체 메뉴를 불러오지 못했어요.", recommendation);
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

function priceColumn(recommendation) {
  const total = recommendation.total_price ?? recommendation.total;
  const prices = [["주문 합계", won(total), "total-price"]];
  if (state.response?.people > 1 && Number.isFinite(recommendation.per_person)) {
    const label = total % state.response.people === 0 ? "1인당" : "1인당 약";
    prices.push([label, won(recommendation.per_person), ""]);
  }
  const totals = element("dl", "store-prices");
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
  const name = element("h3");
  const openMenu = element("button", "store-name", store.name);
  openMenu.type = "button";
  openMenu.addEventListener("click", () => showDetails(store, recommendation));
  name.append(openMenu);
  heading.append(name);
  const address = store.address || store.region;
  const location = element("p", "store-location");
  if (store.category) location.append(element("span", "store-category", store.category));
  if (address) {
    const street = element("span", "address", address);
    street.title = address;
    location.append(street);
  }
  if (location.childElementCount) heading.append(location);
  heading.append(element("p", "store-minimum", Number.isFinite(store.minimum)
    ? `최소주문 ${won(store.minimum)}` : "최소주문 정보 없음"));
  const menu = element("div", "store-menu");
  if (recommendation) {
    menu.append(recommendationMenus(recommendation, store));
    const matched = new Set(recommendation.menus?.filter(item => item.is_preferred)
      .flatMap(item => item.matched_preferences));
    if (matched.size && state.response?.ai_status !== "applied") {
      menu.append(element("p", "menu-note", `조건 일치 · ${[...matched].join(", ")}`));
    }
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

  const details = element("button", "store-details menu-details", "전체 메뉴");
  details.type = "button";
  details.setAttribute("aria-label", `${store.name} 전체 메뉴`);
  details.addEventListener("click", () => showDetails(store, recommendation));
  const links = element("div", "store-links");
  if (!staticOnly) {
    links.append(comparison.button(store, recommendation, {
      query: state.rawQuery || (state.query ? "메뉴 추천" : ""),
      people: state.response?.people ?? 1,
      budget: state.response?.budget,
      status: unavailableReasons[unavailable?.status],
    }));
  }
  links.append(details);
  if (!staticOnly && (store.menus.length || recommendation)) {
    const order = delivery.orderButton(store, recommendation);
    if (!recommendation) order.textContent = "주문하기";
    links.append(order);
  }
  const identity = element("div", "store-identity");
  identity.append(heading);
  if (!staticOnly) identity.append(delivery.storeActions(store, recommendation, !state.query));
  const checkout = element("div", "store-checkout");
  if (recommendation) checkout.append(priceColumn(recommendation));
  checkout.append(links);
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

function setupBrowseCategories(categories) {
  const common = ["한식", "중식", "일식", "분식", "치킨", "카페·디저트"].filter(name => categories.includes(name));
  browseCategories.replaceChildren(...["", ...common].map(name => {
    const button = element("button", "", name || "전체");
    button.type = "button";
    button.dataset.category = name;
    button.addEventListener("click", () => {
      if (categoryField.value === name) return;
      categoryField.value = name;
      saveSearchAddress();
      search();
    });
    return button;
  }));
}

function render() {
  const response = state.response;
  const listing = state.listing;
  const home = response?.view === "feed";
  menuDiscovery.hidden = Boolean(state.query);
  markSelectedMenu(state.rawQuery.trim());
  const withinBudget = Boolean(state.query && response?.budget != null);
  const recommendations = new Map(response?.results.map(choice => [choice.restaurant_id, choice]));
  const statuses = new Map(response?.unavailable.map(entry => [entry.restaurant.id, entry]));
  const matching = response ? [
    ...response.results.map(choice => choice.restaurant),
    ...(withinBudget ? [] : response.unavailable.map(choice => choice.restaurant)),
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
  renderCategories(home ? [] : response?.results ?? []);
  browseCategories.hidden = Boolean(state.query || home || browseCategories.childElementCount < 2);
  for (const button of browseCategories.children) {
    button.setAttribute("aria-pressed", String(button.dataset.category === categoryField.value));
  }
  const filtered = state.resultCategory ? matching.filter(store => store.category === state.resultCategory) : matching;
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
  const area = (response ? [response.region, response.district] : [regionField.value, districtField.value]).filter(Boolean).join(" ");
  resultsTitle.textContent = home ? [area, "내 취향 추천"].filter(Boolean).join(" ")
    : state.query ? [area, withinBudget && response.people > 1 ? `${response.people}인 주문 조합` : "검색 결과"].filter(Boolean).join(" ")
    : `${area || "전국"} 가게`;
  sortField.options[0].textContent = response ? ({
    total_price: response.results.length ? "주문 합계 낮은순 (자동)" : "메뉴 가격 낮은순 (자동)",
    minimum_order: "최소 주문순 (자동)",
  }[response.sort] ?? (response.people > 1 && response.budget != null ? "예산 맞춤 추천순" : "추천순")) : "등록순";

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
  updateFilterControls();
  const aiSearching = Boolean(state.pending && state.query);
  if (!aiSearching) aiSearchWait.hidden = true;
  grid.inert = aiSearching;
  summary.classList.toggle("sr-only", aiSearching);
  grid.setAttribute("aria-busy", String(Boolean(state.pending)));
  const recommendedCount = filtered.filter(store => recommendations.has(store.id)).length;
  pickCandidates = response ? filtered.filter(store => recommendations.has(store.id)).slice(0, 12)
    .map(store => ({ store, recommendation: recommendations.get(store.id) })) : [];
  pickButton.hidden = !pickCandidates.length || Boolean(state.pending);
  saveButton.hidden = !completedSearch || !response || Boolean(state.pending);
  if (!saveButton.hidden) {
    const saved = searchHistory.isSaved(completedSearch);
    saveButton.setAttribute("aria-pressed", String(saved));
    saveButton.textContent = saved ? "저장됨" : "조건 저장";
  }
  if (state.pending) {
    if (!aiSearching) summary.textContent = "가게 불러오는 중";
    else if (aiSearchWait.hidden) summary.textContent = "";
  } else if (state.error) {
    summary.textContent = state.error;
  } else {
    const label = staticOnly ? "오프라인 자료 " : response?.selection_limited ? "추천 " : "";
    summary.textContent = `${label}${amountFormat.format(resultCount)}곳`;
    if (state.query && recommendedCount !== filtered.length) {
      summary.textContent += ` · 주문 조합 ${recommendedCount}곳`;
    }
  }
  if (aiSearching) {
    pagination.replaceChildren();
    return;
  }
  if (state.pending) {
    const placeholders = Array.from({ length: 3 }, () => {
      const card = element("div", "store-row skeleton");
      card.setAttribute("aria-hidden", "true");
      for (let index = 0; index < 3; index += 1) card.append(element("span"));
      return card;
    });
    grid.replaceChildren(...placeholders);
  } else if (state.error) {
    const error = element("div", "empty");
    const retry = element("button", "store-details", "다시 시도");
    retry.type = "button";
    retry.addEventListener("click", () => search(true, state.page));
    error.append(element("strong", "", state.error), retry);
    grid.replaceChildren(error);
  } else if (!filtered.length) {
    const empty = element("div", "empty");
    const title = withinBudget ? "예산 안에서 가능한 주문 조합이 없어요" : (state.query ? "검색 결과 없음" : "표시할 가게 없음");
    const hint = withinBudget ? "예산을 늘리거나 지역을 바꿔 보세요."
      : (state.query ? "검색어나 지역을 바꿔 보세요." : "지역이나 음식 종류를 바꿔 보세요.");
    empty.append(element("strong", "", title), document.createTextNode(hint));
    grid.replaceChildren(empty);
  } else {
    const columns = element("div", "store-columns");
    columns.setAttribute("aria-hidden", "true");
    for (const title of ["가게", "메뉴와 가격", "주문"]) columns.append(element("span", "", title));
    grid.replaceChildren(columns, ...filtered.slice(start, end).map(store =>
      storeRow(store, recommendations.get(store.id), statuses.get(store.id))));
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
    preferred_cooking_methods: "조리",
    ...(response.ai_status === "applied" ? {} : { preferred_menus: "메뉴" }),
    excluded_ingredients: "제외 재료", excluded_flavors: "제외 맛", excluded_menus: "제외 메뉴",
    requirements: "요청",
  };
  const labels = Object.entries(keys).filter(([key]) => response.analysis[key]?.length)
    .map(([key, label]) => `${label} ${response.analysis[key].join(", ")}`);
  const parts = [];
  if (response.budget != null) parts.push(element("strong", "", `총예산 ${won(response.budget)}`));
  if (response.people > 1 && response.budget == null) labels.unshift(`${response.people}명`);
  if (response.per_person_budget != null) labels.unshift(`1인 예산 ${won(response.per_person_budget)}`);
  if (labels.length) parts.push(element("span", "", labels.join(" · ")));
  tasteAnalysis.replaceChildren(...parts);
  tasteAnalysis.hidden = !parts.length;
}

async function search(scroll = false, page = 1, keepResultCategory = false) {
  const selectedCategory = keepResultCategory ? state.resultCategory : "";
  state.pending?.abort();
  state.pending = null;
  state.response = null;
  state.listing = null;
  completedSearch = null;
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
  const waitTimer = state.query ? setTimeout(() => {
    if (state.pending !== controller) return;
    grid.replaceChildren();
    aiSearchWait.hidden = false;
    summary.textContent = searchWaitMessage;
  }, searchWaitDelay) : null;
  render();
  if (scroll) showResults();
  try {
    const settings = searchSettings();
    const { region, district, category, verified } = settings;
    const filters = { region, district, category };
    const listingFilters = { ...filters, verified: Number(verified) };
    if (!state.query && !home) {
      const params = new URLSearchParams({ ...listingFilters, page, limit: pageSize, sort: sortField.value });
      const listing = await api(`/api/restaurants?${params}`, { signal: controller.signal });
      if (!controller.signal.aborted) {
        state.listing = listing;
        state.page = listing.page;
      }
      return;
    }
    const result = home ? await api(`/api/feed?${new URLSearchParams(listingFilters)}`, {
      signal: controller.signal, cache: "no-store",
    }) : await api("/api/recommend", {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: controller.signal,
      body: JSON.stringify({
        query: settings.query || "뭐 먹지?", ...filters, budget: settings.budget, verified,
        party_size: settings.partySize, per_person_budget: settings.perPerson, excluded_ingredients: settings.excluded,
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
    completedSearch = settings;
    showAnalysis(result);
    const exclusion = ["excluded_ingredients", "excluded_flavors", "excluded_menus"]
      .some(key => result.analysis[key]?.length);
    const messages = [];
    if (result.ai_status === "unavailable") messages.push("로컬 AI에 연결할 수 없어 기본 검색 결과를 표시합니다.");
    if (exclusion) messages.push("제외 조건은 메뉴명과 분류를 기준으로 적용됩니다.");
    searchFeedback(messages.join(" "));
  } catch (error) {
    if (controller.signal.aborted) return;
    state.error = error.status === 400 ? error.message : "가게 목록을 불러오지 못했어요. 잠시 후 다시 시도해 주세요.";
  } finally {
    clearTimeout(waitTimer);
    if (!controller.signal.aborted) {
      state.pending = null;
      render();
    }
  }
}

searchForm.addEventListener("submit", (event) => {
  event.preventDefault();
  readSearchField();
  if (state.query) searchHistory.remember(searchSettings());
  saveSearchAddress(true);
  search(true);
});
for (const shortcut of document.querySelectorAll("[data-query]")) {
  shortcut.addEventListener("click", () => {
    searchField.value = shortcut.dataset.query;
    searchForm.requestSubmit();
  });
}
searchField.addEventListener("input", () => {
  clearQuery.hidden = !searchField.value;
  if (searchField.value.trim() || !state.rawQuery) return;
  readSearchField();
  saveSearchAddress();
  search();
});
clearQuery.addEventListener("click", () => {
  searchField.value = "";
  readSearchField();
  saveSearchAddress();
  searchField.focus();
  search();
});
regionField.addEventListener("change", () => {
  regionPicked = true;
  loadDistricts();
  saveSearchAddress();
  search();
});
for (const field of [categoryField, districtField, verifiedField]) field.addEventListener("change", () => {
  saveSearchAddress();
  search();
});
applyBudget.addEventListener("click", () => searchForm.requestSubmit());
filterToggle.addEventListener("click", () => {
  filterPanel.hidden = !filterPanel.hidden;
  filterToggle.setAttribute("aria-expanded", String(!filterPanel.hidden));
});
function updateRecommendationFilters() {
  if (![budgetField, personBudgetField].every(field => field.reportValidity())) return;
  if (!state.query) {
    updateFilterControls();
    return;
  }
  if (!state.rawQuery && !hasRecommendationFilters(recommendationFilters())) state.query = "";
  saveSearchAddress();
  search();
}
for (const field of [budgetField, personBudgetField]) field.addEventListener("input", updateFilterControls);
for (const field of [budgetField, personBudgetField, partyField, ...ingredientFields]) {
  field.addEventListener("change", updateRecommendationFilters);
}
for (const preset of budgetPresets) preset.addEventListener("click", () => {
  budgetField.value = budgetField.value === preset.dataset.budget ? "" : preset.dataset.budget;
  updateRecommendationFilters();
});
sortField.addEventListener("change", () => {
  state.page = 1;
  saveSearchAddress();
  if (!staticOnly && (state.query || !state.response)) search(false, 1, true);
  else render();
});
resetFilters.addEventListener("click", () => {
  regionPicked = true;
  regionField.value = categoryField.value = budgetField.value = "";
  loadDistricts();
  restoreAdvanced({});
  verifiedField.checked = false;
  sortField.value = "default";
  state.query = normalize(state.rawQuery);
  saveSearchAddress();
  regionField.focus();
  search();
});
window.addEventListener("popstate", async () => {
  if (!catalogReady || staticOnly) return;
  regionPicked = true;
  if (await restoreSearchAddress()) search();
});
saveButton.addEventListener("click", () => {
  if (!completedSearch) return;
  searchHistory.toggleSaved(completedSearch);
});
pickButton.addEventListener("click", () => {
  const alternatives = pickCandidates.filter(({ store }) => store.id !== lastPick);
  const options = alternatives.length ? alternatives : pickCandidates;
  if (!options.length) return;
  const { store, recommendation } = options[Math.floor(Math.random() * options.length)];
  lastPick = store.id;
  showDetails(store, recommendation);
});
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
  if (regionField.value !== previousRegion) loadDistricts();
  if (!state.query || regionField.value !== previousRegion) search();
  else render();
}

const accounts = installAccounts([], applyAccount, api);
const delivery = installDelivery({
  accounts, api, element, won, render, minimumLabel,
  refreshFeed: () => { if (!state.query) search(); },
  enabled: !staticOnly,
});
const comparison = installComparison({ element, won, showDetails, focusResults: showResults, copyButton });
const searchHistory = installSearchHistory({
  element, won, focusSearch: () => searchField.focus(),
  onSavedChange: () => render(),
  restore: async (entry) => {
    searchField.value = entry.query;
    regionPicked = true;
    setSelect(regionField, entry.region);
    setSelect(categoryField, entry.category);
    setSelect(sortField, entry.sort);
    budgetField.value = entry.budget ?? "";
    verifiedField.checked = entry.verified;
    restoreAdvanced(entry);
    if (await loadDistricts(entry.district)) searchForm.requestSubmit();
  },
});

function setFilters(regions, categories) {
  for (const [field, options] of [[regionField, regions], [categoryField, categories.sort((a, b) => a.localeCompare(b, "ko"))]]) {
    const value = field.value;
    field.replaceChildren(field.options[0], ...options.map(option => new Option(option, option)));
    if (options.includes(value)) field.value = value;
  }
  setupBrowseCategories(categories);
  accounts.setRegions(regions);
}

async function loadCatalog() {
  summary.textContent = "가게 불러오는 중";
  if (!staticOnly) {
    try {
      const [regions, categories] = await Promise.all([api("/api/regions"), api("/api/categories")]);
      setFilters(regions.regions, categories.categories);
      catalogReady = true;
      comparison.enableNavigation();
      if (await restoreSearchAddress()) search();
      accounts.load();
      return;
    } catch {
      staticOnly = true;
    }
  }
  for (const control of document.querySelectorAll("[data-online-query], #budget-control, #verified-control, #advanced-filters")) {
    control.hidden = true;
  }
  budgetField.disabled = true;
  personBudgetField.disabled = true;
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
