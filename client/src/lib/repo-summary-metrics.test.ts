// Run with `npm test` (tsx + Node's built-in test runner).
import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { backlogChange, changeSince, failureDetail } from "./repo-summary-metrics";

describe("backlogChange", () => {
  it("says the backlog shrank by how many more issues left than joined", () => {
    // The figures on the 25 Dec 2026 summary: 105 joined, 263 started or closed, 1351 -> 1193.
    assert.deepEqual(backlogChange(105, 263), { direction: "shrank", headline: "Backlog shrank by 158" });
  });

  it("says the backlog grew when more issues joined than left", () => {
    assert.deepEqual(backlogChange(46, 17), { direction: "grew", headline: "Backlog grew by 29" });
  });

  it("says so when the two cancel out", () => {
    assert.deepEqual(backlogChange(7, 7), { direction: "unchanged", headline: "Backlog did not change" });
    assert.equal(backlogChange(0, 0).direction, "unchanged");
  });

  it("never shows a signed number or a pair split by a slash", () => {
    for (const [joined, left] of [[105, 263], [46, 17], [7, 7]]) {
      assert.doesNotMatch(backlogChange(joined, left).headline, /[+\-−/]/);
    }
  });
});

describe("changeSince", () => {
  it("puts the change in words", () => {
    assert.equal(changeSince(652, 537, 7), "115 more than 7 days ago");
    assert.equal(changeSince(37, 77, 7), "40 fewer than 7 days ago");
    assert.equal(changeSince(51, 51, 7), "same as 7 days ago");
  });

  it("does not invent a change when a figure is missing", () => {
    assert.equal(changeSince(null, 51, 7), "no comparison with 7 days ago");
    assert.equal(changeSince(51, null, 7), "no comparison with 7 days ago");
  });
});

describe("failureDetail", () => {
  it("labels the tested count, the share and the previous window", () => {
    assert.equal(failureDetail(5, 40, 1, 30), "out of 40 tested (13%) · prev 1 out of 30");
  });

  it("leaves the share out when nothing was tested", () => {
    assert.equal(failureDetail(0, 0, 2, 9), "out of 0 tested · prev 2 out of 9");
  });

  it("shows unknown counts as not available", () => {
    assert.equal(failureDetail(3, null, null, null), "out of – tested · prev – out of –");
  });
});
