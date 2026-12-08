"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let S = { subscriptions: [], apps: [], settings: {} };
let lastJson = "";
let pickerFor = null;
let showAll = false;

async function api(path, body) {
  const opt = { headers: { "X-Kami-Token": window.KAMI_TOKEN } };
  if (body !== undefined) {
    opt.method = "POST";
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(body);
  }
  const r = await fetch(path, opt);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
}

// ---------- фон: еле заметное поле символов ----------
function paintBackground() {
  const cv = $("#bg"), dpr = devicePixelRatio || 1;
  cv.width = innerWidth * dpr; cv.height = innerHeight * dpr;
  const ctx = cv.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.font = '12px "Cascadia Mono", Consolas, monospace';
  ctx.textBaseline = "top";
  const chars = ".·:;+*kami";
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let y = 0; y < innerHeight; y += 16) {
    for (let x = 0; x < innerWidth; x += 9) {
      const r = rnd();
      if (r > 0.16) continue;
      ctx.fillStyle = r < 0.012 ? "rgba(179,140,255,.16)" : "rgba(226,218,240,.045)";
      ctx.fillText(chars[(rnd() * chars.length) | 0], x, y);
    }
  }
}

// ---------- отрисовка ----------
function flag(country) {
  return country
    ? `<img class="flag" src="/static/flags/${esc(country)}.svg" alt="" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'flag none',textContent:'${esc(country.toUpperCase())}'}))">`
    : '<span class="flag none">··</span>';
}

const servers = () => Object.fromEntries(S.subscriptions.flatMap((s) => s.servers.map((v) => [v.id, v])));

function gb(bytes) {
  const g = bytes / 1024 ** 3;
  return g >= 100 ? Math.round(g) : g.toFixed(1).replace(".0", "");
}

function meter(frac, width = 20) {
  const n = Math.round(Math.min(1, frac) * width);
  return `<span class="meter">[${"█".repeat(n)}<b>${"░".repeat(width - n)}</b>]</span>`;
}

function plural(n, one, few, many) {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
}

function pingLabel(id) {
  const p = S.pings || {};
  if (id in p) {
    const ms = p[id];
    if (ms === null) return `<span class="ping bad" title="Сервер не ответил">×</span>`;
    const cls = ms < 200 ? "good" : ms < 500 ? "ok" : "slow";
    return `<span class="ping ${cls}">${ms}ms</span>`;
  }
  return S.pinging ? `<span class="ping wait">···</span>` : "";
}

function renderSubs() {
  const used = {};
  for (const a of S.apps) if (a.server) used[a.server] = (used[a.server] || 0) + 1;
  $("#subs").innerHTML = S.subscriptions.map((s, i) => {
    const exp = s.expire ? new Date(s.expire * 1000).toLocaleDateString("ru-RU") : "";
    return `<section class="sub">
      <div class="sub-head">
        <div class="sub-title" title="${esc(s.url)}">${esc(s.title || "подписка")}</div>
        <button class="tbtn ${S.pinging ? "spin" : ""}" data-ping title="Проверить пинг серверов">[ping]</button>
        <button class="tbtn ${s.loading ? "spin" : ""}" data-refresh title="Обновить подписку">[↻]</button>
        <button class="tbtn" data-remove="${i}" title="Удалить подписку">[×]</button>
      </div>
      <div class="sub-body">
        ${s.total ? `<div>${meter(s.used / s.total)}</div><div>${gb(s.used)} / ${gb(s.total)} ГБ</div>` : ""}
        ${exp ? `<div>до ${exp}</div>` : ""}
      </div>
      ${s.announce ? `<p class="announce">${esc(s.announce)}</p>` : ""}
      ${s.error ? `<p class="sub-err">! не удалось обновить: ${esc(s.error)}</p>` : ""}
      <ul class="servers">${s.servers.map((v) => `
        <li class="server ${used[v.id] ? "used" : ""}">
          ${flag(v.country)}<span class="server-name">${esc(v.name)}</span>
          ${pingLabel(v.id)}
          ${used[v.id] ? `<span class="server-use">[${used[v.id]}]</span>` : ""}
        </li>`).join("")}</ul>
    </section>`;
  }).join("");
}

