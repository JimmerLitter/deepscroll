// Deepscroll: renders the feed, learns taste on the phone, keeps working offline.
// Every piece of feed text goes into the page through textContent; links pass safeUrl first.
import { plainText, safeUrl, timeAgo } from "./util.js";
import { applyEvent, buildFeed, holeCards, insertHoles, mulberry32 } from "./rank.js";
import { compact, createStore } from "./store.js";

const $ = (sel) => document.querySelector(sel);
const BOOST_LABELS = { "-2": "Muted", "-1": "Less", 0: "Normal", 1: "More", 2: "Lots" };
const RECHECK_MS = 20 * 60 * 1000;
const SEEN_AFTER_MS = 1000;
const DWELL_MS = 6000;
const SKIP_MS = 1500;
const DOUBLE_TAP_MS = 260;

function pickStorage() {
  try {
    const s = window.localStorage;
    s.getItem("deepscroll:probe");
    return s;
  } catch {
    const m = new Map();
    return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => void m.set(k, String(v)) };
  }
}

const store = createStore(pickStorage());
let st = store.load();
let data = { fresh: [], deepcuts: [] };
let meta = null;
let feed = [];
let rendered = 0;
let byId = new Map();
let loadedAt = 0;
let feedDirty = false;
let sheetCard = null;
let sheetReturn = null;
const lessened = new Set();

const ui = {
  feed: $("#feed"),
  banner: $("#banner"),
  pill: $("#new-drop"),
  toast: $("#toast"),
  sheet: $("#sheet"),
  sheetBody: $("#sheet-body"),
  savedList: $("#saved-list"),
  savedEmpty: $("#saved-empty"),
  topics: $("#topic-list"),
  tasteNote: $("#taste-note"),
  reset: $("#reset-taste"),
  exportBtn: $("#export"),
  importFile: $("#import-file"),
  backupMsg: $("#backup-msg"),
  status: $("#status"),
  sources: $("#source-list"),
  install: $("#install-hint"),
  views: { saved: $("#view-saved"), settings: $("#view-settings") },
};

// ---------- small helpers ----------
function h(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else n.setAttribute(k, v === true ? "" : String(v));
  }
  for (const kid of kids) if (kid != null && kid !== false) n.append(kid);
  return n;
}

function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", `#i-${name}`);
  svg.append(use);
  return svg;
}

const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const isDeep = (card) => card.kind === "rabbit" || card.kind === "deepcut";

function topicOf(id) {
  const t = (meta?.topics || []).find((x) => x.id === id);
  return t || { id, label: !id || id === "other" ? "Other" : id, color: "#aab2c2" };
}

function agoPhrase(iso) {
  const t = timeAgo(iso);
  return !t ? "" : t === "now" ? "just now" : `${t} ago`;
}

let toastTimer = 0;
function toast(msg) {
  ui.toast.textContent = msg;
  ui.toast.classList.add("is-on");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => ui.toast.classList.remove("is-on"), 2200);
}

let saveTimer = 0;
function persist() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(flush, 250);
}
function flush() {
  clearTimeout(saveTimer);
  if (!store.save(st)) toast("Storage is full. Export a backup in Settings.");
}

