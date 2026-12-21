"use strict";
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  set(k, v) { localStorage.setItem(k, JSON.stringify(v)); },
};
const randomKey = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");

const S = {
  lang: store.get("lang", (navigator.language || "").startsWith("ka") ? "ka" : "en"),
  theme: store.get("theme", matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
  owner: store.get("owner", null),
  profile: store.get("profile", { plate: "", role: "student", disabled: false }),
  staff: false, afterLogin: null, allowed: ["regular"], pick: null, path: [], lot: null, hours: [], hour: null, prefill: null, gateMethod: "manual",
};
if (!S.owner) { S.owner = randomKey(); store.set("owner", S.owner); }

// ---------- helpers ----------
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
function t(key, vars = {}) {
  const s = I18N[S.lang][key] ?? I18N.en[key] ?? key;
  return s.replace(/\{(\w+)\}/g, (_, k) => vars[k] ?? "");
}
const money = n => Number(n).toFixed(2);
const hm = iso => iso ? iso.slice(11, 16) : "";
const pad = n => String(n).padStart(2, "0");
const localIso = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
const locale = () => S.lang === "ka" ? "ka-GE" : "en-GB";
const fmtDate = iso => new Date(iso.slice(0, 10) + "T00:00").toLocaleDateString(locale(), { weekday: "short", day: "numeric", month: "short" });
const fmtDT = iso => iso ? `${fmtDate(iso)} ${hm(iso)}` : "—";
function ceil15(iso) {
  const d = new Date(iso);
  d.setMinutes(Math.ceil(d.getMinutes() / 15) * 15, 0, 0);
  return localIso(d);
}
const minutesBetween = (a, b) => Math.round((new Date(b) - new Date(a)) / 60000);
const errText = e => t("err." + (e.code || "server_error"));

async function api(path, { method = "GET", body, raw } = {}) {
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: { "X-Owner": S.owner, "Content-Type": raw ? (raw.type || "application/octet-stream") : "application/json" },
      body: raw || (body ? JSON.stringify(body) : undefined),
    });
  } catch { throw Object.assign(new Error("network"), { code: "network" }); }
  const data = await res.json().catch(() => ({}));
  if (data.error === "staff_only") { // session expired or never signed in
    setStaff(false);
    if (currentView !== "staff") { S.afterLogin = location.hash; location.hash = "#/staff"; }
  }
  if (!res.ok) throw Object.assign(new Error(data.error), { code: data.error || "server_error", detail: data.detail });
  return data;
}

function dialog({ title, body, yes, no, danger }) {
  return new Promise(resolve => {
    const ov = $("#overlay"), prev = document.activeElement;
    $("#dlgTitle").textContent = title;
    $("#dlgBody").innerHTML = body;
    $("#dlgYes").textContent = yes;
    $("#dlgNo").textContent = no;
    $("#dlgYes").className = "btn" + (danger ? " danger" : "");
    ov.hidden = false;
    requestAnimationFrame(() => ov.classList.add("show"));
    const onKey = e => { if (e.key === "Escape") close(false); };
    function close(v) {
      document.removeEventListener("keydown", onKey);
      ov.classList.remove("show");
      setTimeout(() => { ov.hidden = true; prev?.focus(); }, 180);
      resolve(v);
    }
    $("#dlgYes").onclick = () => close(true);
    $("#dlgNo").onclick = () => close(false);
    ov.onclick = e => { if (e.target === ov) close(false); };
    document.addEventListener("keydown", onKey);
    (danger ? $("#dlgNo") : $("#dlgYes")).focus();
  });
}

function qrSvg(text) {
  if (!window.qrcode) return ""; // CDN unavailable: the code is shown as text instead
  const q = qrcode(0, "M");
  q.addData(text);
  q.make();
  return q.createSvgTag(4, 2);
}
const qrText = token => token; // the gate scanner reads the booking code; nothing else is exposed