function renderApps() {
  const q = $("#search").value.trim().toLowerCase();
  const sv = servers();
  const list = S.apps.filter((a) => !q || a.name.toLowerCase().includes(q) || a.titles.some((t) => t.toLowerCase().includes(q)));
  if (!list.length) {
    $("#apps").innerHTML = `<li class="none-msg">${q ? "ничего не найдено" : "нет открытых программ"}</li>`;
    return;
  }
  $("#apps").innerHTML = list.map((a) => {
    const s = a.server && sv[a.server];
    const letter = esc(a.name[0].toUpperCase());
    const isAuto = a.server === AUTO;
    const sub = a.count === 0 ? "не запущена · правило сохранится" : (a.titles[0] || a.exe || "");
    const icon = a.exe
      ? `<img class="app-icon" src="/api/icon?t=${encodeURIComponent(window.KAMI_TOKEN)}&exe=${encodeURIComponent(a.exe)}" alt="" onerror="this.replaceWith(Object.assign(document.createElement('span'),{className:'app-icon blank',textContent:'${letter}'}))">`
      : `<span class="app-icon blank">${letter}</span>`;
    const inh = !a.server && a.inherited && sv[a.inherited];
    const g = gameDest();
    const chip = isAuto
      ? `<button class="chip on auto" data-pick="${esc(a.name)}" title="Kami сам выбирает самый быстрый путь до игрового сервера"><span class="br">[⚡</span><span>авто${g && g.choice ? " · " + esc(pathName(g.choice)) : ""}</span><span class="br">▾]</span></button>`
      : s
      ? `<button class="chip on" data-pick="${esc(a.name)}"><span class="br">[</span>${flag(s.country)}<span>${esc(s.name)}</span><span class="br">▾]</span></button>`
      : inh
        ? `<button class="chip inh" data-pick="${esc(a.name)}" title="Запущена из консоли с VPN и идёт через её сервер. Выберите сервер, чтобы задать свой."><span class="br">[↳</span>${flag(inh.country)}<span>${esc(inh.name)}</span><span class="br">▾]</span></button>`
      : a.server
        ? `<button class="chip" data-pick="${esc(a.name)}"><span class="br">[</span><span>! сервер пропал</span><span class="br">▾]</span></button>`
        : `<button class="chip" data-pick="${esc(a.name)}"><span class="br">[</span><span>напрямую</span><span class="br">▾]</span></button>`;
    return `<li class="app ${a.count === 0 ? "off" : ""}">
      ${icon}
      <div class="app-text"><div class="app-name">${esc(a.name.replace(/\.exe$/i, ""))}</div>
        ${isAuto ? `<div class="app-sub game-line">${gameLine(g)}</div>` : `<div class="app-sub" title="${esc(a.titles.join("\n"))}">${esc(sub)}</div>`}</div>
      ${chip}
    </li>`;
  }).join("");
}

const AUTO = "@auto";            // правило «лучший путь» (игровой маршрутизатор)

function pathName(p) {
  if (p === "direct") return "напрямую";
  const s = servers()[p];
  return s ? s.name : "?";
}

function gameDest() {
  const g = S.game || {};
  return g.current && g.dests ? { key: g.current, ...g.dests[g.current] } : null;
}

