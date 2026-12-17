import test from "node:test";
import assert from "node:assert/strict";
import { affinity, applyEvent, buildFeed, holeCards, insertHoles, mulberry32 } from "../rank.js";

const NOW = Date.parse("2026-12-17T12:00:00Z");
const hoursAgo = (h) => new Date(NOW - h * 3600e3).toISOString();
const emptyTaste = () => ({ topic: {}, tag: {} });
const card = (id, o = {}) => ({ id, kind: "paper", topic: "ai", tags: ["x"], score: 7, added: hoursAgo(1), rabbit_holes: [], ...o });
const hole = (t) => ({ title: t, hook: "h", body: "b", url: "https://en.wikipedia.org/wiki/" + t, source: "Wikipedia", image: null });
const st = (o = {}) => ({ seen: {}, pendingHoles: [], taste: emptyTaste(), boosts: {}, ...o });
const noExplore = () => 0.99;
const ids = (feed) => feed.map((e) => (e.type === "divider" ? "|" : e.card.id));

test("applyEvent weights", () => {
  const c = card("a", { topic: "ee", tags: ["gan", "power"] });
  assert.deepEqual(applyEvent(emptyTaste(), c, "like"), { topic: { ee: 1 }, tag: { gan: 1, power: 1 } });
  assert.equal(applyEvent(emptyTaste(), c, "less").topic.ee, -1.5);
  assert.equal(applyEvent(emptyTaste(), c, "save").tag.gan, 1.5);
  assert.equal(applyEvent(applyEvent(emptyTaste(), c, "like"), c, "like").topic.ee, 1 * 0.995 + 1);
  const base = emptyTaste();
  applyEvent(base, c, "like");
  assert.deepEqual(base, emptyTaste());
  assert.deepEqual(applyEvent(emptyTaste(), c, "bogus"), emptyTaste());
});

test("affinity clamped", () => {
  const c = card("a", { topic: "ee", tags: ["gan"] });
  assert.equal(affinity(emptyTaste(), c, {}), 1);
  assert.equal(affinity({ topic: { ee: 1e6 }, tag: { gan: 1e6 } }, c, {}), 1.5);
  assert.equal(affinity({ topic: { ee: -1e6 }, tag: { gan: -1e6 } }, c, {}), 0.5);
  const liked = affinity({ topic: { ee: 2 }, tag: {} }, c, {});
  assert.ok(liked > 1 && liked < 1.5);
  const boosted = affinity(emptyTaste(), c, { ee: 1 });
  assert.ok(boosted > 1 && affinity(emptyTaste(), c, { ee: 2 }) > boosted);
  assert.ok(affinity(emptyTaste(), c, { ee: -1 }) < 1);
});

test("holeCards", () => {
  const p = card("p", { topic: "ee", tags: ["gan"], title: "Parent", rabbit_holes: [hole("Tokamak"), hole("Divertor")] });
  const hs = holeCards(p);
  assert.deepEqual(hs.map((h) => h.id), ["p#h0", "p#h1"]);
  assert.equal(hs[0].kind, "rabbit");
  assert.equal(hs[0].parentId, "p");
  assert.equal(hs[0].topic, "ee");
  assert.deepEqual(hs[0].tags, ["gan"]);
  assert.equal(hs[1].title, "Divertor");
});

test("buildFeed order", () => {
  const data = {
    fresh: [
      card("f-low", { score: 6 }),
      card("f-high", { score: 9 }),
      card("f-seen", { score: 10 }),
      card("f-old", { score: 9.5, added: hoursAgo(40) }),
      card("liked", { score: 8, added: hoursAgo(50), rabbit_holes: [hole("A"), hole("B")] }),
    ],
    deepcuts: [{ id: "dc:1", kind: "deepcut", topic: "ai", tags: ["x"], title: "D1" }],
  };
  const s = st({ seen: { "f-seen": 1, liked: 1, "liked#h0": 1 }, pendingHoles: ["liked#h0", "liked#h1"] });
  const feed = buildFeed(data, s, NOW, noExplore);
  assert.deepEqual(ids(feed), ["f-high", "f-low", "|", "liked#h1", "f-old", "dc:1"]);
  assert.deepEqual(feed.map((e) => e.section ?? "|"), ["fresh", "fresh", "|", "rabbit", "deep", "deep"]);
});

test("buildFeed: -2 mutes a topic, -1 only ranks it lower", () => {
  const data = { fresh: [card("a", { topic: "ai" }), card("b", { topic: "ee" })], deepcuts: [] };
  assert.deepEqual(ids(buildFeed(data, st({ boosts: { ai: -2 } }), NOW, noExplore)), ["b", "|"]);
  assert.deepEqual(ids(buildFeed(data, st({ boosts: { ai: -1 } }), NOW, noExplore)), ["b", "a", "|"]);
});

test("buildFeed deterministic with seed", () => {
  const fresh = Array.from({ length: 30 }, (_, i) => card("c" + i, { score: 5 + (i % 5) }));
  const deepcuts = Array.from({ length: 30 }, (_, i) => ({ id: "dc:" + i, kind: "deepcut", topic: "ai", tags: [] }));
  const order = (seed) => ids(buildFeed({ fresh, deepcuts }, st(), NOW, mulberry32(seed)));
  assert.deepEqual(order(42), order(42));
  assert.notDeepEqual(order(42), order(7));
  assert.equal(new Set(order(42)).size, 61);
});

test("insertHoles after like", () => {
  const p = card("p", { rabbit_holes: [hole("A"), hole("B"), hole("C")] });
  const feed = ["a", "b", "c", "d", "e"].map((id) => ({ type: "card", card: card(id), section: "fresh" }));
  feed.splice(1, 0, { type: "card", card: p, section: "fresh" });
  const s = st({ seen: { "p#h2": 1 } });
  const once = insertHoles(feed, 1, p, s);
  assert.deepEqual(ids(once), ["a", "p", "b", "p#h0", "p#h1", "c", "d", "e"]);
  assert.equal(once[3].section, "rabbit");
  assert.deepEqual(ids(insertHoles(once, 1, p, s)), ids(once));
  assert.equal(feed.length, 6);
  assert.deepEqual(ids(insertHoles(feed.slice(0, 2), 1, p, st())), ["a", "p", "p#h0", "p#h1", "p#h2"]);
});
