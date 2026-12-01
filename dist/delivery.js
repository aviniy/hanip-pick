"use strict";

function installDelivery({ accounts, api, element, won, render, stores, refreshFeed, enabled }) {
  const id = name => document.getElementById(name);
  const dialog = id("delivery-dialog");
  const body = id("delivery-body");
  const footer = id("delivery-footer");
  const addressDialog = id("address-dialog");
  const phases = ["주문 접수", "조리 중", "배달 중", "배달 완료"];
  const blank = () => ({ favorites: [], address: "", orders: [], passes: [] });
  let library = blank();
  let user = "", epoch = 0, view = "", version = 0, loaded = false, loading = null;
  let cart = null, timer = null, midnight = null;
  let afterLogin = null;
  let clockOffset = 0;
  const korea = new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Seoul" });
  const inFlight = new Set();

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
      if (library.passes.length) refreshFeed();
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
    clearInterval(timer);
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
    clearInterval(timer);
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
        if (view === "favorites") favorites();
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
    if (store.menus.length || recommendation) {
      actions.append(orderButton(store, recommendation));
    }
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
    return button(recommendation ? "조합 주문" : "모의 주문", "order-action", () => member(() => checkout(store, recommendation)));
  }

  function favorites() {
    show("favorites", "찜한 매장");
    const saved = stores().filter(s => library.favorites.includes(s.id));
    if (!saved.length) body.append(element("p", "quiet", "가게 옆의 ♡ 찜을 누르면 여기에 모여요."));
    for (const s of saved) {
      const row = element("section", "saved-row");
      row.append(element("h3", "", s.name), element("p", "quiet", s.address), favoriteButton(s),
        button("메뉴 보기 · 모의 주문", "text-action", () => member(() => checkout(s))));
      body.append(row);
    }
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
    show("checkout", store.name + " · 모의 주문");
    const current = version;
    cart = null;
    body.append(element("p", "quiet", "메뉴 불러오는 중…"));
    const { restaurant } = await api("/api/restaurants/" + encodeURIComponent(store.id));
    if (version !== current || !dialog.open) return;
    const menus = restaurant.menus.filter(m => m.orderable);
    const quantities = Object.fromEntries((recommendation?.menus ?? []).map(m => [m.menu_id, m.quantity]));
    cart = { store: restaurant, menus, quantities, token: null, pending: false };
    body.replaceChildren();
    body.append(element("p", "quiet", restaurant.minimum ? `배달 최소 주문 ${won(restaurant.minimum)}` :
      "최소 주문금액 미확인 · 시연에서는 메뉴 1개부터 주문할 수 있어요."));
    if (!menus.length) { body.append(element("p", "quiet", "가격이 확정된 주문 가능 메뉴가 없어요.")); return; }
    const list = element("div", "order-menus");
    for (const m of menus) {
      const row = element("div", "order-menu");
      const name = element("div", "");
      name.append(element("span", "", m.label), element("small", "quiet", won(m.lowest)));
      const count = element("output", "", String(quantities[m.menu_id] ?? 0));
      const minus = button("−", "step", () => adjust(-1));
      const plus = button("+", "step", () => adjust(1));
      minus.setAttribute("aria-label", m.label + " 줄이기");
      plus.setAttribute("aria-label", m.label + " 담기");
      minus.disabled = !quantities[m.menu_id];
      function adjust(by) {
        if (cart.pending) return;
        const next = (quantities[m.menu_id] ?? 0) + by;
        if (next < 0 || next > 20) return;
        if (next) quantities[m.menu_id] = next;
        else delete quantities[m.menu_id];
        count.value = String(next);
        minus.disabled = !next;
        plus.disabled = next === 20;
        cart.token = null;
        message(id("delivery-message"));
        cartFooter();
      }
      row.append(name, minus, count, plus);
      list.append(row);
    }
    body.append(list);
    cartFooter();
  }

  function cartFooter() {
    const { store, menus, quantities, pending } = cart;
    const total = menus.reduce((sum, m) => sum + m.lowest * (quantities[m.menu_id] ?? 0), 0);
    const left = Math.max(0, (store.minimum ?? 0) - total);
    const address = button(library.address || "배달 주소 설정", "address-link", editAddress);
    address.disabled = pending;
    const submit = button(`${won(total)} 모의 주문`, "account-submit", placeOrder);
    submit.disabled = pending || !total || left > 0 || !library.address;
    const note = left ? `최소 주문까지 ${won(left)} 남았어요.` : "시연용 주문 · 실제 결제 및 배달 없음";
    const selected = menus.filter(m => quantities[m.menu_id]);
    const review = element("details", "basket-review");
    const count = selected.reduce((n, m) => n + quantities[m.menu_id], 0);
    review.append(element("summary", "", `담은 메뉴 ${count}개`));
    for (const m of selected) review.append(element("p", "quiet", `${m.label} × ${quantities[m.menu_id]} · ${won(m.lowest * quantities[m.menu_id])}`));
    footer.replaceChildren(review, address, element("p", "quiet", note), submit);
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
      const { order } = await accounts.write("orders", { order_id: draft.token, store_id: draft.store.id,
        address: library.address, quantities: draft.quantities }, "POST");
      if (epoch !== owner) return;
      library.orders = [order, ...library.orders.filter(o => o.order_id !== order.order_id)].slice(0, 20);
      if (current === version) history();
    } catch (error) {
      if (current === version && epoch === owner) message(id("delivery-message"), errorText(error));
    } finally {
      draft.pending = false;
      if (current === version && view === "checkout") cartFooter();
    }
  }

  function phase(order) {
    return Math.max(0, Math.min(3, Math.floor((Date.now() + clockOffset - order.created_at) / 10000)));
  }

  function history() {
    show("orders", "모의 주문 내역");
    if (!library.orders.length) {
      body.append(element("p", "quiet", "아직 주문한 메뉴가 없어요."));
      return;
    }
    const statuses = [];
    for (const order of library.orders) {
      const card = element("section", "receipt");
      const date = new Date(order.created_at).toLocaleString("ko-KR", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
      card.append(element("small", "quiet", date), element("h3", "", order.store_name));
      const progress = element("ol", "delivery-progress");
      for (const label of phases) progress.append(element("li", "", label));
      statuses.push([order, progress]);
      card.append(progress);
      for (const line of order.lines) card.append(element("p", "", `${line.name} × ${line.quantity} · ${won(line.unit_price * line.quantity)}`));
      card.append(element("strong", "", "합계 " + won(order.total)), element("p", "quiet", "배달 주소 · " + order.address));
      body.append(card);
    }
    function tick() {
      for (const [order, progress] of statuses) {
        const step = phase(order);
        [...progress.children].forEach((node, i) => {
          node.classList.toggle("done", i <= step);
          if (i === step) node.setAttribute("aria-current", "step");
          else node.removeAttribute("aria-current");
        });
      }
    }
    tick();
    timer = setInterval(tick, 1000);
  }

  id("activity-nav").hidden = !enabled;
  id("address-button").onclick = () => member(editAddress);
  id("favorites-button").onclick = () => member(favorites);
  id("orders-button").onclick = () => member(history);
  for (const auth of [id("login-dialog"), id("signup-dialog")]) auth.addEventListener("close", () => {
    if (!user && !id("login-dialog").open && !id("signup-dialog").open) afterLogin = null;
  });
  window.addEventListener("focus", checkDay);
  return { setAccount, storeActions, orderButton, hasPasses: () => library.passes.length > 0 };
}
