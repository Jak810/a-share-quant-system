"use strict";
// Static guard: the recorder must wait for the label the page actually renders.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const {test} = require("node:test");
const read = file => fs.readFileSync(path.join(__dirname, "../..", file), "utf8");

test("demo recorder uses the page's rejected-order label", () => {
  assert.ok(read("mobile/index.html").includes('REJECTED:"已拒绝"'));
  const recorder = read("scripts/record_phase1_engine_demo.mjs");
  assert.ok(recorder.includes('hasText: "已拒绝"'));
  assert.ok(!recorder.includes('text.includes("REJECTED")'));
});