// ---------- language & theme ----------
function applyI18n() {
  const html = document.documentElement;
  html.lang = S.lang;
  html.dataset.lang = S.lang;
  $$("[data-i18n]").forEach(el => { el.textContent = t(el.dataset.i18n); });
  $$("[data-i18n-ph]").forEach(el => { el.placeholder = t(el.dataset.i18nPh); });
  $("#langBtn").textContent = S.lang === "en" ? "ქართ" : "EN";
  $("#langBtn").setAttribute("aria-label", S.lang === "en" ? "ქართულად" : "Switch to English");
  document.title = `${t("brand")} — ${t("nav.book")}`;
}
function applyTheme() {
  document.documentElement.dataset.theme = S.theme;
  $$('meta[name="theme-color"]').forEach(m => { m.content = S.theme === "dark" ? "#0b1a22" : "#e8f5fc"; });
  $("#themeBtn").setAttribute("aria-label", S.theme === "dark" ? "Light mode" : "Dark mode");
}
$("#langBtn").onclick = () => { S.lang = S.lang === "en" ? "ka" : "en"; store.set("lang", S.lang); applyI18n(); route(); };
$("#themeBtn").onclick = () => { S.theme = S.theme === "dark" ? "light" : "dark"; store.set("theme", S.theme); applyTheme(); };
$("#menuBtn").onclick = () => {
  const open = $("#nav").classList.toggle("open");
  $("#menuBtn").setAttribute("aria-expanded", open);
};

// ---------- map ----------
const CAT_MARK = { vip: "VIP", disabled: "♿", special: "★" };
function renderMap(el, data, { onPick, allowed, plates, pick, path = [] } = {}) {
  const byCell = Object.fromEntries(data.spots.map(s => [`${s.row},${s.col}`, s]));
  const onPath = new Set(path.map(([r, c]) => `${r},${c}`));
  el.innerHTML = "";
  data.layout.forEach((row, r) => [...row].forEach((ch, c) => {
    const key = `${r},${c}`;
    let node;
    if (ch === "S") {
      const s = byCell[key];
      node = document.createElement(onPick ? "button" : "div");
      const blocked = allowed && !allowed.includes(s.category);
      node.className = `spot ${s.status}${blocked ? " blocked" : ""}${pick === s.id ? " pick" : ""}`;
      node.innerHTML = `${esc(s.id)}${CAT_MARK[s.category] ? `<small>${CAT_MARK[s.category]}</small>` : ""}`;
      const label = `${s.id}, ${t("cat." + s.category)}, ${t("st." + s.status)}${plates && s.plate ? ", " + s.plate : ""}`;
      node.title = label;
      if (onPick) {
        node.type = "button";
        node.setAttribute("aria-label", label);
        node.onclick = () => onPick(s);
      } else {
        node.setAttribute("role", "img");
        node.setAttribute("aria-label", label);
      }
    } else {
      node = document.createElement("div");
      node.className = ch === "E" ? "cell entrance" : ch === "." ? `cell road${onPath.has(key) ? " path" : ""}` : "cell wall";
      if (ch === "E") { node.textContent = "←"; node.title = t("map.entrance"); node.setAttribute("aria-label", t("map.entrance")); }
    }
    el.append(node);
  }));
}

// ---------- book view ----------
const pf = $("#profileForm"), bf = $("#bookForm");
function profileBody() {
  return { plate: pf.plate.value.trim(), role: pf.role.value, disabled: pf.disabled.checked };
}
function fillProfile() {
  pf.plate.value = S.profile.plate || "";
  pf.role.value = S.profile.role || "student";
  pf.disabled.checked = !!S.profile.disabled;
}
pf.addEventListener("submit", e => e.preventDefault());
pf.addEventListener("input", () => { S.profile = profileBody(); store.set("profile", S.profile); });
pf.addEventListener("change", async e => {
  if (e.target.name === "plate") return quote();
  await loadKb();
  renderBookMap();
  quote();
});
bf.addEventListener("submit", e => e.preventDefault());
bf.addEventListener("change", e => { if (e.target.name === "date") loadPrices(); quote(); });

function bookValues() {
  return { start: `${bf.date.value}T${bf.time.value}`, duration: Number(bf.duration.value) };
}
function setStart(iso) {
  bf.date.value = iso.slice(0, 10);
  bf.time.value = iso.slice(11, 16);
}
function note(text) {
  $("#recNote").hidden = false;
  $("#recNote").textContent = text;
}
function renderBookMap() {
  if (!S.lot) return;
  renderMap($("#bookMap"), S.lot, { onPick: pickSpot, allowed: S.allowed, pick: S.pick, path: S.path });
  $("#bookCounts").textContent = t("map.counts", S.lot.counts);
}
function pickSpot(s) {
  if (s.category === "special") return; // kept for invited guests
  if (!S.allowed.includes(s.category)) return note(t("pick.blocked", { cat: t("cat." + s.category) }));
  S.pick = s.id;
  S.path = [];
  renderBookMap();
  quote();
}