function gameLine(d) {
  if (!d) return "⚡ зайдите на сервер — kami замерит пинг напрямую и через каждый сервер";
  const who = esc(d.name || d.key);
  if (d.measuring) return `⚡ ${who} · <span class="ping wait">замеряю пути…</span>`;
  const r = d.results || {};
  const ok = Object.entries(r).filter(([, ms]) => ms !== null).sort((x, y) => x[1] - y[1]);
  if (!ok.length) return `⚡ ${who} · сервер не ответил на замер (официальный матчмейкинг Valve идёт через свою сеть) <button class="tbtn" data-game="${esc(d.key)}">[↻]</button>`;
  const direct = r.direct === null || r.direct === undefined ? "напрямую ×" : `напрямую ${r.direct} мс`;
  const best = d.choice && d.choice !== "direct" ? ` → <b>${esc(pathName(d.choice))} ${r[d.choice]} мс</b>` : " — лучший путь";
  const top = ok.slice(0, 5).map(([p, ms]) => `${pathName(p)}: ${ms} мс`).join("\n");
  const retry = d.choice && d.session && d.choice !== d.session ? ` · <span class="hint">переподключитесь (retry), чтобы пойти новым путём</span>` : "";
  return `<span title="${esc(top)}">⚡ ${who} · ${direct}${best}</span>${retry} <button class="tbtn" data-game="${esc(d.key)}" title="Замерить заново">[↻]</button>`;
}

const GLOBAL = "\u0000global";   // «программа» для выбора сервера на весь ПК
const SITE = "\u0000site:";        // выбор сервера для сайта: SITE + host
const SITE_NEW = SITE + "\u0000new";
let tab = "apps";

function renderSites() {
  const sv = servers();
  const list = S.sites || [];
  if (!list.length) {
    $("#sites").innerHTML = `<li class="none-msg">Вставьте ссылку выше: сайт и всё, что он подгружает, пойдут через VPN —<br>или будут заблокированы, пока VPN включён.</li>`;
    return;
  }
  $("#sites").innerHTML = list.map((s) => {
    const srv = s.server && sv[s.server];
    const covers = s.category
      ? `+ группа ${esc(s.category)}: ${esc(s.sample.join(", "))}${s.count > s.sample.length + 1 ? ` и ещё ${s.count - s.sample.length - 1}` : ""}`
      : "только этот домен и его поддомены";
    const chip = s.mode === "block"
      ? `<span class="chip blocked" title="Сайт недоступен, пока VPN включён"><span class="br">[</span><span>⊘ блок</span><span class="br">]</span></span>`
      : srv
        ? `<button class="chip on" data-pick="${esc(SITE + s.host)}"><span class="br">[</span>${flag(srv.country)}<span>${esc(srv.name)}</span><span class="br">▾]</span></button>`
        : `<button class="chip" data-pick="${esc(SITE + s.host)}"><span class="br">[</span><span>! сервер пропал</span><span class="br">▾]</span></button>`;
    return `<li class="app site ${s.mode}">
      <span class="site-icon">${s.mode === "block" ? "⊘" : "@"}</span>
      <div class="app-text"><div class="app-name">${esc(s.host)}</div><div class="app-sub" title="${esc(covers)}">${covers}</div></div>
      <div class="app-actions">${chip}<button class="tbtn site-del" data-site-del="${esc(s.host)}" title="Удалить правило">[×]</button></div>
    </li>`;
  }).join("");
}

function setTab(name) {
  tab = name;
  document.querySelectorAll(".tab").forEach((b) => {
    b.classList.toggle("on", b.dataset.tab === name);
    b.setAttribute("aria-selected", b.dataset.tab === name);
  });
  $("#apps").hidden = name !== "apps";
  $("#sites-view").hidden = name !== "sites";
  document.querySelectorAll(".apps-only").forEach((el) => (el.hidden = name !== "apps"));
  if (name === "sites") { renderSites(); $("#site-url").focus(); }
}

async function siteCall(body) {
  $("#site-err").textContent = "";
  try { await api("/api/sites", body); } catch (e) { $("#site-err").textContent = "! " + e.message; }
  lastJson = "";
  setTimeout(poll, 300);
}

async function addSite(mode, server) {
  const url = $("#site-url").value.trim();
  if (!url) { $("#site-err").textContent = "! вставьте ссылку на сайт"; return; }
  $("#site-err").textContent = "";
  try {
    await api("/api/sites", { url, mode, server: server || null });
    $("#site-url").value = "";
  } catch (e) { $("#site-err").textContent = "! " + e.message; }
  lastJson = "";
  setTimeout(poll, 300);
}

