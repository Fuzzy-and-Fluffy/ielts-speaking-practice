const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const code = fs.readFileSync(path.resolve(__dirname, "../score.js"), "utf8");
const scorecard = vm.runInNewContext(code + "\nScorecard");
const brief = scorecard.prompt("zh", "Part 1: How do you travel to work?");

assert.doesNotMatch(brief, /request a transcript|ask for one|stop without scoring/i,
  "Insufficient evidence must still produce a JSON assessment in this reply");
assert.match(brief, /if neither is usable.*same JSON.*all four scores set to null/i);
assert.match(brief, /when you can hear the supplied recording, assess the audible portions/i);
assert.match(brief, /quote.*at least three consecutive words.*exactly as (?:spoken|heard)/i);
assert.match(brief, /"time": null, "quote": null, "observation":/);
assert.match(brief, /actual mm:ss timestamp.*otherwise use null/i);

const schema = JSON.parse(brief.split("\n\n").find(paragraph => paragraph.startsWith("{")));
assert.deepEqual(Object.keys(schema.criteria), ["fluency", "lexical", "grammar", "pronunciation"]);
for (const row of Object.values(schema.criteria)) {
  assert.equal(row.score, null);
  assert.deepEqual(row.evidence, []);
}
assert.equal(scorecard.parse(JSON.stringify(schema)).status, "incomplete");
console.log("Score prompt contract passed");