async function loadKb() {
  const p = profileBody();
  const r = await api("/api/kb?" + new URLSearchParams({ role: p.role, disabled: +p.disabled }));
  S.allowed = r.allowed;
  $("#kbLine").textContent = t("profile.allowed", { list: r.allowed.map(c => t("cat." + c)).join(", ") });
}

async function loadLot() {
  S.lot = await api("/api/state");
  renderBookMap();
}

async function loadPrices() {
  const r = await api("/api/pricing?date=" + bf.date.value);
  S.hours = r.hours;
  const max = Math.max(...r.hours.map(h => h.rate));
  $("#pricesDate").textContent = fmtDate(r.date);
  $("#bars").setAttribute("aria-label", t("prices.title"));
  $("#bars").innerHTML = r.hours.map(h => `
    <button type="button" class="bar${S.hour === h.hour ? " sel" : ""}" data-h="${h.hour}" aria-label="${esc(barText(h))}">
      <i style="height:${Math.round(6 + 130 * h.rate / max)}px;opacity:${(0.3 + 0.7 * h.occupancy).toFixed(2)}"></i>
      <span>${h.hour % 3 === 0 ? h.hour : ""}</span>
    </button>`).join("");
  const peak = r.hours.reduce((a, b) => (b.rate > a.rate ? b : a));
  $("#barDetail").textContent = barText(S.hours[S.hour ?? peak.hour]);
}
function barText(h) {
  return t("bar.detail", { h: pad(h.hour), rate: money(h.rate), band: t("band." + h.band),
    occ: Math.round(h.occupancy * 100), pfree: Math.round(h.p_free * 100) });
}
$("#bars").addEventListener("pointerover", e => { const b = e.target.closest(".bar"); if (b) $("#barDetail").textContent = barText(S.hours[b.dataset.h]); });
$("#bars").addEventListener("focusin", e => { const b = e.target.closest(".bar"); if (b) $("#barDetail").textContent = barText(S.hours[b.dataset.h]); });
$("#bars").addEventListener("click", e => {
  const b = e.target.closest(".bar");
  if (!b) return;
  S.hour = Number(b.dataset.h);
  bf.time.value = `${pad(S.hour)}:00`;
  $$(".bar").forEach(x => x.classList.toggle("sel", x === b));
  quote();
});

$("#recBtn").onclick = async () => {
  try {
    const r = await api("/api/recommend", { method: "POST", body: { ...profileBody(), ...bookValues() } });
    S.pick = r.spot;
    S.path = [];
    setStart(r.start);
    renderBookMap();
    note(t("rec.note", { spot: r.spot, start: hm(r.start), end: hm(r.end), price: money(r.price),
      saving: r.saving > 0.05 ? t("rec.saving", { saving: money(r.saving) }) : "" }));
    quote();
  } catch (e) { note(errText(e)); }
};
$("#nearBtn").onclick = async () => {
  const p = profileBody();
  try {
    const r = await api("/api/nearest?" + new URLSearchParams({ role: p.role, disabled: +p.disabled }));
    if (!r.spot) return note(t("near.none"));
    S.pick = r.spot;
    S.path = r.path;
    setStart(ceil15(S.lot.now));
    renderBookMap();
    note(t("near.note", { spot: r.spot }));
    quote();
  } catch (e) { note(errText(e)); }
};

async function quote() {
  const card = $("#quoteCard");
  if (!S.pick) return;
  card.hidden = false;
  const p = profileBody();
  if (!p.plate) {
    card.innerHTML = `<p class="terms"><span class="badge late">${esc(t("err.bad_plate"))}</span></p>`;
    return;
  }
  try {
    const q = await api("/api/reservations", { method: "POST", body: { ...p, ...bookValues(), spot: S.pick, dry_run: true } });
    card.innerHTML = `
      <div class="row-between"><h2>${esc(t("quote.title"))}</h2><span class="sim">${esc(t("quote.sim"))}</span></div>
      <p class="big">${esc(t("quote.spot", { spot: q.spot, cat: t("cat." + q.category) }))}</p>
      <p>${esc(t("quote.time", { date: fmtDate(q.start_at), start: hm(q.start_at), end: hm(q.end_at) }))} · <span class="plate">${esc(q.plate)}</span></p>
      <div class="price">${money(q.price)} ₾</div>
      <ul class="terms">
        <li>${esc(t("quote.freeCancel", { time: fmtDT(q.free_cancel_until) }))}</li>
        <li>${esc(t("quote.lateCancel", { time: hm(q.free_cancel_until), refund: money(q.late_cancel_refund) }))}</li>
        <li class="warn">${esc(t("quote.arrive", { time: hm(q.arrive_by), refund: money(q.no_show_refund) }))}</li>
        <li>${esc(t("quote.leave"))}</li>
        <li>${esc(t("quote.reminder"))}</li>
      </ul>
      <label class="check"><input type="checkbox" id="agree"> ${esc(t("quote.agree"))}</label>
      <div class="btn-row"><button class="btn" id="payBtn" disabled>${esc(t("quote.pay", { price: money(q.price) }))}</button></div>`;
    $("#agree").onchange = e => { $("#payBtn").disabled = !e.target.checked; };
    $("#payBtn").onclick = () => pay(q);
  } catch (e) {
    card.innerHTML = `<p><span class="badge late">${esc(errText(e))}</span></p>`;
  }
}

