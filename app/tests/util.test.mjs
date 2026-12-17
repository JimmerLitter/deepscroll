import test from "node:test";
import assert from "node:assert/strict";
import { plainText, safeUrl, timeAgo } from "../util.js";

test("safeUrl", () => {
  assert.equal(safeUrl("javascript:alert(1)"), null);
  assert.equal(safeUrl("https://a.b/x"), "https://a.b/x");
  assert.equal(safeUrl("//evil.com"), null);
  assert.equal(safeUrl("/rel"), null);
  assert.equal(safeUrl("data:text/html,hi"), null);
  assert.equal(safeUrl(null), null);
  assert.equal(safeUrl(" https://a.b/y "), "https://a.b/y");
});

test("plainText strips tags", () => {
  assert.equal(plainText("<b>x</b> &amp; y"), "x & y");
  assert.equal(plainText("a&lt;b &#39;c&#x27; <br/>d"), "a<b 'c' d");
  assert.equal(plainText(undefined), "");
});

test("timeAgo", () => {
  const now = Date.parse("2026-12-17T12:00:00Z");
  assert.equal(timeAgo("2026-12-17T11:59:40Z", now), "now");
  assert.equal(timeAgo("2026-12-17T11:15:00Z", now), "45m");
  assert.equal(timeAgo("2026-12-17T09:00:00Z", now), "3h");
  assert.equal(timeAgo("2026-12-15T12:00:00Z", now), "2d");
  assert.equal(timeAgo("garbage", now), "");
});