function renderStatus() {
  const n = new Set(S.apps.filter((a) => a.server).map((a) => a.server)).size;
  const g = S.settings.global && servers()[S.settings.global];
  const el = $("#status-text");
  el.className = "status-text" + (S.active ? " live" : "");
  el.innerHTML = `<span class="led">${S.active ? "[■]" : "[ ]"}</span><span>${g
    ? "весь трафик пк через vpn"
    : S.active ? `tun включён │ ${n} ${plural(n, "сервер", "сервера", "серверов")}` : "все программы идут напрямую"}</span>${S.error ? `<span class="err" title="${esc(S.error)}">! ${esc(S.error)}</span>` : ""}`;
  $(".status").classList.toggle("live", !!S.active);
  const b = $("#global-btn");
  b.classList.toggle("on", !!g);
  b.title = g ? "Отключить VPN для всего ПК" : "Пустить весь трафик ПК через выбранный сервер";
  b.innerHTML = g
    ? `[\\ ${flag(g.country)}<span>весь пк: ${esc(g.name)}</span> · отключить /]`
    : `[/ подключить весь пк \\]`;
}
function renderSettings() {
  const on = S.settings.intro !== false;
  const b = $("#opt-intro");
  b.setAttribute("aria-pressed", on);
  b.textContent = `[${on ? "x" : " "}] анимация при запуске`;
  const inh = S.settings.inherit !== false;
  const c = $("#opt-inherit");
  c.setAttribute("aria-pressed", inh);
  c.textContent = `[${inh ? "x" : " "}] программы из консоли (claude code и др.) — через её vpn`;
}

function renderZapret() {
  const z = S.zapret;
  $("#zapret-opts").hidden = !z;
  // предупреждение: zapret-служба работает на всех адаптерах, а VPN включён
  $("#zapret-bar").hidden = !(z && z.service && z.iface == null && S.active);
  if (!z) return;
  const on = S.settings.zapret_direct !== false;
  const b = $("#opt-zapret-direct");
  b.setAttribute("aria-pressed", on);
  b.textContent = `[${on ? "x" : " "}] сайты zapret — мимо vpn, через zapret (${z.domains} ${plural(z.domains, "домен", "домена", "доменов")})`;
  $("#zapret-unbind").hidden = !(z.bound || z.backup);
}

function render() {
  const empty = !S.subscriptions.length;
  $("#empty").hidden = !empty;
  renderSettings();
  renderZapret();
  if (empty) return;
  renderSubs();
  renderApps();
  renderSites();
  renderStatus();
}

async function poll() {
  try {
    const data = await api("/api/state" + (showAll ? "?all=1" : ""));
    const json = JSON.stringify(data);
    if (json !== lastJson) {
      lastJson = json;
      S = data;
      render();
    }
  } catch (e) {
    /* приложение закрывается или сервер ещё стартует */
  }
}

// ---------- всплывающие окна ----------
function place(pop, anchor, width) {
  const r = anchor.getBoundingClientRect();
  pop.style.top = Math.min(r.bottom + 6, innerHeight - pop.offsetHeight - 8) + "px";
  pop.style.left = Math.max(8, Math.min(r.right - width, innerWidth - width - 8)) + "px";
}

function openPicker(btn, name) {
  closePops();
  pickerFor = name;
  const p = $("#picker");
  p.hidden = false;
  $("#picker-search").value = "";
  fillPicker();
  place(p, btn, 300);
  $("#picker-search").focus();
}

