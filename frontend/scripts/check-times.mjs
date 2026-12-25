// What somebody types into a date and time field is college time, whatever their device is set to.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const zones = ["Asia/Kolkata", "UTC", "America/New_York", "Pacific/Auckland"];
if (process.argv[2] !== "one") {
  for (const TZ of zones)
    execFileSync(
      process.execPath,
      [
        "--no-warnings",
        "--experimental-strip-types",
        fileURLToPath(import.meta.url),
        "one",
      ],
      { env: { ...process.env, TZ }, stdio: "inherit" },
    );
  console.log(`Typed times are college time in ${zones.length} time zones.`);
} else {
  const {
    collegeClock,
    collegeMoment,
    dateLabel,
    dateTimeInput,
    typedMoment,
    wholeMoment,
  } = await import("../lib/documents.ts");
  const five = "2026-12-30T11:30:00.000Z";
  assert.equal(collegeMoment("2026-12-30T17:00"), five);
  assert.equal(dateTimeInput(five), "2026-12-30T17:00");
  assert.equal(collegeMoment("2026-12-31T00:10"), "2026-12-30T18:40:00.000Z");
  // A field with seconds, and a clock change elsewhere that night.
  assert.equal(collegeMoment(collegeClock(five)), five);
  assert.equal(collegeMoment("2027-03-14T13:15"), "2027-03-14T07:45:00.000Z");
  assert.equal(typedMoment("", five), null);
  const exact = "2026-12-30T11:30:42.123Z";
  assert.equal(typedMoment(dateTimeInput(exact), exact), exact);
  assert.equal(typedMoment("2026-12-30T17:00", null), five);

  const { duration } = await import("../lib/duration.ts");
  for (const [hours, words] of [
    [0.01, "under a minute"],
    [0.5, "30 minutes"],
    [1.9, "1 hour"],
    [12, "12 hours"],
    [36, "36 hours"],
    [48, "2 days"],
    [71, "2 days"],
  ])
    assert.equal(duration(hours * 3600), words);

  // A draft that names last year's batch keeps only what can still be chosen.
  const { offered } = await import("../lib/audiences.ts");
  const node = (key, children = []) => ({ key, children });
  const tree = [node(null, [node("year:1", [node("batch:2")])])];
  assert.deepEqual(offered(tree, ["batch:9", "batch:2"]), ["batch:2"]);
  assert.deepEqual(offered(tree, ["year:1", "batch:2"]), ["year:1", "batch:2"]);
  assert.deepEqual(offered(tree, ["batch:9"]), []);
  // The page is drawn after every key, and a half typed year is no date yet.
  for (const year of ["0002", "0020", "0202", "1999", "2100", "20277"]) {
    assert.equal(wholeMoment(`${year}-12-30T17:00`), null);
    assert.throws(() => collegeMoment(`${year}-12-30T17:00`), /Choose a year/);
    assert.throws(() => typedMoment(`${year}-12-30T17:00`, five), /year/);
  }
  assert.equal(wholeMoment(""), null);
  assert.equal(wholeMoment("2026-12-30T17:00"), five);
  assert.equal(wholeMoment("2000-01-01T00:00"), "1999-12-31T18:30:00.000Z");
  // A date without a time, such as the first day of a year, is the same day everywhere.
  const day = { day: "numeric", month: "short", year: "numeric" };
  assert.match(dateLabel("2026-07-01", day), /^1 Jul/);
}
