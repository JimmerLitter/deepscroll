import test from "node:test";
import assert from "node:assert/strict";
import { compact, createStore, defaultState } from "../store.js";

class MemStorage {
  constructor(init = {}) { this.m = new Map(Object.entries(init)); }
  getItem(k) { return this.m.has(k) ? this.m.get(k) : null; }
  setItem(k, v) { this.m.set(k, String(v)); }
}
const DEFAULTS = { taste: { topic: {}, tag: {} }, seen: {}, likes: {}, saves: {}, pendingHoles: [], boosts: {} };

test("store corrupt storage -> defaults; import invalid throws and keeps state", () => {
  assert.deepEqual(defaultState(), DEFAULTS);
  assert.deepEqual(createStore(new MemStorage()).load(), DEFAULTS);
  assert.deepEqual(createStore(new MemStorage({ "deepscroll:v1": "{bad" })).load(), DEFAULTS);
  const mixed = createStore(new MemStorage({ "deepscroll:v1": '{"taste": 5, "seen": [1], "likes": {"a": 1}}' })).load();
  assert.deepEqual(mixed, { ...DEFAULTS, likes: { a: 1 } });

  const store = createStore(new MemStorage());
  const s = store.load();
  s.likes.a = 123;
  s.taste.topic.ee = 2;
  s.saves.a = { at: 123, card: { id: "a", title: "A" } };
  assert.equal(store.save(s), true);
  const backup = store.exportJson();
  assert.throws(() => store.importJson("not json"));
  assert.throws(() => store.importJson('{"state": {"taste": "nope"}}'));
  assert.throws(() => store.importJson('{"state": {"saves": {"x": 1}}}'));
  assert.deepEqual(store.load().likes, { a: 123 });

  store.save(defaultState());
  store.importJson(backup);
  assert.equal(store.load().taste.topic.ee, 2);
  assert.equal(store.load().saves.a.card.title, "A");
});

test("save survives a full or blocked storage", () => {
  const store = createStore({ getItem: () => null, setItem: () => { throw new Error("QuotaExceededError"); } });
  assert.equal(store.save(defaultState()), false);
});

test("compact keeps only live ids in seen and pendingHoles", () => {
  const s = { ...defaultState(), seen: { a: 1, gone: 1, "a#h0": 1 }, pendingHoles: ["a#h1", "gone#h0"], likes: { gone: 1 } };
  const out = compact(s, new Set(["a", "a#h0", "a#h1"]));
  assert.deepEqual(out.seen, { a: 1, "a#h0": 1 });
  assert.deepEqual(out.pendingHoles, ["a#h1"]);
  assert.deepEqual(out.likes, { gone: 1 });
});