// ---------- payment ----------
const PAY_METHODS = { tbc: "pay.tbc", bog: "pay.bog", wallet: "pay.wallet" };
function pay(q) {
  S.payQuote = q;
  S.payDone = null;
  location.hash = "#/pay";
}
function loadPay() {
  const card = $("#payCard"), q = S.payQuote;
  if (S.payDone) return void (card.innerHTML = doneHtml(S.payDone));
  if (!q) return location.replace("#/");
  card.innerHTML = `
    <div class="row-between"><p class="big">${esc(t("quote.spot", { spot: q.spot, cat: t("cat." + q.category) }))}</p><span class="sim">${esc(t("quote.sim"))}</span></div>
    <p>${esc(t("quote.time", { date: fmtDate(q.start_at), start: hm(q.start_at), end: hm(q.end_at) }))} · <span class="plate">${esc(q.plate)}</span></p>
    <div class="price">${money(q.price)} ₾</div>
    <fieldset class="methods">
      <legend>${esc(t("pay.choose"))}</legend>
      ${Object.entries(PAY_METHODS).map(([id, key]) =>
        `<label class="method"><input type="radio" name="payMethod" value="${id}"> <span>${esc(t(key))}</span></label>`).join("")}
    </fieldset>
    <div class="btn-row"><button class="btn" id="payNow" disabled>${esc(t("quote.pay", { price: money(q.price) }))}</button><a class="btn ghost" href="#/">${esc(t("back"))}</a></div>
    <p class="muted" id="payStatus" aria-live="polite"></p>`;
  const picked = () => card.querySelector("[name=payMethod]:checked")?.value;
  card.querySelectorAll("[name=payMethod]").forEach(r => { r.onchange = () => { $("#payNow").disabled = false; }; });
  $("#payNow").onclick = async () => {
    const method = picked();
    $("#payNow").disabled = true;
    card.querySelectorAll("[name=payMethod]").forEach(r => { r.disabled = true; });
    $("#payStatus").textContent = t("pay.wait", { method: t(PAY_METHODS[method]) });
    await new Promise(r => setTimeout(r, 1500)); // simulated bank round trip
    try {
      const r = await api("/api/reservations", { method: "POST", body: { ...profileBody(), ...bookValues(), spot: q.spot } });
      S.payDone = { ...r, method };
      S.payQuote = S.pick = null;
      $("#quoteCard").hidden = true;
      card.innerHTML = doneHtml(S.payDone);
      loadLot();
      refreshReminders();
    } catch (e) {
      card.innerHTML = `<p><span class="badge late">${esc(errText(e))}</span></p><div class="btn-row"><a class="btn ghost" href="#/">${esc(t("back"))}</a></div>`;
    }
  };
}
function doneHtml(r) {
  return `
    <h2>${esc(t("done.title", { spot: r.spot }))}</h2>
    <p>${esc(t("pay.paid", { price: money(r.price), method: t(PAY_METHODS[r.method]) }))}</p>
    <div class="confirm">
      <div class="qr">${qrSvg(qrText(r.token))}</div>
      <div>
        <p>${esc(t("done.code"))}: <span class="token">${esc(r.token)}</span></p>
        <p>${esc(t("done.qr"))}</p>
        <p class="big">${esc(t("done.arrive", { from: hm(r.start_at), to: hm(r.arrive_by) }))}</p>
        <ul class="terms"><li>${esc(t("quote.freeCancel", { time: fmtDT(r.free_cancel_until) }))}</li></ul>
        <div class="btn-row"><a class="btn ghost" href="#/my">${esc(t("nav.my"))}</a></div>
      </div>
    </div>`;
}