function fillPicker() {
  const q = $("#picker-search").value.trim().toLowerCase();
  const isGlobal = pickerFor === GLOBAL;
  const isSite = pickerFor.startsWith(SITE);
  const site = isSite && (S.sites || []).find((s) => SITE + s.host === pickerFor);
  const app = S.apps.find((a) => a.name === pickerFor);
  const cur = isGlobal ? S.settings.global : isSite ? site && site.server : app && app.server;
  let html = q || isGlobal || isSite ? "" : `<li data-server="" class="${cur ? "" : "sel"}"><span class="flag none">--</span>напрямую, без vpn</li>
    <li data-server="${AUTO}" class="${cur === AUTO ? "sel" : ""}" title="Для игр: kami замеряет пинг до игрового сервера напрямую и через каждый сервер и выбирает самый быстрый"><span class="flag none">⚡</span>авто: лучший путь (игры)</li>`;
  for (const s of S.subscriptions) {
    const items = s.servers.filter((v) => !q || v.name.toLowerCase().includes(q));
    if (!items.length) continue;
    if (S.subscriptions.length > 1) html += `<li class="group">── ${esc(s.title)}</li>`;
    html += items.map((v) => `<li data-server="${esc(v.id)}" class="${v.id === cur ? "sel" : ""}">${flag(v.country)}${esc(v.name)}</li>`).join("");
  }
  $("#picker-list").innerHTML = html || '<li class="group">нет совпадений</li>';
}

function closePops() {
  $("#picker").hidden = true;
  $("#settings").hidden = true;
  pickerFor = null;
}

async function choose(serverId) {
  const name = pickerFor;
  closePops();
  if (name === GLOBAL) return setGlobal(serverId || null);
  if (name === SITE_NEW) return addSite("vpn", serverId);
  if (name.startsWith(SITE)) return siteCall({ host: name.slice(SITE.length), server: serverId });
  const app = S.apps.find((a) => a.name === name);
  if (app) { app.server = serverId || null; renderApps(); renderSubs(); }  // мгновенный отклик
  try { await api("/api/assign", { name, server: serverId || null }); } catch (e) { alert(e.message); }
  setTimeout(poll, 600);
}

async function setGlobal(serverId) {
  S.settings.global = serverId;
  renderStatus();
  try { await api("/api/settings", { global: serverId }); } catch (e) { alert(e.message); }
  setTimeout(poll, 1500);
}

// ---------- события ----------
document.addEventListener("click", async (e) => {
  const pick = e.target.closest("[data-pick]");
  if (pick) { openPicker(pick, pick.dataset.pick); return; }
  const li = e.target.closest("#picker-list li[data-server]");
  if (li) { choose(li.dataset.server); return; }
  const gm = e.target.closest("[data-game]");
  if (gm) { api("/api/game", { key: gm.dataset.game }).finally(() => setTimeout(poll, 300)); return; }
  const tb = e.target.closest(".tab");
  if (tb) { setTab(tb.dataset.tab); return; }
  const del = e.target.closest("[data-site-del]");
  if (del) { siteCall({ host: del.dataset.siteDel, remove: true }); return; }
  if (e.target.closest("#site-block")) { addSite("block"); return; }
  if (e.target.closest("#global-btn")) {
    if (S.settings.global) setGlobal(null);
    else openPicker(e.target.closest("#global-btn"), GLOBAL);
    return;
  }
  if (e.target.closest("#author")) {
    e.preventDefault();
    api("/api/author", {});
    return;
  }
  if (e.target.closest("#settings-btn")) {
    const open = $("#settings").hidden;
    closePops();
    if (open) { $("#settings").hidden = false; place($("#settings"), $("#settings-btn"), 330); }
    return;
  }
  if (!e.target.closest(".pop")) closePops();

  if (e.target.closest("[data-ping]") && !S.pinging) {
    S.pinging = true;
    S.pings = {};
    renderSubs();
    api("/api/ping", {}).finally(() => setTimeout(poll, 300));
  }
  if (e.target.closest("[data-refresh]")) {
    S.subscriptions.forEach((s) => (s.loading = true));
    renderSubs();
    api("/api/refresh", {}).finally(() => setTimeout(poll, 400));
  }
  const rm = e.target.closest("[data-remove]");
  if (rm) {
    const s = S.subscriptions[+rm.dataset.remove];
    if (s && confirm(`Удалить подписку «${s.title || s.url}»?`)) {
      await api("/api/subscription", { url: s.url, remove: true });
      poll();
    }
  }
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closePops();
  if (e.key === "Enter" && pickerFor && document.activeElement === $("#picker-search")) {
    const first = $("#picker-list li[data-server]");
    if (first) choose(first.dataset.server);
  }
});

