import { z } from "zod";

/** Where a value came from: a PDF page and box in points from the top-left, or a sheet cell. */
export const sourceSchema = z
  .object({
    page: z.number(),
    box: z.array(z.number()).length(4),
    ref: z.string().nullable().optional(),
  })
  .nullable()
  .optional();
export type Source = z.infer<typeof sourceSchema>;

export const resolutionSchema = z
  .object({ reason: z.string(), by: z.string(), at: z.string() })
  .nullable()
  .optional();

export const issueSchema = z.object({
  id: z.string(),
  level: z.enum(["blocking", "warning", "note"]),
  code: z.string(),
  message: z.string(),
  source: sourceSchema,
  row: z.string().nullable().optional(),
  detail: z.string().optional().default(""),
  resolution: resolutionSchema,
  /** A reason cannot settle this one: publishing needs the answer. */
  must_fix: z.boolean().optional().default(false),
});
export type Issue = z.infer<typeof issueSchema>;

const studentSchema = z
  .object({ id: z.number(), name: z.string(), active: z.boolean() })
  .nullable()
  .optional();

export const groupSchema = z.object({
  batch: z.string(),
  group: z.string(),
  all: z.boolean().optional().default(false),
  // A typed timetable names batches and lab groups by id; no lab group means the whole batch.
  batch_id: z.number().optional(),
  lab_id: z.number().nullable().optional(),
  /** The batch or lab group was removed since, so it can no longer be chosen. */
  gone: z.boolean().optional(),
});
export type Group = z.infer<typeof groupSchema>;

export const rowSchema = z.object({
  key: z.string(),
  edited: z.array(z.string()).default([]),
  excluded: z
    .object({ reason: z.string(), by: z.string() })
    .nullable()
    .optional(),
  source: sourceSchema,
  // seating
  roll: z.string().optional(),
  name: z.string().optional(),
  room: z.string().optional(),
  position: z.string().optional(),
  student: studentSchema,
  // timetable
  day: z.number().optional(),
  day_label: z.string().optional(),
  start: z.string().optional(),
  end: z.string().optional(),
  subject: z.string().optional(),
  kind: z.string().optional(),
  rooms: z.array(z.string()).optional(),
  groups: z.array(groupSchema).optional(),
});
export type Row = z.infer<typeof rowSchema>;

const mapEntry = z.object({
  label: z.string(),
  id: z.number().nullable(),
  alias: z.boolean(),
  batch_id: z.number().nullable().optional(),
});
const option = z.object({ id: z.number(), label: z.string() });

export const documentSummarySchema = z.object({
  id: z.string(),
  kind: z.enum(["seating", "timetable"]),
  title: z.string(),
  status: z.enum([
    "scanning",
    "review",
    "failed",
    "published",
    "discarded",
    "withdrawn",
  ]),
  error: z.string(),
  author: z.string(),
  created: z.string(),
  published_at: z.string().nullable(),
  replaces: z.string().nullable(),
  replaced: z.boolean(),
});
export type DocumentSummary = z.infer<typeof documentSummarySchema>;

/** What a seating plan and a timetable under review share. */
const reviewShape = {
  files: z.array(
    z.object({
      id: z.string(),
      filename: z.string(),
      can_retry: z.boolean(),
      scan: z.string(),
      detail: z.string(),
    }),
  ),
  rows: z.array(rowSchema).optional(),
  issues: z.array(issueSchema).optional(),
  open_blocking: z.number().optional(),
  open_warnings: z.number().optional(),
  fingerprint: z.string().optional(),
  format: z.enum(["pdf", "xlsx"]).nullable().optional(),
  compared_with: z.string().nullable().optional(),
};

export const documentDetailSchema = documentSummarySchema.extend({
  ...reviewShape,
  context: z.record(z.string(), z.union([z.string(), z.number()])),
  plan: z.record(z.string(), z.number()).optional(),
  rooms: z
    .array(
      z.object({
        name: z.string(),
        seats: z.number(),
        pages: z.array(z.number()),
      }),
    )
    .optional(),
});
export type DocumentDetail = z.infer<typeof documentDetailSchema>;

export const timetableSummarySchema = documentSummarySchema.extend({
  typed: z.boolean(),
  batches: z.array(z.string()),
  starts_on: z.string().nullable(),
  ends_on: z.string().nullable(),
  state: z.enum(["draft", "now", "later", "past", "replaced", "withdrawn"]),
  can_write: z.boolean(),
  can_publish: z.boolean(),
});
export type TimetableSummary = z.infer<typeof timetableSummarySchema>;

const periodSchema = z.object({
  name: z.string(),
  starts: z.string(),
  ends: z.string(),
});
export type Period = z.infer<typeof periodSchema>;