async function loadBook() {
  fillProfile();
  if (!S.lot) await loadLot();
  if (!bf.date.value) {
    setStart(ceil15(S.lot.now));
    bf.date.min = S.lot.now.slice(0, 10);
  }
  if (S.prefill) {
    setStart(S.prefill.start);
    bf.duration.value = S.prefill.duration;
    S.pick = S.prefill.spot;
    S.prefill = null;
  }
  await Promise.all([loadKb(), loadLot(), loadPrices()]);
  if (S.pick) quote();
}

// ---------- my bookings & reminders ----------
async function loadMy() {
  const r = await api("/api/my");
  const list = $("#myList");
  list.innerHTML = r.reservations.length ? r.reservations.map(res => myCard(res, r.now)).join("") : `<p class="muted">${esc(t("my.empty"))}</p>`;
  if ("Notification" in window) $("#notifyBtn").textContent = t(Notification.permission === "granted" ? "my.notifyOn" : "my.notify");
  else $("#notifyBtn").hidden = true;
}
function myCard(r, now) {
  const freeLeft = minutesBetween(now, r.free_cancel_until);
  let extra = "";
  if (r.status === "booked") {
    extra = `
      <ul class="terms">
        <li class="warn">${esc(t("quote.arrive", { time: hm(r.arrive_by), refund: money(r.no_show_refund) }))}</li>
        <li>${esc(freeLeft > 0 ? t("my.freeLeft", { min: freeLeft }) : t("my.freeEnded"))}</li>
      </ul>
      <div class="btn-row">
        <button class="btn danger" data-cancel="${r.id}" data-spot="${esc(r.spot)}" data-refund="${r.refund_if_cancelled}">
          ${esc(r.refund_if_cancelled >= r.price ? t("my.cancelFull") : t("my.cancelHalf", { refund: money(r.refund_if_cancelled) }))}</button>
        <button class="btn ghost" data-qr="${esc(r.token)}">${esc(t("my.showQr"))}</button>
      </div>
      <div class="qr" hidden></div>`;
  } else if (r.status === "cancelled") extra = `<p>${esc(t("my.refunded", { refund: money(r.refund) }))}</p>`;
  else if (r.status === "no_show") extra = `<p class="badge no_show">${esc(t("my.noShow", { refund: money(r.refund) }))}</p>`;
  else if (r.arrival_at) extra = `<p>${esc(arrivalText(r.arrival_diff, r.start_at, r.arrival_at))}</p>`
    + (r.refund > 0 ? `<p>${esc(t("my.leftEarly", { refund: money(r.refund) }))}</p>` : "");
  return `<article class="card">
    <div class="row-between"><h2>${esc(r.spot)} · ${esc(fmtDate(r.start_at))}, ${hm(r.start_at)}–${hm(r.end_at)}</h2>
      <span class="badge ${r.status}">${esc(t("status." + r.status))}</span></div>
    <p><span class="plate">${esc(r.plate)}</span> · <span class="token">${esc(r.token)}</span> · <b>${money(r.price)} ₾</b></p>
    ${extra}</article>`;
}
function arrivalText(diff, start, arrival) {
  const v = { min: Math.abs(diff), start: hm(start), arrival: hm(arrival) };
  return diff < -5 ? t("gate.early", v) : diff > 5 ? t("gate.late", v) : t("gate.ontime", v);
}
$("#myList").addEventListener("click", async e => {
  const qrBtn = e.target.closest("[data-qr]");
  if (qrBtn) {
    const box = qrBtn.closest(".card").querySelector(".qr");
    box.innerHTML = qrSvg(qrText(qrBtn.dataset.qr)) || `<span class="token">${esc(qrBtn.dataset.qr)}</span>`;
    box.hidden = !box.hidden;
    return;
  }
  const b = e.target.closest("[data-cancel]");
  if (!b) return;
  const ok = await dialog({ title: t("cancel.title", { spot: b.dataset.spot }), body: `<p>${esc(t("cancel.body", { refund: money(b.dataset.refund) }))}</p>`,
    yes: t("cancel.yes"), no: t("cancel.no"), danger: true });
  if (!ok) return;
  try { await api(`/api/reservations/${b.dataset.cancel}/cancel`, { method: "POST", body: {} }); }
  catch (err) { alert(errText(err)); }
  loadMy();
  refreshReminders();
});
$("#notifyBtn").onclick = async () => {
  if (!("Notification" in window)) return;
  await Notification.requestPermission();
  loadMy();
};

