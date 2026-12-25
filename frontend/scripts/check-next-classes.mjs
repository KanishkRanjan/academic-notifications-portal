// A start page kept on a phone must not call an old holiday today's, or promise free weeks.
import assert from "node:assert/strict";
import { classNews } from "../lib/next-classes.ts";

const monday = {
  today: "2026-12-28",
  date: "2026-12-28",
  covered: true,
  placed: true,
  holiday: null,
};
const news = (changes, today = monday.today) =>
  classNews({ ...monday, ...changes }, today);

assert.equal(news({}).nothing, "No more classes today.");
assert.match(news({ date: null }).nothing, /next two weeks/);
assert.match(news({ date: null, covered: false }).nothing, /No timetable/);
assert.match(news({ date: null, placed: false }).nothing, /not in a batch/);
assert.equal(news({ holiday: "Founders’ Day" }).holiday, "Founders’ Day");
// The same copy, a day later and without a connection.
for (const changes of [{}, { date: null }, { holiday: "Founders’ Day" }])
  assert.deepEqual(news(changes, "2026-12-29"), {
    holiday: null,
    nothing: "Reconnect to see your next class.",
  });
console.log("The start page tells today from the day it was read.");