export const timetableDetailSchema = timetableSummarySchema.extend({
  ...reviewShape,
  context: z.object({
    days_off: z.array(z.string()).default([]),
    note: z.string().default(""),
    batches: z.array(z.number()).default([]),
    left_out: z.array(z.string()).default([]),
  }),
  mapping: z
    .object({
      batch: z.record(z.string(), mapEntry),
      group: z.record(z.string(), mapEntry),
      subject: z.record(z.string(), mapEntry),
    })
    .nullable()
    .optional(),
  /** The timetables that count on these dates now, as pairs of a batch and a document. */
  covers: z.array(z.tuple([z.number(), z.string()])).default([]),
  /** Whether students still see the timetable that this draft replaces. */
  replaces_shown: z.boolean().default(false),
  left_out: z
    .array(z.object({ key: z.string(), label: z.string() }))
    .default([]),
  timetable_rows: z.array(groupSchema).default([]),
  period: periodSchema.nullable().optional(),
  options: z
    .object({
      batches: z.array(option),
      groups: z.array(option.extend({ batch_id: z.number() })),
      subjects: z.array(option.extend({ name: z.string() })),
    })
    .default({ batches: [], groups: [], subjects: [] }),
});
export type TimetableDetail = z.infer<typeof timetableDetailSchema>;

export const timetablePlanSchema = z.object({
  plan: z.object({
    classes: z.number(),
    notify: z.number(),
    batches: z.array(
      z.object({
        id: z.number(),
        label: z.string(),
        students: z.number(),
        changed: z.boolean(),
      }),
    ),
    replaces: z.array(
      z.object({
        title: z.string(),
        starts_on: z.string(),
        ends_on: z.string(),
        batches: z.array(z.string()),
      }),
    ),
  }),
});

export const calendarStatusSchema = z.object({
  configured: z.boolean(),
  detail: z.string(),
  events: z.record(z.string(), z.number()),
  calendars: z.record(z.string(), z.number()).optional().default({}),
  failures: z.array(z.string()).optional().default([]),
  /** Batches with classes ahead but no lab group, and so no class calendar. */
  without_groups: z.array(z.string()).optional().default([]),
});
export type CalendarStatus = z.infer<typeof calendarStatusSchema>;

const classSchema = z.object({
  id: z.number(),
  subject: z.string(),
  kind: z.string(),
  rooms: z.array(z.string()),
  starts: z.string(),
  ends: z.string(),
});
export type ClassRow = z.infer<typeof classSchema>;

/** Whether a timetable covers these dates, and what staff told students about it. */
const weekState = {
  covered: z.boolean(),
  note: z.object({ text: z.string(), published_at: z.string() }).nullable(),
  /** The days of the week on which the whole college has no classes. */
  holidays: z.array(z.object({ date: z.string(), name: z.string() })),
};
type WeekState = z.infer<z.ZodObject<typeof weekState>>;
export type WeekNote = WeekState["note"];
export type HolidayDay = WeekState["holidays"][number];

const seatSchema = z.object({
  exam: z.string(),
  room: z.string(),
  position: z.string(),
  starts: z.string(),
  ends: z.string(),
});

export const scheduleSchema = z.object({
  /** Exams that are still to come. */
  seats: z.array(seatSchema),
  /** Exams in the week that was asked for, also when they are over. */
  exams: z.array(seatSchema),
  classes: z.object({
    week_start: z.string().nullable(),
    sessions: z.array(classSchema),
    ...weekState,
  }),
});
export type Schedule = z.infer<typeof scheduleSchema>;

const timetableBatchesSchema = z.array(
  z.object({
    id: z.number(),
    name: z.string(),
    year: z.number(),
    can_write: z.boolean(),
  }),
);
export const timetableDirectorySchema = z.object({
  period: periodSchema.nullable(),
  batches: timetableBatchesSchema,
  /** Next academic year, once it has batches. */
  next: z
    .object({ period: periodSchema, batches: timetableBatchesSchema })
    .nullable(),
});
export const batchWeekSchema = z.object({
  batch: z.object({ id: z.number(), label: z.string() }),
  week_start: z.string(),
  sessions: z.array(classSchema.extend({ labs: z.array(z.string()) })),
  ...weekState,
  timetable: z
    .object({
      id: z.string(),
      title: z.string(),
      starts_on: z.string(),
      ends_on: z.string(),
    })
    .nullable(),
  can_write: z.boolean(),
});
export const collegeDaySchema = z.object({
  date: z.string(),
  /** The name of the holiday on this day. */
  holiday: z.string().nullable(),
  sessions: z.array(
    classSchema.extend({
      audience: z.array(z.string()),
      overlaps: z.array(z.object({ room: z.string(), session: z.number() })),
    }),
  ),
  rooms: z.array(z.string()),
  missing: z.array(
    z.object({ year: z.number(), batches: z.array(z.string()) }),
  ),
});
export type CollegeDay = z.infer<typeof collegeDaySchema>;