async function refreshReminders() {
  let r;
  try { r = await api("/api/my"); } catch { return; }
  const due = r.reservations.find(x => x.reminder);
  const banner = $("#reminder");
  banner.hidden = !due;
  if (!due) return;
  const text = t("reminder", { start: hm(due.start_at), spot: due.spot, arrive: hm(due.arrive_by), refund: money(due.no_show_refund) });
  banner.innerHTML = `${esc(text)} <a href="#/my">${esc(t("reminder.cancel"))}</a>`;
  const key = "notified-" + due.id;
  if ("Notification" in window && Notification.permission === "granted" && !sessionStorage.getItem(key)) {
    sessionStorage.setItem(key, "1");
    new Notification(t("brand"), { body: text });
  }
}

// ---------- gate ----------
const gf = $("#gateForm");
function gateMsg(html) { $("#gateResult").innerHTML = html; }
async function loadGate(params) {
  const token = params.get("token");
  if (token) { gf.token.value = token; S.gateMethod = "qr"; }
  const lot = await api("/api/state");
  renderMap($("#gateMap"), lot, { pick: S.gatePick, path: S.gatePath || [] });
}
gf.photo.addEventListener("change", async () => {
  const file = gf.photo.files[0];
  if (!file) return;
  gateMsg(`<p>${esc(t("gate.reading"))}</p>`);
  try {
    const r = await api("/api/ocr", { method: "POST", raw: file });
    gf.plate.value = r.plate;
    S.gateMethod = "photo";
    gateMsg(`<p class="big">${esc(t("gate.read", { plate: r.plate }))}</p>`);
  } catch (e) { gateMsg(`<p><span class="badge late">${esc(errText(e))}</span></p>`); }
  gf.photo.value = "";
});
gf.plate.addEventListener("input", () => { S.gateMethod = "manual"; });
gf.addEventListener("submit", async e => {
  e.preventDefault();
  const act = e.submitter?.value || "entry";
  const body = { plate: gf.plate.value.trim(), token: gf.token.value.trim(), method: gf.token.value.trim() ? "qr" : S.gateMethod };
  try {
    const r = await api("/api/gate/" + act, { method: "POST", body });
    if (act === "entry") {
      S.gatePick = r.spot;
      S.gatePath = r.path || [];
      gateMsg(r.kind === "walk_in"
        ? `<p class="big">${esc(t("gate.walkin", { spot: r.spot, rate: money(r.rate_now) }))}</p>
           <div class="ticket confirm">
             <div class="qr">${qrSvg(qrText(r.ticket))}</div>
             <div>
               <p>${esc(t("gate.ticket"))}: <span class="token">${esc(r.ticket)}</span></p>
               <p>${esc(t("gate.ticketIn", { time: hm(r.arrival) }))} · <span class="plate">${esc(r.plate)}</span></p>
               <p>${esc(t("gate.ticketHint"))}</p>
             </div>
           </div>`
        : `<p class="big">${esc(t("gate.res", { spot: r.spot }))}</p>
           <p><span class="badge ${r.verdict === "late" ? "late" : "booked"}">${esc(arrivalText(r.diff_min, r.reserved_start, r.arrival))}</span></p>
           ${r.moved ? `<p>${esc(t("gate.moved"))}</p>` : ""}<p class="plate">${esc(r.plate)}</p>`);
    } else {
      S.gatePick = null;
      S.gatePath = [];
      gateMsg(`<p class="big">${esc(t("gate.exitDone", { plate: r.plate, spot: r.spot, min: r.minutes }))}</p>
        ${r.prepaid ? `<p>${esc(t("gate.prepaid"))}</p>
          ${r.early_fee + r.overstay_fee > 0 ? `<p>${esc(t("gate.extra", { early: money(r.early_fee), over: money(r.overstay_fee) }))}</p>` : ""}
          ${r.refund > 0 ? `<p class="big">${esc(t("gate.refund", { min: r.unused_min, refund: money(r.refund) }))}</p>` : ""}`
          : r.ticket ? `<p>${esc(t("gate.ticket"))}: <span class="token">${esc(r.ticket)}</span></p>` : ""}
        <p class="price">${esc(t("gate.fee", { fee: money(r.fee) }))}</p>
        ${r.fee > 0 ? `<div class="btn-row"><button class="btn" id="gatePay">${esc(t("quote.pay", { price: money(r.fee) }))}</button><span class="sim">${esc(t("quote.sim"))}</span></div>` : ""}`);
      const payBtn = $("#gatePay");
      if (payBtn) payBtn.onclick = () => { payBtn.replaceWith(Object.assign(document.createElement("p"), { className: "big", textContent: t("gate.paid") })); };
    }
    gf.token.value = "";
    loadGate(new URLSearchParams());
  } catch (err) { gateMsg(`<p><span class="badge late">${esc(errText(err))}</span></p>`); }
});
if ("BarcodeDetector" in window) {
  $("#scanBtn").hidden = false;
  $("#scanBtn").onclick = async () => {
    const video = $("#scanVideo");
    let stream;
    try { stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" } }); }
    catch { return; }
    video.srcObject = stream;
    video.hidden = false;
    await video.play();
    const detector = new BarcodeDetector({ formats: ["qr_code"] });
    const stop = () => { stream.getTracks().forEach(tr => tr.stop()); video.hidden = true; };
    const started = Date.now();
    const tick = async () => {
      const codes = await detector.detect(video).catch(() => []);
      if (codes.length) {
        const raw = codes[0].rawValue;
        gf.token.value = (raw.match(/token=([A-F0-9]{6})/i) || [, raw])[1].slice(0, 6).toUpperCase();
        S.gateMethod = "qr";
        return stop();
      }
      if (Date.now() - started > 30000) return stop();
      setTimeout(tick, 250);
    };
    tick();
  };
}

// ---------- dashboard ----------
function table(heads, rows) {
  if (!rows.length) return `<p class="muted">${esc(t("dash.none"))}</p>`;
  return `<table><thead><tr>${heads.map(h => `<th>${esc(t(h))}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}
const dm = iso => iso ? `${iso.slice(8, 10)}.${iso.slice(5, 7)} ${hm(iso)}` : "—";
async function loadDash() {
  const d = await api("/api/dashboard");
  $("#clockBox").hidden = $("#clockNote").hidden = !d.demo;
  $("#clockNow").textContent = fmtDT(d.now) + (d.clock_offset ? ` (+${d.clock_offset} min)` : "");
  const f = d.forecast_now;
  const kpi = (v, k) => `<div class="card kpi"><b>${v}</b><span>${esc(t(k))}</span></div>`;
  $("#kpis").innerHTML = kpi(d.counts.free, "kpi.free") + kpi(d.counts.occupied, "kpi.occupied") + kpi(d.counts.reserved, "kpi.reserved")
    + kpi(money(d.revenue_today), "kpi.revenue") + kpi(d.no_shows_today, "kpi.noshows") + kpi(d.expected_no_shows.toFixed(1), "kpi.expected")
    + kpi(`${Math.round(f.mean * 100)}% / ${Math.round(f.live * 100)}%`, "kpi.forecast");
  renderMap($("#dashMap"), d, { plates: true });
  $("#upcoming").innerHTML = table(["th.spot", "th.plate", "th.start", "th.risk"], d.upcoming.map(u => [
    esc(u.spot), `<span class="plate">${esc(u.plate)}</span>`, dm(u.start_at),
    `<span class="risk${u.no_show_risk > 0.4 ? " hi" : ""}"><i style="width:${Math.round(u.no_show_risk * 60)}px"></i>${Math.round(u.no_show_risk * 100)}%</span>`,
  ]));
  $("#arrivals").innerHTML = table(["th.spot", "th.plate", "th.booked", "th.diff"], d.arrivals.map(a => [
    esc(a.spot), `<span class="plate">${esc(a.plate)}</span>`, dm(a.start_at),
    `<span class="badge ${a.arrival_diff > 5 ? "late" : "booked"}">${esc(arrivalText(a.arrival_diff, a.start_at, a.arrival_at))}</span>`,
  ]));
  $("#movements").innerHTML = table(["th.plate", "th.spot", "th.in", "th.out", "th.fee"], d.movements.map(m => [
    `<span class="plate">${esc(m.plate)}</span>`, esc(m.spot), dm(m.entry_at), dm(m.exit_at), m.exit_at ? money(m.fee) + " ₾" : "—",
  ]));
}
$$("[data-clock]").forEach(b => {
  b.onclick = async () => {
    const v = b.dataset.clock;
    await api("/api/clock", { method: "POST", body: v === "reset" ? { reset: true } : { add_minutes: Number(v) } });
    S.lot = null;
    loadDash();
    refreshReminders();
  };
});

// ---------- assistant ----------
function addMsg(html, me) {
  const div = document.createElement("div");
  div.className = "msg" + (me ? " me" : "");
  div.innerHTML = html;
  $("#chatLog").append(div);
  $("#chatLog").scrollTop = $("#chatLog").scrollHeight;
  return div;
}
async function sendChat(text) {
  addMsg(esc(text), true);
  try {
    const r = await api("/api/chat", { method: "POST", body: { message: text, ...profileBody() } });
    const div = addMsg(esc(r.reply));
    if (r.action) {
      const b = document.createElement("button");
      b.className = "btn ghost";
      b.style.marginTop = "8px";
      b.textContent = r.action.type === "book" ? t("chat.book") : t("chat.open");
      b.onclick = () => {
        if (r.action.type === "book") { S.prefill = r.action; location.hash = "#/"; }
        else location.hash = r.action.href;
      };
      div.append(document.createElement("br"), b);
    }
  } catch (e) { addMsg(esc(errText(e))); }
}
function loadChat() {
  if (!$("#chatLog").children.length) addMsg(esc(t("chat.hello")));
  $("#chips").innerHTML = [1, 2, 3, 4].map(i => `<button type="button" class="btn ghost">${esc(t("chip." + i))}</button>`).join("");
}
$("#chips").addEventListener("click", e => { if (e.target.closest("button")) sendChat(e.target.textContent); });
$("#chatForm").addEventListener("submit", e => {
  e.preventDefault();
  const text = e.target.message.value.trim();
  if (text) sendChat(text);
  e.target.message.value = "";
});

// ---------- staff sign-in ----------
function setStaff(on) {
  S.staff = on;
  $$("[data-staff]").forEach(el => { el.hidden = !on; });
}
function loadStaff() {
  $("#staffError").hidden = true;
  $("#staffForm").password.focus();
}
$("#staffForm").addEventListener("submit", async e => {
  e.preventDefault();
  try {
    await api("/api/staff/login", { method: "POST", body: { password: e.target.password.value } });
    e.target.reset();
    setStaff(true);
    location.hash = S.afterLogin || "#/dashboard";
    S.afterLogin = null;
  } catch (err) {
    $("#staffError").textContent = errText(err);
    $("#staffError").hidden = false;
  }
});
$("#logoutBtn").onclick = async () => {
  await api("/api/staff/logout", { method: "POST", body: {} }).catch(() => {});
  setStaff(false);
  location.hash = "#/";
};

// ---------- router ----------
const VIEWS = { "": "book", pay: "pay", my: "my", gate: "gate", dashboard: "dashboard", assistant: "assistant", staff: "staff", privacy: "privacy", data: "data" };
const LOADERS = { book: loadBook, pay: loadPay, my: loadMy, gate: loadGate, dashboard: loadDash, assistant: loadChat, staff: loadStaff };
const STAFF_VIEWS = new Set(["gate", "dashboard"]);
let currentView = null;
function route() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const view = VIEWS[path] ?? "book";
  if (STAFF_VIEWS.has(view) && !S.staff) { S.afterLogin = location.hash; return location.replace("#/staff"); }
  if (view === "staff" && S.staff) return location.replace(S.afterLogin || "#/dashboard");
  $$("[data-view]").forEach(s => { s.hidden = s.dataset.view !== view; });
  $$("nav a").forEach(a => {
    if (a.getAttribute("href") === "#/" + (path in VIEWS ? path : "")) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  $("#nav").classList.remove("open");
  $("#menuBtn").setAttribute("aria-expanded", "false");
  if (currentView !== null && currentView !== view) { window.scrollTo(0, 0); $("#main").focus({ preventScroll: true }); }
  currentView = view;
  Promise.resolve(LOADERS[view]?.(new URLSearchParams(query || ""))).catch(e => console.error(e));
}
window.addEventListener("hashchange", route);

// keep live data fresh (map, dashboard, reminders) without touching what the user is typing
setInterval(() => {
  if (document.hidden) return;
  refreshReminders();
  if (currentView === "book") loadLot().catch(() => {});
  if (currentView === "dashboard") loadDash().catch(() => {});
  if (currentView === "my") loadMy().catch(() => {});
}, 30000);

applyTheme();
applyI18n();
api("/api/staff").then(r => setStaff(r.staff)).catch(() => {}).finally(route);
refreshReminders();
