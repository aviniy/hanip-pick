"use strict";

function installDelivery({ accounts, api, element, won, render, minimumLabel, refreshFeed, enabled }) {
  const id = name => document.getElementById(name);
  const dialog = id("delivery-dialog");
  const body = id("delivery-body");
  const footer = id("delivery-footer");
  const addressDialog = id("address-dialog");
  const blank = () => ({ favorites: [], address: "", orders: [], passes: [], repeat: { enabled: true, dishes: [] } });
  let library = blank();
  let user = "", epoch = 0, view = "", version = 0, loaded = false, loading = null;
  let cart = null, midnight = null;
  let afterLogin = null;
  let clockOffset = 0;
  const korea = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" });
  const orderDate = new Intl.DateTimeFormat("ko-KR", {
    timeZone: "Asia/Seoul", month: "long", day: "numeric", hour: "numeric", minute: "2-digit",
  });
  const inFlight = new Set();

  function orderSummary(order) {
    const [first, ...rest] = order.lines;
    const extra = rest.length ? ` 외 ${rest.length}종` : "";
    return `${orderDate.format(order.created_at)} · ${order.store_name} · ${first.name} × ${first.quantity}${extra}`;
  }

  function hasExclusions() {
    return library.passes.length > 0 || (library.repeat.enabled && library.repeat.dishes.length > 0);
  }

  function button(text, className, action) {
    const node = element("button", className, text);
    node.type = "button";
    node.addEventListener("click", action);
    return node;
  }

  function message(area, text = "") {
    area.textContent = text;
    area.hidden = !text;
  }

  function errorText(error) {
    return error.status ? error.message : "연결을 확인하고 다시 시도해 주세요.";
  }

  function controls() {
    id("address-button").textContent = library.address ? "배달 주소 변경" : "배달 주소 설정";
    id("favorites-button").textContent = library.favorites.length ? `찜한 매장 ${library.favorites.length}` : "찜한 매장";
    id("order-preferences").hidden = !user || !loaded;
    id("repeat-toggle").checked = library.repeat.enabled;
    id("repeat-toggle").disabled = inFlight.has("repeat");
    id("repeat-list").textContent = `제외 목록 (${library.repeat.dishes.length})`;
    const latest = library.orders[0];
    message(id("recent-order"), latest ? "최근 주문  " + orderSummary(latest) : "");
    const passes = id("passes");
    passes.hidden = !library.passes.length;
    passes.replaceChildren();
    if (library.passes.length) {
      passes.append(element("span", "", "오늘 패스"));
      for (const dish of library.passes) {
        const restore = button(dish + " ×", "pass-chip", () => changePass({ restore: dish }, restore));
        restore.setAttribute("aria-label", dish + " 다시 추천받기");
        passes.append(restore);
      }
    }
  }

  async function load() {
    if (loaded) return;
    if (loading) return loading;
    const owner = epoch;
    loading = api("/api/account/library", { cache: "no-store" }).then(data => {
      if (epoch !== owner) return;
      library = data;
      clockOffset = data.server_time - Date.now();
      loaded = true;
      controls();
      render();
      if (hasExclusions()) refreshFeed();
    }).finally(() => { if (epoch === owner) loading = null; });
    return loading;
  }

  function checkDay() {
    if (!user || !loaded || korea.format(new Date(Date.now() + clockOffset)) === library.day) return;
    loaded = false;
    library.passes = [];
    controls();
    refreshFeed();
    load().catch(e => message(id("account-notice"), errorText(e)));
  }

  function setAccount(account) {
    const next = account?.username ?? "";
    if (user === next) return;
    epoch++;
    user = next;
    library = blank();
    loaded = false;
    loading = null;
    inFlight.clear();
    clearInterval(midnight);
    dialog.close();
    addressDialog.close();
    id("address-form").reset();
    body.replaceChildren();
    footer.replaceChildren();
    cart = null;
    controls();
    if (user) {
      const resume = afterLogin, owner = epoch;
      afterLogin = null;
      load().then(() => {
        if (resume && epoch === owner) return member(resume);
      }).catch(e => { if (epoch === owner) message(id("account-notice"), errorText(e)); });
      midnight = setInterval(checkDay, 1000);
    }
  }

  async function member(action) {
    if (!user) { afterLogin = action; accounts.openLogin(); return; }
    const owner = epoch;
    try {
      await load();
      if (owner === epoch) await action();
    } catch (error) {
      if (epoch === owner) message(dialog.open ? id("delivery-message") : id("account-notice"), errorText(error));
    }
  }

  function show(kind, title) {
    view = kind;
    version++;
    id("delivery-title").textContent = title;
    message(id("delivery-message"));
    body.replaceChildren();
    footer.replaceChildren();
    footer.hidden = true;
    if (!dialog.open) dialog.showModal();
    dialog.scrollTop = 0;
  }

  dialog.addEventListener("close", () => {
    if (dialog.open) return;
    version++;
    view = "";
  });

  function favoriteButton(store) {
    const saved = library.favorites.includes(store.id);
    const node = button(saved ? "♥ 찜" : "♡ 찜", "favorite-button", () => member(async () => {
      if (inFlight.has(store.id)) return;
      const owner = epoch;
      inFlight.add(store.id);
      node.disabled = true;
      try {
        const next = !saved;
        await accounts.write("favorite", { store_id: store.id, saved: next });
        if (epoch !== owner) return;
        library.favorites = library.favorites.filter(key => key !== store.id);
        if (next) library.favorites.push(store.id);
        controls();
        render();
        if (view === "favorites") await favorites();
      } finally {
        if (owner === epoch) inFlight.delete(store.id);
        node.disabled = false;
      }
    }));
    node.setAttribute("aria-label", store.name + " 찜");
    node.setAttribute("aria-pressed", String(saved));
    return node;
  }

  function changePass(values, trigger) {
    return member(async () => {
      trigger.disabled = true;
      const owner = epoch;
      try {
        const data = await accounts.write("pass", values);
        if (owner !== epoch) return;
        library.passes = data.passes;
        library.day = data.day;
        controls();
        refreshFeed();
      } finally { trigger.disabled = false; }
    });
  }

  function storeActions(store, recommendation, home) {
    const actions = element("div", "store-actions");
    actions.append(favoriteButton(store));
    const main = recommendation?.menus?.find(m => m.is_preferred) ?? store.menus[0];
    if (user && home && main?.menu_id) {
      const pass = button("오늘은 패스", "text-action", () => changePass({ store_id: store.id, menu_id: main.menu_id }, pass));
      pass.title = (main.name ?? main.label) + " 오늘 추천에서 제외";
      pass.setAttribute("aria-label", pass.title);
      actions.append(pass);
    }
    return actions;
  }

  function orderButton(store, recommendation) {
    return button(recommendation ? "조합 주문" : "배달", "order-action", () => member(() => checkout(store, recommendation)));
  }

  async function favorites() {
    show("favorites", "찜한 매장");
    const current = version;
    const ids = library.favorites;
    if (!ids.length) {
      body.append(element("p", "quiet", "가게 옆의 ♡ 찜을 누르면 여기에 모여요."));
      return;
    }
    body.append(element("p", "quiet", "찜한 매장 불러오는 중…"));
    const saved = [];
    for (let start = 0; start < ids.length; start += 25) {
      const params = new URLSearchParams(ids.slice(start, start + 25).map(key => ["id", key]));
      const page = await api(`/api/restaurants?${params}`);
      if (version !== current || !dialog.open) return;
      saved.push(...page.restaurants);
    }
    body.replaceChildren();
    if (!saved.length) body.append(element("p", "quiet", "현재 목록에서 찜한 매장을 찾을 수 없어요."));
    for (const s of saved) {
      const row = element("section", "saved-row");
      row.append(element("h3", "", s.name), element("p", "quiet", s.address), favoriteButton(s),
        button("메뉴 보기 · 배달", "text-action", () => member(() => checkout(s))));
      body.append(row);
    }
  }

  function repeatList() {
    show("repeat", "추천 제외 목록");
    body.append(element("p", "quiet", library.repeat.enabled ? "주문한 메뉴는 다음 추천에서 빠져요." : "자동 제외가 꺼져 있어요."));
    if (!library.repeat.dishes.length) body.append(element("p", "empty", "제외한 메뉴가 없어요."));
    for (const dish of library.repeat.dishes) {
      const row = element("div", "excluded-dish");
      const restore = button("해제", "account-button", () => editRepeat({ restore: dish }));
      restore.setAttribute("aria-label", dish + " 추천 제외 해제");
      row.append(element("span", "", dish), restore);
      body.append(row);
    }
  }

  function editRepeat(values) {
    return member(async () => {
      if (inFlight.has("repeat")) return;
      const owner = epoch;
      inFlight.add("repeat");
      id("repeat-toggle").disabled = true;
      try {
        const result = await accounts.write("repeat-filter", values);
        if (owner !== epoch) return;
        library.repeat = result.repeat;
        if (view === "repeat") repeatList();
        refreshFeed();
      } finally {
        if (owner === epoch) { inFlight.delete("repeat"); controls(); }
      }
    });
  }

  function editAddress() {
    id("demo-address").value = library.address;
    message(id("address-error"));
    addressDialog.showModal();
    id("demo-address").focus();
  }
  id("sample-address").onclick = () => { id("demo-address").value = "한입시 시연로 12, 101호"; };
  id("address-form").onsubmit = async e => {
    e.preventDefault();
    const owner = epoch;
    const submit = e.currentTarget.querySelector('[type="submit"]');
    submit.disabled = true;
    try {
      const result = await accounts.write("address", { address: id("demo-address").value.trim() });
      if (epoch !== owner) return;
      library.address = result.address;
      controls();
      addressDialog.close();
      if (view === "checkout" && cart) { cart.token = null; cartFooter(); }
    } catch (error) {
      if (owner === epoch) message(id("address-error"), errorText(error));
    } finally { submit.disabled = false; }
  };

  async function checkout(store, recommendation) {
    show("checkout", store.name);
    const current = version;
    cart = null;
    body.append(element("p", "quiet", "메뉴 불러오는 중…"));
    const { restaurant } = await api("/api/restaurants/" + encodeURIComponent(store.id));
    if (version !== current || !dialog.open) return;
    const menus = restaurant.menus.filter(m => m.orderable);
    const quantities = {};
    const byId = new Map(menus.map(m => [m.menu_id, m]));
    for (const m of recommendation?.menus ?? []) {
      if (byId.has(m.menu_id)) quantities[m.menu_id] = m.quantity;
    }
    body.replaceChildren();
    body.append(element("p", "quiet", minimumLabel(restaurant)));
    if (!menus.length) { body.append(element("p", "quiet", "가격이 확정된 주문 가능 메뉴가 없어요.")); return; }
    const basket = element("section", "basket-items");
    basket.setAttribute("aria-label", "담은 메뉴 수정");
    const picker = element("details", "menu-picker");
    picker.open = !Object.keys(quantities).length;
    picker.append(element("summary", "", "메뉴 추가"));
    cart = { store: restaurant, byId, quantities, basket, picker, token: null, pending: false };
    const list = element("div", "order-menus");
    for (const m of menus) {
      const row = element("div", "picker-row");
      const name = element("div", "");
      name.append(element("span", "", m.label), element("small", "quiet", won(m.lowest)));
      const add = button("담기", "account-button", () => setQuantity(m.menu_id, (quantities[m.menu_id] ?? 0) + 1));
      add.setAttribute("aria-label", m.label + " 담기");
      row.append(name, add);
      list.append(row);
    }
    picker.append(list);
    body.append(basket, picker);
    renderBasket();
    cartFooter();
  }

  function setQuantity(key, next, focusAction) {
    if (cart.pending) return;
    if (next > 20 || (next && !cart.quantities[key] && Object.keys(cart.quantities).length === 40)) {
      message(id("delivery-message"), "한 주문에 40종류까지, 메뉴당 20개까지 담을 수 있어요.");
      return;
    }
    if (next > 0) cart.quantities[key] = next;
    else delete cart.quantities[key];
    cart.token = null;
    message(id("delivery-message"));
    renderBasket(key, focusAction);
    cartFooter();
  }

  function renderBasket(focusKey, focusAction) {
    const { quantities, basket, byId, picker } = cart;
    const entries = Object.entries(quantities);
    const heading = element("h3", "", `담은 메뉴 ${entries.reduce((n, [,q]) => n + q, 0)}개`);
    heading.tabIndex = -1;
    basket.replaceChildren(heading);
    let focus;
    for (const [key, q] of entries) {
      const m = byId.get(key);
      const row = element("div", "basket-row");
      const label = element("div", "");
      label.append(element("strong", "", m.label), element("small", "quiet", won(m.lowest * q)));
      const minus = button("−", "step", () => setQuantity(key, q - 1, "minus"));
      const plus = button("+", "step", () => setQuantity(key, q + 1, "plus"));
      const remove = button("빼기", "remove-item", () => setQuantity(key, 0, "remove"));
      minus.setAttribute("aria-label", m.label + " 수량 줄이기");
      plus.setAttribute("aria-label", m.label + " 수량 늘리기");
      plus.disabled = q >= 20;
      remove.setAttribute("aria-label", m.label + " 전부 빼기");
      row.append(label, minus, element("output", "", String(q)), plus, remove);
      basket.append(row);
      if (key === focusKey) focus = focusAction === "plus" && !plus.disabled ? plus : minus;
    }
    if (!entries.length) {
      basket.append(element("p", "quiet", "아래에서 메뉴를 담아 주세요."));
      picker.open = true;
    }
    if (focusAction) (focus ?? basket.querySelector("button") ?? picker.querySelector("summary")).focus({ preventScroll: true });
  }

  function cartFooter() {
    const { store, byId, quantities, pending } = cart;
    const total = Object.entries(quantities).reduce((sum, [key, q]) => sum + byId.get(key).lowest * q, 0);
    const left = Math.max(0, (store.minimum ?? 0) - total);
    const address = button(library.address || "배달 주소 설정", "address-link", editAddress);
    address.disabled = pending;
    const label = library.address ? `${won(total)} 배달하기` : "배달 주소 설정";
    const submit = button(pending ? "주문 중…" : label, "account-submit", () => library.address ? placeOrder() : editAddress());
    submit.disabled = pending || !total || left > 0;
    const tools = element("div", "cart-tools");
    tools.append(address);
    if (total) {
      const edit = button("담은 메뉴 수정", "text-action", () => {
        cart.basket.scrollIntoView({ block: "start" });
        cart.basket.querySelector("h3").focus({ preventScroll: true });
      });
      tools.append(edit);
    }
    footer.replaceChildren(tools);
    if (left) footer.append(element("p", "quiet", `최소 주문까지 ${won(left)} 남았어요.`));
    footer.append(submit, element("p", "quiet", "결제·배송 없이 이 기기의 주문 내역에 기록됩니다."));
    footer.hidden = false;
  }

  async function placeOrder() {
    const draft = cart;
    if (draft.pending) return;
    const owner = epoch, current = version;
    draft.pending = true;
    draft.token ??= crypto.randomUUID().replaceAll("-", "");
    cartFooter();
    try {
      const { order, repeat } = await accounts.write("orders", { order_id: draft.token, store_id: draft.store.id,
        address: library.address, quantities: draft.quantities }, "POST");
      if (epoch !== owner) return;
      library.orders = [order, ...library.orders.filter(o => o.order_id !== order.order_id)].slice(0, 20);
      library.repeat = repeat;
      controls();
      refreshFeed();
      if (current === version) {
        show("complete", "배달이 완료됐어요");
        body.append(orderCard(order), button("주문 내역 보기", "account-button", history));
        id("delivery-title").focus();
      } else {
        message(id("account-notice"), order.store_name + " 배달이 완료됐어요.");
      }
    } catch (error) {
      if (current === version && epoch === owner) message(id("delivery-message"), errorText(error));
    } finally {
      draft.pending = false;
      if (current === version && view === "checkout") cartFooter();
    }
  }

  function orderCard(order) {
    const card = element("section", "receipt");
    card.append(element("small", "quiet", orderDate.format(order.created_at)), element("h3", "", order.store_name));
    for (const line of order.lines) card.append(element("p", "", `${line.name} × ${line.quantity} · ${won(line.unit_price * line.quantity)}`));
    card.append(element("strong", "", "합계 " + won(order.total)), element("p", "quiet", "배달 주소 · " + order.address));
    return card;
  }

  function history() {
    show("orders", "주문 내역");
    if (!library.orders.length) {
      body.append(element("p", "quiet", "아직 주문한 메뉴가 없어요."));
      return;
    }
    body.append(...library.orders.map(orderCard));
  }

  id("activity-nav").hidden = !enabled;
  id("address-button").onclick = () => member(editAddress);
  id("favorites-button").onclick = () => member(favorites);
  id("orders-button").onclick = () => member(history);
  id("repeat-toggle").onchange = e => editRepeat({ enabled: e.target.checked });
  id("repeat-list").onclick = () => member(repeatList);
  for (const auth of [id("login-dialog"), id("signup-dialog")]) auth.addEventListener("close", () => {
    if (!user && !id("login-dialog").open && !id("signup-dialog").open) afterLogin = null;
  });
  window.addEventListener("focus", checkDay);
  return { setAccount, storeActions, orderButton, hasExclusions };
}