export const WEEKDAYS = [
  "Monday",
  "Tuesday",
  "Wednesday",
  "Thursday",
  "Friday",
  "Saturday",
  "Sunday",
];
export const ZONE = "Asia/Kolkata";

/** Calendar dates in the college's time zone, as YYYY-MM-DD. */
export function collegeDate(value: string | Date) {
  return new Intl.DateTimeFormat("sv-SE", { timeZone: ZONE }).format(
    new Date(value),
  );
}
export const collegeToday = () => collegeDate(new Date());
export function addDays(date: string, days: number) {
  const value = new Date(`${date}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}
export function mondayOf(date: string) {
  return addDays(date, -((new Date(`${date}T00:00:00Z`).getUTCDay() + 6) % 7));
}

/** The value when it is a real date, for addresses people may edit or share. */
export function validDate(value: string | null) {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const parsed = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(parsed.getTime()) &&
    parsed.toISOString().startsWith(value)
    ? value
    : null;
}
export function dateLabel(date: string, options: Intl.DateTimeFormatOptions) {
  return new Date(`${date}T00:00:00Z`).toLocaleDateString("en-IN", {
    ...options,
    timeZone: "UTC",
  });
}

export function clockLabel(value: string) {
  return new Date(value).toLocaleTimeString("en-IN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: ZONE,
  });
}
/** The clock at the college at a moment, as a field writes it: "2026-12-30T17:00:00". */
export const collegeClock = (value: string | number) =>
  new Date(value).toLocaleString("sv-SE", { timeZone: ZONE }).replace(" ", "T");
/**
 * The moment that a field stands for, or null when it holds none. While somebody types a year, a field
 * already gives "0002". It is college time, also on a device that is set to another zone.
 */
export function wholeMoment(typed: string) {
  const time = Date.parse(`${typed}Z`);
  // Django accepts the same years.
  if (!/^20\d\d-/.test(typed) || Number.isNaN(time)) return null;
  const ahead = Date.parse(`${collegeClock(time)}Z`) - time;
  return new Date(time - ahead).toISOString();
}
/** The same for sending it: what is not a whole date is said, and never sent as no date. */
export function collegeMoment(typed: string) {
  const moment = wholeMoment(typed);
  if (!moment) throw new Error("Choose a year from 2000 to 2099.");
  return moment;
}
/** What a date and time field starts with. */
export const dateTimeInput = (value: string | null | undefined) =>
  value ? collegeClock(value).slice(0, 16) : "";
/** The moment a field stands for: the exact one from before until somebody changes it. */
export const typedMoment = (
  typed: string,
  before: string | null | undefined,
) =>
  before && typed === dateTimeInput(before)
    ? before
    : typed
      ? collegeMoment(typed)
      : null;
export function dayLabel(value: string) {
  return new Date(value).toLocaleDateString("en-IN", {
    weekday: "long",
    day: "numeric",
    month: "short",
    timeZone: ZONE,
  });
}
/** Rooms are numbers or names: "Room 101", but "Lab 1" as it is. */
export const roomLabel = (rooms: string[]) =>
  rooms.length
    ? rooms.map((room) => (/^\d/.test(room) ? `Room ${room}` : room)).join(", ")
    : "Room to be announced";

/** “Data Structures Lecture”, but “Systems Lab” rather than “Systems Lab Lab”. */
export function classTitle(subject = "", kind = "") {
  return ` ${subject}`.toLowerCase().endsWith(` ${kind}`.toLowerCase())
    ? subject
    : `${subject} ${kind}`.trim();
}
/** The days off that count: a date that is still being typed must not remove any of the others. */
export const daysOffWithin = (values: {
  starts_on: string;
  ends_on: string;
  days_off: string[];
}) =>
  values.days_off.filter((d) => values.starts_on <= d && d <= values.ends_on);
/** Only the fields that are different, so that saving does not undo what somebody else changed. */
export function changedFields<T extends object>(before: T, after: T) {
  return Object.fromEntries(
    Object.entries(after).filter(
      ([field, value]) =>
        JSON.stringify(value) !== JSON.stringify(before[field as keyof T]),
    ),
  ) as Partial<T>;
}
/** The holidays on the days a week shows: Monday to Friday, and a weekend day with something on it. */
export const holidaysShown = (
  monday: string,
  holidays: HolidayDay[],
  dates: string[],
) =>
  holidays.filter(
    ({ date }) => date < addDays(monday, 5) || dates.includes(date),
  );
export function groupLabel(g: Group) {
  return g.group ? `${g.batch} · ${g.group}` : g.batch;
}
