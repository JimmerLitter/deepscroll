// Taste model and feed ordering. Pure functions: the UI owns state and storage.

export const WEIGHTS = { like: 1, save: 1.5, dwell: 0.3, skip: -0.2, less: -1.5 };
export const EXPLORE = 0.15;
export const DECAY = 0.995;
const FRESH_HOURS = 36;
const FRESH_DECAY_HOURS = 72;
const DEEP_BASE = 0.7;
const TASTE_SCALE = 5;
const BOOST_STEP = 0.15; // per slider step; topic boost runs -2 (muted) .. +2
export const MUTED = -2;
const FORGET_BELOW = 0.01;

export function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function decayed(m) {
  const out = {};
  for (const [k, v] of Object.entries(m || {})) {
    const d = v * DECAY;
    if (Math.abs(d) >= FORGET_BELOW) out[k] = d;
  }
  return out;
}

export function applyEvent(taste, card, event) {
  const src = taste || { topic: {}, tag: {} };
  const w = WEIGHTS[event];
  if (w === undefined || !card) return { topic: { ...src.topic }, tag: { ...src.tag } };
  const out = { topic: decayed(src.topic), tag: decayed(src.tag) };
  if (card.topic) out.topic[card.topic] = (out.topic[card.topic] || 0) + w;
  for (const t of new Set(card.tags || [])) out.tag[t] = (out.tag[t] || 0) + w;
  return out;
}

export function affinity(taste, card, boosts) {
  const topics = (taste && taste.topic) || {};
  const tagW = (taste && taste.tag) || {};
  const tags = card.tags || [];
  const tagMean = tags.length ? tags.reduce((s, g) => s + (tagW[g] || 0), 0) / tags.length : 0;
  let a = 1 + 0.5 * Math.tanh(((topics[card.topic] || 0) + tagMean) / TASTE_SCALE);
  a += BOOST_STEP * Math.max(-1, Math.min(2, (boosts || {})[card.topic] || 0));
  return Math.min(1.5, Math.max(0.5, a));
}

export function holeCards(card) {
  return (card.rabbit_holes || []).map((h, i) => ({
    id: `${card.id}#h${i}`,
    kind: "rabbit",
    parentId: card.id,
    parentTitle: card.title || "",
    topic: card.topic,
    tags: card.tags || [],
    title: h.title,
    hook: h.hook,
    body: h.body,
    url: h.url,
    image: h.image || null,
    source: h.source || "",
  }));
}

function byScoreThenId(a, b) {
  return b.s - a.s || (a.c.id < b.c.id ? -1 : a.c.id > b.c.id ? 1 : 0);
}

// Best-first, except that each slot has an EXPLORE chance of taking a random remaining card.
function ordered(items, scoreFn, rng) {
  const ranked = items.map((c) => ({ c, s: scoreFn(c) })).sort(byScoreThenId).map((x) => x.c);
  const out = [];
  while (ranked.length) {
    const i = rng() < EXPLORE ? Math.min(ranked.length - 1, Math.floor(rng() * ranked.length)) : 0;
    out.push(ranked.splice(i, 1)[0]);
  }
  return out;
}

export function buildFeed(data, st, now, rng = Math.random) {
  const nowMs = now instanceof Date ? now.getTime() : now;
  const seen = st.seen || {};
  const boosts = st.boosts || {};
  const visible = (c) => c && c.id && !seen[c.id] && (boosts[c.topic] || 0) > MUTED;
  const aff = (c) => affinity(st.taste, c, boosts);
  const ageH = (c) => {
    const t = Date.parse(c.added);
    return Number.isNaN(t) ? Infinity : Math.max(0, (nowMs - t) / 3.6e6);
  };

  const fresh = (data.fresh || []).filter(visible);
  const recent = fresh.filter((c) => ageH(c) <= FRESH_HOURS);
  const older = fresh.filter((c) => ageH(c) > FRESH_HOURS);

  const holes = new Map();
  for (const c of data.fresh || []) for (const h of holeCards(c)) holes.set(h.id, h);
  const queued = new Set();
  const rabbit = [];
  for (const id of st.pendingHoles || []) {
    const h = holes.get(id);
    if (h && visible(h) && !queued.has(id)) {
      queued.add(id);
      rabbit.push(h);
    }
  }

  const deep = [...(data.deepcuts || []).filter(visible), ...older];
  const entry = (section) => (card) => ({ type: "card", card, section });
  return [
    ...ordered(recent, (c) => ((c.score || 0) / 10) * aff(c) * Math.exp(-ageH(c) / FRESH_DECAY_HOURS), rng).map(entry("fresh")),
    { type: "divider" },
    ...rabbit.map(entry("rabbit")),
    ...ordered(deep, (c) => (typeof c.score === "number" ? c.score / 10 : DEEP_BASE) * aff(c), rng).map(entry("deep")),
  ];
}

export function insertHoles(feed, index, card, st) {
  const present = new Set(feed.filter((e) => e.card).map((e) => e.card.id));
  const seen = (st && st.seen) || {};
  const out = feed.slice();
  let pos = index + 2;
  for (const h of holeCards(card)) {
    if (present.has(h.id) || seen[h.id]) continue;
    out.splice(Math.min(pos, out.length), 0, { type: "card", card: h, section: "rabbit" });
    pos += 1;
  }
  return out;
}
