// The marks in a message never reach a list, and an address keeps its own brackets.
import assert from "node:assert/strict";
import { linkParts, opening, postedAt } from "../lib/post-text.ts";

const set = "https://en.wikipedia.org/wiki/Set_(mathematics)";
assert.deepEqual(
  linkParts(`See [Set](${set}) and [b](http://b.example/a) now`),
  [
    "See ",
    { name: "Set", href: set },
    " and ",
    { name: "b", href: "http://b.example/a" },
    " now",
  ],
);
assert.deepEqual(linkParts("([a](https://a.example/x(y) end"), [
  "(",
  { name: "a", href: "https://a.example/x(y" },
  " end",
]);
for (const plain of ["[a](javascript:alert(1))", "[a](https://)", "No link"])
  assert.deepEqual(linkParts(plain), [plain]);
assert.equal(
  opening(`# Trip\n* First\n- Second\n\nSee [Set](${set}) now. 5 - 3 * 2`),
  "First Second See Set now. 5 - 3 * 2",
);
for (const part of ["[a](", "(", "(a", "[a](https://a.example/("]) {
  const text = part.repeat(50_000 / part.length); // the longest message
  const started = performance.now();
  linkParts(text);
  opening(text);
  const took = performance.now() - started;
  assert.ok(took < 2000, `${part} took ${took} ms`);
}
const [early, late] = [
  "2026-12-20T09:00:00+00:00",
  "2026-12-24T09:00:00+00:00",
];
for (const [kind, published_at, effective_at, shown] of [
  ["general", early, late, late], // planned
  ["subject", late, early, late], // a start in the past
  ["exam", early, late, early], // its notice arrives before it starts
  ["general", null, early, early],
])
  assert.equal(postedAt({ kind, published_at, effective_at }), shown);
console.log("Messages are read without their marks.");