$("#opt-intro").addEventListener("click", async () => {
  S.settings.intro = S.settings.intro === false;
  renderSettings();
  await api("/api/settings", { intro: S.settings.intro });
});
$("#opt-inherit").addEventListener("click", async () => {
  S.settings.inherit = S.settings.inherit === false;
  renderSettings();
  await api("/api/settings", { inherit: S.settings.inherit });
  setTimeout(poll, 800);
});
$("#opt-zapret-direct").addEventListener("click", async () => {
  S.settings.zapret_direct = S.settings.zapret_direct === false;
  renderZapret();
  await api("/api/settings", { zapret_direct: S.settings.zapret_direct });
  setTimeout(poll, 800);
});
async function zapretBind(bind, btn) {
  btn.disabled = true;
  const label = btn.textContent;
  btn.textContent = bind ? "[ перезапускаю zapret… ]" : "[ возвращаю… ]";
  try { await api("/api/zapret", { bind }); } catch (e) { alert(e.message); }
  btn.disabled = false;
  btn.textContent = label;
  lastJson = "";
  poll();
}
$("#zapret-bind").addEventListener("click", (e) => zapretBind(true, e.currentTarget));
$("#zapret-unbind").addEventListener("click", (e) => {
  if (confirm("Вернуть исходные параметры службы zapret? Он снова будет обрабатывать и туннель Kami.")) zapretBind(false, e.currentTarget);
});
$("#play-intro").addEventListener("click", () => { closePops(); window.KamiIntro(); });

$("#picker-search").addEventListener("input", fillPicker);
$("#search").addEventListener("input", renderApps);
$("#show-all").addEventListener("click", (e) => {
  showAll = !showAll;
  e.currentTarget.setAttribute("aria-pressed", showAll);
  e.currentTarget.textContent = `[${showAll ? "x" : " "}] все процессы`;
  poll();
});
$("#add-toggle").addEventListener("click", () => {
  const f = $("#add-form");
  f.hidden = !f.hidden;
  if (!f.hidden) $("#add-url").focus();
});

async function addSub(form, input, errEl) {
  const btn = form.querySelector("button");
  btn.disabled = true;
  btn.textContent = "[ загрузка… ]";
  try {
    await api("/api/subscription", { url: input.value });
    input.value = "";
    if (errEl) errEl.textContent = "";
    form.hidden = form.id === "add-form";
    lastJson = "";
    await poll();
    const s = S.subscriptions.find((x) => x.error);
    if (s && errEl) errEl.textContent = "! не удалось загрузить: " + s.error;
  } catch (e) {
    if (errEl) errEl.textContent = "! " + e.message; else alert(e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "[ добавить ]";
  }
}
$("#site-form").addEventListener("submit", (e) => {
  e.preventDefault();
  if (!$("#site-url").value.trim()) { $("#site-err").textContent = "! вставьте ссылку на сайт"; return; }
  openPicker($("#site-vpn"), SITE_NEW);                 // сначала выбрать сервер, потом добавить
});
$("#add-form").addEventListener("submit", (e) => { e.preventDefault(); addSub(e.target, $("#add-url")); });
$("#first-form").addEventListener("submit", (e) => { e.preventDefault(); addSub(e.target, $("#first-url"), $("#first-err")); });

paintBackground();
addEventListener("resize", paintBackground);
if (location.hash === "#sites") setTab("sites");
if (window.KAMI_INTRO && !matchMedia("(prefers-reduced-motion: reduce)").matches) window.KamiIntro();
poll();
// пока идёт проверка пинга — обновляемся чаще, чтобы результаты появлялись по одному
setInterval(poll, 2500);
setInterval(() => { if (S.pinging) poll(); }, 700);
