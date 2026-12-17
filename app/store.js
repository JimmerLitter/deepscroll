// Everything the phone remembers, in one localStorage key. Loading never throws; importing is strict.

const KEY = "deepscroll:v1";

export function defaultState() {
  return { taste: { topic: {}, tag: {} }, seen: {}, likes: {}, saves: {}, pendingHoles: [], boosts: {} };
}

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const isNumMap = (v) => isObj(v) && Object.values(v).every((x) => typeof x === "number" && Number.isFinite(x));

// Returns [state with every valid field kept and bad ones defaulted, names of bad fields].
function check(s) {
  const out = defaultState();
  if (!isObj(s)) return [out, ["state"]];
  const bad = [];
  if ("taste" in s) {
    const t = s.taste;
    if (isObj(t) && isNumMap(t.topic ?? {}) && isNumMap(t.tag ?? {})) out.taste = { topic: { ...t.topic }, tag: { ...t.tag } };
    else bad.push("taste");
  }
  for (const k of ["seen", "likes", "boosts"]) {
    if (!(k in s)) continue;
    if (isNumMap(s[k])) out[k] = { ...s[k] };
    else bad.push(k);
  }
  if ("saves" in s) {
    const ok = isObj(s.saves) && Object.values(s.saves).every((v) => isObj(v) && isObj(v.card) && typeof v.card.id === "string");
    if (ok) out.saves = structuredClone(s.saves);
    else bad.push("saves");
  }
  if ("pendingHoles" in s) {
    if (Array.isArray(s.pendingHoles) && s.pendingHoles.every((x) => typeof x === "string")) out.pendingHoles = [...s.pendingHoles];
    else bad.push("pendingHoles");
  }
  return [out, bad];
}

export function createStore(storage) {
  function load() {
    let raw = null;
    try {
      raw = storage.getItem(KEY);
    } catch {
      return defaultState();
    }
    if (raw == null) return defaultState();
    try {
      return check(JSON.parse(raw))[0];
    } catch {
      return defaultState();
    }
  }

  function save(state) {
    try {
      storage.setItem(KEY, JSON.stringify(state));
      return true;
    } catch {
      return false;
    }
  }

  function exportJson() {
    return JSON.stringify({ app: "deepscroll", version: 1, exportedAt: new Date().toISOString(), state: load() });
  }

  function importJson(text) {
    let parsed;
    try {
      parsed = JSON.parse(text);
    } catch {
      throw new Error("That file isn't a Deepscroll backup (not JSON).");
    }
    if (!isObj(parsed) || !isObj(parsed.state)) throw new Error("That file isn't a Deepscroll backup.");
    const [state, bad] = check(parsed.state);
    if (bad.length) throw new Error(`Backup is damaged (${bad.join(", ")}); nothing was changed.`);
    if (!save(state)) throw new Error("Couldn't save the backup (storage full or blocked).");
    return state;
  }

  return { load, save, exportJson, importJson };
}

// Forget seen marks and queued holes for cards that no longer exist, so storage stays small.
export function compact(state, liveIds) {
  const seen = {};
  for (const [id, v] of Object.entries(state.seen)) if (liveIds.has(id)) seen[id] = v;
  return { ...state, seen, pendingHoles: state.pendingHoles.filter((id) => liveIds.has(id)) };
}
