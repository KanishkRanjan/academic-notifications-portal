// What the timetable pages work out by themselves before they save or show something.
import assert from "node:assert/strict";
import {
  changedFields,
  daysOffWithin,
  holidaysShown,
} from "../lib/documents.ts";

// While a year is typed the first date is in the year 2. The days off wait for the whole date.
const values = {
  starts_on: "2026-11-02",
  ends_on: "2026-11-29",
  days_off: ["2026-11-04", "2026-12-01"],
};
assert.deepEqual(daysOffWithin(values), ["2026-11-04"]);
assert.deepEqual(daysOffWithin({ ...values, ends_on: "0002-11-29" }), []);

const row = { start: "09:00", rooms: ["601"], groups: [{ batch: "Gauss" }] };
assert.deepEqual(changedFields(row, structuredClone(row)), {});
assert.deepEqual(changedFields(row, { ...row, rooms: [] }), { rooms: [] });

const holidays = ["2026-11-04", "2026-11-07", "2026-11-08"].map((date) => ({
  date,
  name: "Holiday",
}));
assert.deepEqual(
  holidaysShown("2026-11-02", holidays, ["2026-11-07"]).map((h) => h.date),
  ["2026-11-04", "2026-11-07"],
);
console.log("Timetable pages keep days off, save only changes and show days.");
