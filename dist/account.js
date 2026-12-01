"use strict";

function installAccounts(regions, onApply, request) {
  const guest = document.querySelector("#guest-actions");
  const member = document.querySelector("#member-actions");
  const username = document.querySelector("#signed-in-user");
  const loginButton = document.querySelector("#open-login");
  const signupButton = document.querySelector("#open-signup");
  const settingsButton = document.querySelector("#open-settings");
  const logoutButton = document.querySelector("#logout");
  const topMessage = document.querySelector("#account-notice");
  const login = document.querySelector("#login-dialog");
  const signup = document.querySelector("#signup-dialog");
  const settings = document.querySelector("#settings-dialog");
  const loginForm = document.querySelector("#login-form");
  const signupForm = document.querySelector("#signup-form");
  const settingsForm = document.querySelector("#settings-form");
  const preferenceField = document.querySelector("#account-preference");
  const regionField = document.querySelector("#account-region");
  const legacyFields = document.querySelector("#saved-preferences");
  const legacySelect = document.querySelector("#saved-profile-choice");

  let current = null;
  let csrf = "";
  let busy = false;
  let availableRegions = new Set();
  let legacyProfiles = [];

  function showMessage(area, text = "") {
    area.textContent = text;
    area.hidden = !text;
  }

  function acceptSession(data) {
    current = data.account;
    csrf = data.csrf_token;
    guest.hidden = Boolean(current);
    member.hidden = !current;
    username.textContent = current?.username ?? "";
  }

  async function load() {
    try {
      acceptSession(await request("/api/account"));
      if (current) onApply(current);
    } catch (error) {
      if (!error.missingEndpoint && !(error instanceof SyntaxError)) {
        showMessage(topMessage, "계정 정보를 불러오지 못했습니다.");
      }
    }
  }

  function setRegions(values) {
    const selected = regionField.options.length ? regionField.value : current?.region;
    availableRegions = new Set(values);
    regionField.replaceChildren(new Option("전체 지역", ""),
      ...Array.from(availableRegions, region => new Option(region, region)));
    regionField.value = availableRegions.has(selected) ? selected : "";
  }

  function fillLegacyChoices() {
    legacyProfiles = [];
    try {
      const stored = JSON.parse(localStorage.getItem("hanip-pick.profiles.v1"));
      if (Array.isArray(stored?.profiles)) {
        legacyProfiles = stored.profiles.filter(profile => typeof profile?.name === "string"
          && typeof profile.preference === "string" && typeof profile.region === "string");
      }
    } catch {
      // 계정 가입은 이전 브라우저 데이터가 없어도 진행한다.
    }
    legacyFields.hidden = !legacyProfiles.length;
    legacySelect.replaceChildren(new Option("가져오지 않음", ""),
      ...legacyProfiles.map((profile, index) => new Option(profile.name, String(index))));
  }

  function openLogin() {
    showMessage(document.querySelector("#login-message"));
    login.showModal();
    loginForm.elements.username.focus();
  }

  function openSignup() {
    fillLegacyChoices();
    showMessage(document.querySelector("#signup-message"));
    signup.showModal();
    signupForm.elements.username.focus();
  }

  function openSettings() {
    preferenceField.value = current.preference;
    regionField.value = availableRegions.has(current.region) ? current.region : "";
    showMessage(document.querySelector("#settings-message"));
    settings.showModal();
    preferenceField.focus();
  }

  async function changeAccount(path, method, values, message, button, after) {
    if (busy) return;
    busy = button.disabled = true;
    showMessage(message);
    try {
      const result = await request("/api/account/" + path, {
        method,
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        body: JSON.stringify(values),
        cache: "no-store",
      });
      acceptSession(result);
      onApply(current);
      after();
    } catch (error) {
      if (error.status === 403) {
        const previouslySignedIn = Boolean(current);
        try {
          acceptSession(await request("/api/account"));
          if (current || previouslySignedIn) onApply(current);
          showMessage(message, "세션이 갱신되었습니다. 다시 시도해 주세요.");
        } catch {
          showMessage(message, "계정 정보를 불러오지 못했습니다.");
        }
      } else {
        showMessage(message, error.status ? error.message : "요청을 처리하지 못했습니다. 잠시 후 다시 시도해 주세요.");
      }
    } finally {
      busy = button.disabled = false;
    }
  }

  loginButton.addEventListener("click", openLogin);
  signupButton.addEventListener("click", openSignup);
  settingsButton.addEventListener("click", openSettings);
  document.querySelector("#login-to-signup").addEventListener("click", () => {
    login.close();
    openSignup();
  });
  login.addEventListener("close", () => loginForm.reset());
  signup.addEventListener("close", () => signupForm.reset());

  loginForm.addEventListener("submit", event => {
    event.preventDefault();
    const { username, password } = Object.fromEntries(new FormData(loginForm));
    changeAccount("login", "POST", { username, password }, document.querySelector("#login-message"),
      loginForm.querySelector(".account-submit"), () => {
        login.close();
        settingsButton.focus();
      });
  });

  signupForm.addEventListener("submit", event => {
    event.preventDefault();
    const { username, password, confirm } = Object.fromEntries(new FormData(signupForm));
    const message = document.querySelector("#signup-message");
    if (password !== confirm) {
      showMessage(message, "비밀번호 확인이 일치하지 않습니다.");
      signupForm.elements.confirm.focus();
      return;
    }
    const legacy = legacyProfiles[legacySelect.value];
    const values = { username, password };
    if (legacy) {
      values.preference = legacy.preference;
      values.region = availableRegions.has(legacy.region) ? legacy.region : "";
    }
    changeAccount("signup", "POST", values, message, signupForm.querySelector(".account-submit"), () => {
      signup.close();
      openSettings();
    });
  });

  settingsForm.addEventListener("submit", event => {
    event.preventDefault();
    const values = { preference: preferenceField.value, region: regionField.value };
    changeAccount("preferences", "PUT", values, document.querySelector("#settings-message"),
      settingsForm.querySelector(".account-submit"), () => {
        settings.close();
        settingsButton.focus();
      });
  });

  logoutButton.addEventListener("click", () => {
    changeAccount("logout", "POST", {}, topMessage, logoutButton, () => loginButton.focus());
  });

  setRegions(regions);
  return { load, setRegions };
}