// ---------- data ----------
async function getJson(name) {
  const res = await fetch(`data/${name}.json`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${name}.json: HTTP ${res.status}`);
  return { body: await res.json(), cached: res.headers.get("x-deepscroll-cache") === "1" };
}

async function load() {
  const results = await Promise.allSettled(["meta", "fresh", "deepcuts"].map(getJson));
  const [m, f, d] = results.map((r) => (r.status === "fulfilled" ? r.value : null));
  if (m && m.body && typeof m.body === "object") meta = m.body;
  const fresh = Array.isArray(f?.body) ? f.body : null;
  const deep = Array.isArray(d?.body) ? d.body : null;
  if (fresh) data.fresh = fresh;
  if (deep) data.deepcuts = deep;
  loadedAt = Date.now();
  if (fresh && deep) {
    st = compact(st, liveIds());
    persist();
  }
  const offline = results.some((r) => r.status === "rejected") || [m, f, d].some((x) => x && x.cached);
  return { ok: Boolean(fresh || deep), offline };
}

function liveIds() {
  const ids = new Set();
  for (const c of data.fresh) {
    ids.add(c.id);
    for (const x of holeCards(c)) ids.add(x.id);
  }
  for (const c of data.deepcuts) ids.add(c.id);
  return ids;
}

function indexCards() {
  byId = new Map();
  for (const s of Object.values(st.saves)) byId.set(s.card.id, s.card);
  for (const c of data.fresh) {
    byId.set(c.id, c);
    for (const x of holeCards(c)) byId.set(x.id, x);
  }
  for (const c of data.deepcuts) byId.set(c.id, c);
}

// ---------- rendering ----------
function sourceBits(card) {
  return [
    h("span", { class: "card__source", text: card.source || "" }),
    isDeep(card) ? null : h("span", { class: "card__time", text: timeAgo(card.published || card.added) }),
  ];
}

function imageFor(card) {
  const src = safeUrl(card.image);
  if (!src || !src.startsWith("https:")) return null;
  const fig = h("figure", { class: card.kind === "news" ? "card__figure" : "card__figure card__figure--plate" });
  const img = h("img", { src, alt: "", loading: "lazy", decoding: "async", referrerpolicy: "no-referrer" });
  img.addEventListener("error", () => fig.remove(), { once: true });
  fig.append(img);
  return fig;
}

const ACTS = [
  ["like", "heart"],
  ["save", "save"],
  ["less", "less"],
  ["share", "share"],
];

function actLabel(act, id) {
  if (act === "like") return st.likes[id] ? "Liked" : "Like";
  if (act === "save") return st.saves[id] ? "Saved" : "Save";
  if (act === "less") return lessened.has(id) ? "Noted" : "Less";
  return "Share";
}

function actionBar(card) {
  const bar = h("footer", { class: "card__actions" });
  for (const [act, ico] of ACTS) {
    const toggle = act === "like" || act === "save";
    const b = h("button", {
      class: `act act--${act}`,
      type: "button",
      "data-act": act,
      "data-for": card.id,
      "aria-label": act === "less" ? "Show less like this" : act[0].toUpperCase() + act.slice(1),
      "aria-pressed": toggle ? String(Boolean(act === "like" ? st.likes[card.id] : st.saves[card.id])) : null,
      disabled: act === "less" && lessened.has(card.id),
    }, icon(ico), h("span", { class: "act__label", text: actLabel(act, card.id) }));
    bar.append(b);
  }
  return bar;
}

function paint(id) {
  for (const b of document.querySelectorAll(`.act[data-for="${CSS.escape(id)}"]`)) {
    const act = b.dataset.act;
    if (act === "like" || act === "save") {
      b.setAttribute("aria-pressed", String(Boolean(act === "like" ? st.likes[id] : st.saves[id])));
    }
    if (act === "less") b.disabled = lessened.has(id);
    b.querySelector(".act__label").textContent = actLabel(act, id);
  }
}

function renderCard(card) {
  const topic = topicOf(card.topic);
  const deep = isDeep(card);
  const art = h("article", { class: deep ? "card card--deep" : "card", "data-id": card.id, tabindex: "0" });
  art.style.setProperty("--topic", topic.color);
  const chip = card.kind === "rabbit" ? "Rabbit hole" : card.kind === "deepcut" ? "Deep cut" : null;
  art.append(h("header", { class: "card__meta" },
    h("span", { class: "card__topic", text: topic.label }),
    chip && h("span", { class: "chip", text: chip }),
    ...sourceBits(card)));
  const fig = imageFor(card);
  if (fig) art.append(fig);

  const text = h("div", { class: "card__text" });
  if (deep) {
    text.append(h("h2", { class: "card__hook", text: card.title }));
    if (card.hook) text.append(h("p", { class: "card__lede", text: card.hook }));
    if (card.body) text.append(h("p", { class: "card__body", text: card.body }));
    if (card.kind === "rabbit" && card.parentTitle) text.append(h("p", { class: "card__from", text: `Background for: ${card.parentTitle}` }));
    const go = safeUrl(card.url);
    if (go) text.append(h("a", { class: "card__link", href: go, target: "_blank", rel: "noopener noreferrer", text: `Go deeper on ${card.source || "the source"}` }));
  } else {
    text.append(h("h2", { class: "card__hook", text: card.hook || card.title }));
    if (card.why) text.append(h("p", { class: "card__why" }, h("span", { class: "card__lead", text: "Why it matters: " }), card.why));
    if (card.tags?.length) text.append(h("p", { class: "card__tags" }, ...card.tags.map((t) => h("span", { text: t }))));
  }
  art.append(text, actionBar(card));
  return art;
}

function renderDivider(index) {
  const more = feed.slice(index + 1).some((e) => e.type === "card");
  return h("article", { class: "card card--divider", tabindex: "0" },
    h("h2", { class: "big-title", text: "Caught up on today's drops" }),
    h("p", { text: more ? "Next: rabbit holes from cards you liked, then deep cuts." : "That's everything for now. New cards land after the next run." }));
}

function messageCard(title, text, retry) {
  return h("article", { class: "card card--empty" },
    h("h2", { class: "big-title", text: title }),
    h("p", { text }),
    retry ? h("div", { class: "row" }, retryButton()) : null);
}

function retryButton() {
  const b = h("button", { class: "button", type: "button", text: "Try again" });
  b.addEventListener("click", () => boot(false));
  return b;
}

function renderEntry(entry, index) {
  return entry.type === "divider" ? renderDivider(index) : renderCard(entry.card);
}

function renderMore(n) {
  const end = Math.min(feed.length, rendered + n);
  const frag = document.createDocumentFragment();
  const made = [];
  for (let i = rendered; i < end; i++) {
    const node = renderEntry(feed[i], i);
    made.push(node);
    frag.append(node);
  }
  ui.feed.append(frag);
  rendered = end;
  for (const node of made) io.observe(node);
}

function startFeed() {
  indexCards();
  const seed = (Date.now() ^ Math.floor(Math.random() * 2 ** 31)) >>> 0;
  feed = buildFeed(data, st, Date.now(), mulberry32(seed));
  rendered = 0;
  activeArt = null;
  io.disconnect();
  ui.feed.replaceChildren();
  ui.feed.scrollTop = 0;
  if (!data.fresh.length && !data.deepcuts.length) {
    ui.feed.append(messageCard("No cards yet", emptyText(), false));
    return;
  }
  renderMore(12);
}

function emptyText() {
  const note = meta?.note || "";
  if (/api key/i.test(note)) return "The feed needs an AI key: add GEMINI_API_KEY to the repo's Actions secrets.";
  return "The first drop lands after the next scheduled run.";
}

// ---------- seen, dwell and skip ----------
const seenTimers = new Map();
const judged = new Set();
let activeArt = null;
let activeSince = 0;
let pausedAt = 0;

const io = new IntersectionObserver((entries) => {
  for (const en of entries) {
    const art = en.target;
    const id = art.dataset.id;
    if (en.isIntersecting && en.intersectionRatio >= 0.6) {
      if (id && !st.seen[id] && !seenTimers.has(id)) {
        seenTimers.set(id, setTimeout(() => {
          seenTimers.delete(id);
          st.seen[id] = Date.now();
          persist();
        }, SEEN_AFTER_MS));
      }
      setActive(art);
    } else if (id && seenTimers.has(id)) {
      clearTimeout(seenTimers.get(id));
      seenTimers.delete(id);
    }
  }
}, { root: ui.feed, threshold: [0, 0.6] });

function setActive(art) {
  if (art === activeArt) return;
  const now = performance.now();
  if (activeArt) judge(activeArt.dataset.id, now - activeSince);
  activeArt = art;
  activeSince = now;
  const i = Array.prototype.indexOf.call(ui.feed.children, art);
  if (i >= rendered - 5) renderMore(10);
}

function judge(id, ms) {
  const card = id && byId.get(id);
  if (!card || judged.has(id)) return;
  const event = ms > DWELL_MS ? "dwell" : ms < SKIP_MS ? "skip" : null;
  if (!event) return;
  judged.add(id);
  st.taste = applyEvent(st.taste, card, event);
  persist();
}

function pauseClock() {
  if (!pausedAt) pausedAt = performance.now();
}
function resumeClock() {
  if (pausedAt) activeSince += performance.now() - pausedAt;
  pausedAt = 0;
}

// ---------- actions ----------
function setLike(card, on) {
  if (Boolean(st.likes[card.id]) === on) return;
  if (on) {
    st.likes[card.id] = Date.now();
    st.taste = applyEvent(st.taste, card, "like");
    queueHoles(card);
  } else {
    delete st.likes[card.id];
  }
  persist();
  paint(card.id);
}

function queueHoles(card) {
  const holes = holeCards(card).filter((x) => !st.seen[x.id]);
  if (!holes.length) return;
  for (const x of holes) {
    byId.set(x.id, x);
    if (!st.pendingHoles.includes(x.id)) st.pendingHoles.push(x.id);
  }
  const idx = feed.findIndex((e) => e.card && e.card.id === card.id);
  if (idx < 0) {
    toast(holes.length === 1 ? "1 rabbit hole queued" : `${holes.length} rabbit holes queued`);
    return;
  }
  const before = new Set(feed.filter((e) => e.card).map((e) => e.card.id));
  const next = insertHoles(feed, idx, card, st);
  next.forEach((e, j) => {
    if (!e.card || before.has(e.card.id) || j > rendered) return;
    const node = renderEntry(e, j);
    ui.feed.insertBefore(node, ui.feed.children[j] || null);
    rendered += 1;
    io.observe(node);
  });
  feed = next;
}

function toggleSave(card) {
  if (st.saves[card.id]) {
    delete st.saves[card.id];
    toast("Removed from Saved");
  } else {
    st.saves[card.id] = { at: Date.now(), card: structuredClone(card) };
    st.taste = applyEvent(st.taste, card, "save");
    toast("Saved");
  }
  persist();
  paint(card.id);
  if (!ui.views.saved.hidden) renderSaved();
}

function less(card) {
  if (lessened.has(card.id)) return;
  lessened.add(card.id);
  st.taste = applyEvent(st.taste, card, "less");
  persist();
  paint(card.id);
  toast("Got it. Fewer cards like this.");
  const art = cardNode(card.id);
  if (art && art === activeArt && art.nextElementSibling) {
    setTimeout(() => art.nextElementSibling.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" }), 350);
  }
}

async function share(card) {
  const url = safeUrl(card.url);
  const text = plainText(card.hook || card.title || "");
  if (navigator.share) {
    try {
      await navigator.share({ title: plainText(card.title || "Deepscroll"), text, url: url || undefined });
    } catch {
      /* the share sheet was closed */
    }
    return;
  }
  try {
    await navigator.clipboard.writeText(url || text);
    toast("Link copied");
  } catch {
    toast("Couldn't copy the link");
  }
}

function act(kind, card) {
  if (kind === "like") setLike(card, !st.likes[card.id]);
  else if (kind === "save") toggleSave(card);
  else if (kind === "less") less(card);
  else if (kind === "share") share(card);
}

function cardNode(id) {
  return ui.feed.querySelector(`.card[data-id="${CSS.escape(id)}"]`);
}

function burst(art, e) {
  const r = art.getBoundingClientRect();
  const b = h("div", { class: "burst", "aria-hidden": "true" }, icon("heart"));
  b.style.left = `${(e.clientX || r.left + r.width / 2) - r.left}px`;
  b.style.top = `${(e.clientY || r.top + r.height / 2) - r.top}px`;
  art.append(b);
  setTimeout(() => b.remove(), 800);
}

let tapTimer = 0;
let tapArt = null;
ui.feed.addEventListener("click", (e) => {
  if (e.target.closest("a")) return;
  const art = e.target.closest(".card");
  const card = art && byId.get(art.dataset.id);
  if (!card) return;
  const btn = e.target.closest("button[data-act]");
  if (btn) {
    act(btn.dataset.act, card);
    return;
  }
  if (tapTimer && tapArt === art) {
    clearTimeout(tapTimer);
    tapTimer = 0;
    tapArt = null;
    setLike(card, true);
    burst(art, e);
    return;
  }
  clearTimeout(tapTimer);
  tapArt = art;
  tapTimer = setTimeout(() => {
    tapTimer = 0;
    tapArt = null;
    openSheet(card, art);
  }, DOUBLE_TAP_MS);
});

ui.feed.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || !e.target.classList.contains("card")) return;
  const card = byId.get(e.target.dataset.id);
  if (card) openSheet(card, e.target);
});

// ---------- sheet ----------
function openSheet(card, from) {
  const topic = topicOf(card.topic);
  const deep = isDeep(card);
  ui.sheet.style.setProperty("--topic", topic.color);
  const body = ui.sheetBody;
  body.replaceChildren(
    h("p", { class: "sheet__meta" }, h("span", { class: "card__topic", text: topic.label }), ...sourceBits(card)),
    h("h2", { class: "sheet__title", id: "sheet-title", text: card.title || card.hook || "" }),
  );
  if (deep) {
    if (card.hook) body.append(h("p", { class: "sheet__lede", text: card.hook }));
    if (card.body) body.append(h("p", { class: "sheet__text", text: card.body }));
    if (card.parentTitle) body.append(h("p", { class: "sheet__note", text: `Background for: ${card.parentTitle}` }));
  } else {
    const sameAsTitle = (card.hook || "").trim().toLowerCase() === (card.title || "").trim().toLowerCase();
    if (card.hook && !sameAsTitle) body.append(h("p", { class: "sheet__lede", text: card.hook }));
    if (card.details) body.append(h("p", { class: "sheet__text", text: card.details }));
    if (card.why) body.append(h("p", { class: "sheet__why" }, h("span", { class: "card__lead", text: "Why it matters: " }), card.why));
    const holes = holeCards(card);
    if (holes.length) {
      body.append(h("h3", { class: "sheet__h", text: "Go deeper" }));
      body.append(h("ul", { class: "holes" }, ...holes.map((x) => {
        const link = safeUrl(x.url);
        return h("li", { class: "hole" },
          h("p", { class: "hole__title", text: x.title }),
          x.hook ? h("p", { class: "hole__hook", text: x.hook }) : null,
          link ? h("a", { class: "hole__link", href: link, target: "_blank", rel: "noopener noreferrer", text: `Read on ${x.source || "the web"}` }) : null);
      })));
    }
  }
  body.append(actionBar(card));
  const src = safeUrl(card.url);
  if (src) {
    body.append(h("a", {
      class: "button button--primary",
      href: src,
      target: "_blank",
      rel: "noopener noreferrer",
      text: deep ? `Read on ${card.source || "the source"}` : "Read source",
    }));
  }
  sheetCard = card;
  sheetReturn = from || document.activeElement;
  ui.sheet.hidden = false;
  ui.sheet.querySelector(".sheet__panel").scrollTop = 0;
  requestAnimationFrame(() => ui.sheet.classList.add("is-open"));
  ui.sheet.querySelector(".sheet__close").focus({ preventScroll: true });
}

function closeSheet() {
  if (ui.sheet.hidden) return;
  ui.sheet.classList.remove("is-open");
  sheetCard = null;
  setTimeout(() => {
    if (!ui.sheet.classList.contains("is-open")) ui.sheet.hidden = true;
  }, reducedMotion() ? 0 : 240);
  if (sheetReturn && document.contains(sheetReturn)) sheetReturn.focus({ preventScroll: true });
}

ui.sheet.addEventListener("click", (e) => {
  if (e.target.closest("[data-close]")) {
    closeSheet();
    return;
  }
  const b = e.target.closest("button[data-act]");
  if (!b || !sheetCard) return;
  const card = sheetCard;
  if (b.dataset.act === "less") closeSheet();
  act(b.dataset.act, card);
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeSheet();
});

// ---------- tabs ----------
let tab = "feed";
function showTab(name) {
  if (name === tab) return;
  closeSheet();
  if (tab === "feed") pauseClock();
  tab = name;
  for (const [k, v] of Object.entries(ui.views)) v.hidden = k !== name;
  for (const b of document.querySelectorAll(".tab")) b.setAttribute("aria-current", b.dataset.tab === name ? "page" : "false");
  if (name === "saved") renderSaved();
  if (name === "settings") renderSettings();
  if (name === "feed") {
    if (feedDirty) {
      feedDirty = false;
      startFeed();
    }
    resumeClock();
  }
}
for (const b of document.querySelectorAll(".tab")) b.addEventListener("click", () => showTab(b.dataset.tab));

function renderSaved() {
  const items = Object.values(st.saves).sort((a, b) => b.at - a.at);
  ui.savedList.replaceChildren(...items.map(({ at, card }) => {
    const topic = topicOf(card.topic);
    const btn = h("button", { class: "saved__item", type: "button", "data-id": card.id },
      h("span", { class: "saved__topic", text: topic.label }),
      h("span", { class: "saved__title", text: card.hook || card.title || "" }),
      h("span", { class: "saved__meta", text: [card.source, `saved ${agoPhrase(new Date(at).toISOString())}`].filter(Boolean).join(", ") }));
    btn.style.setProperty("--topic", topic.color);
    return h("li", {}, btn);
  }));
  ui.savedEmpty.hidden = items.length > 0;
}

ui.savedList.addEventListener("click", (e) => {
  const b = e.target.closest(".saved__item");
  const saved = b && st.saves[b.dataset.id];
  if (saved) openSheet(byId.get(saved.card.id) || saved.card, b);
});

// ---------- settings ----------
function renderSettings() {
  const topics = meta?.topics || [];
  ui.topics.replaceChildren(...topics.map((t) => {
    const v = st.boosts[t.id] || 0;
    const id = `boost-${t.id}`;
    const out = h("output", { class: "topic__value", for: id, text: BOOST_LABELS[v] });
    const input = h("input", { id, type: "range", min: "-2", max: "2", step: "1", value: String(v), "aria-valuetext": BOOST_LABELS[v] });
    input.addEventListener("input", () => {
      const n = Number(input.value);
      if (n) st.boosts[t.id] = n;
      else delete st.boosts[t.id];
      out.textContent = BOOST_LABELS[n];
      input.setAttribute("aria-valuetext", BOOST_LABELS[n]);
      feedDirty = true;
      persist();
    });
    const row = h("li", { class: "topic" }, h("label", { class: "topic__name", for: id, text: t.label }), out, input);
    row.style.setProperty("--topic", t.color);
    return row;
  }));
  if (!topics.length) ui.topics.append(h("li", { class: "note", text: "Topics show up after the first drop." }));

  const likes = Object.keys(st.likes).length;
  const saves = Object.keys(st.saves).length;
  ui.tasteNote.textContent = `Learned from ${likes} like${likes === 1 ? "" : "s"}, ${saves} save${saves === 1 ? "" : "s"}, and how long you stay on each card.`;

  const rows = [];
  if (meta?.generated_at) rows.push(`Updated ${agoPhrase(meta.generated_at)}`);
  rows.push(`${data.fresh.length} fresh cards and ${data.deepcuts.length} deep cuts on this phone`);
  if (meta?.llm?.used?.length) rows.push(`Cards written by ${meta.llm.used.join(", ")}`);
  for (const [name, why] of Object.entries(meta?.llm?.exhausted || {})) rows.push(`${name}: ${why}`);
  if (meta?.note) rows.push(meta.note);
  ui.status.replaceChildren(...rows.map((r) => h("li", { text: r })));

  const sources = Object.entries(meta?.sources || {}).sort(([a], [b]) => a.localeCompare(b));
  ui.sources.replaceChildren(...sources.map(([name, s]) => h("li", { class: s.ok ? "src" : "src src--bad" },
    h("span", { text: name }),
    h("span", { class: "src__state", text: s.ok ? `${s.items} items` : `failed: ${s.error || "error"}` }))));

  const standalone = navigator.standalone === true || matchMedia("(display-mode: standalone)").matches;
  ui.install.hidden = standalone;
}

let resetArmed = 0;
ui.reset.addEventListener("click", () => {
  if (!resetArmed) {
    ui.reset.textContent = "Tap again to reset";
    resetArmed = setTimeout(() => {
      resetArmed = 0;
      ui.reset.textContent = "Reset taste";
    }, 4000);
    return;
  }
  clearTimeout(resetArmed);
  resetArmed = 0;
  ui.reset.textContent = "Reset taste";
  st.taste = { topic: {}, tag: {} };
  judged.clear();
  feedDirty = true;
  persist();
  toast("Taste reset. Likes and saves are kept.");
});

ui.exportBtn.addEventListener("click", async () => {
  flush();
  const name = `deepscroll-backup-${new Date().toISOString().slice(0, 10)}.json`;
  const file = new File([store.exportJson()], name, { type: "application/json" });
  if (navigator.canShare && navigator.canShare({ files: [file] })) {
    try {
      await navigator.share({ files: [file], title: name });
      ui.backupMsg.textContent = "Backup exported.";
    } catch {
      /* the share sheet was closed */
    }
    return;
  }
  const a = h("a", { href: URL.createObjectURL(file), download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  ui.backupMsg.textContent = `Downloaded ${name}.`;
});

ui.importFile.addEventListener("change", async () => {
  const f = ui.importFile.files && ui.importFile.files[0];
  if (!f) return;
  try {
    clearTimeout(saveTimer);
    st = store.importJson(await f.text());
    indexCards();
    feedDirty = true;
    renderSettings();
    ui.backupMsg.textContent = "Backup imported.";
  } catch (err) {
    ui.backupMsg.textContent = err.message;
  }
  ui.importFile.value = "";
});

// ---------- freshness and offline ----------
function showBanner(offline) {
  ui.banner.textContent = "Offline. Showing cards from your last visit.";
  ui.banner.hidden = !offline;
}

async function checkForNewDrop() {
  if (Date.now() - loadedAt < RECHECK_MS) return;
  try {
    const { body, cached } = await getJson("meta");
    loadedAt = Date.now();
    if (!cached && body?.generated_at && body.generated_at !== meta?.generated_at) ui.pill.hidden = false;
  } catch {
    /* still offline */
  }
}

ui.pill.addEventListener("click", async () => {
  ui.pill.hidden = true;
  flush();
  const r = await load();
  showBanner(r.offline && r.ok);
  startFeed();
});

document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    flush();
    pauseClock();
  } else {
    if (tab === "feed") resumeClock();
    checkForNewDrop();
  }
});
window.addEventListener("pagehide", flush);
window.addEventListener("online", () => {
  loadedAt = 0;
  checkForNewDrop();
});

// ---------- start ----------
async function boot(first = true) {
  if (first && "serviceWorker" in navigator) {
    navigator.serviceWorker.register("sw.js", { updateViaCache: "none" }).catch(() => {});
  }
  const r = await load();
  showBanner(r.offline && r.ok);
  if (!r.ok) {
    indexCards();
    ui.feed.replaceChildren(messageCard("Can't load the feed", "Check your connection, then try again.", true));
    return;
  }
  startFeed();
}

boot();
