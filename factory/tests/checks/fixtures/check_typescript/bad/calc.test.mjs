import assert from "node:assert/strict";
import { test } from "node:test";
import { add } from "./dist/calc.js";

test("add sums two numbers", () => {
  assert.equal(add(2, 3), 5);
});
