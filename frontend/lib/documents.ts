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
  status: z.enum(["scanning", "review", "failed", "published", "discarded"]),
  error: z.string(),
  author: z.string(),
  created: z.string(),
  published_at: z.string().nullable(),
  replaces: z.string().nullable(),
  replaced: z.boolean(),
});
export type DocumentSummary = z.infer<typeof documentSummarySchema>;

export const documentDetailSchema = documentSummarySchema.extend({
  files: z.array(
    z.object({
      id: z.string(),
      filename: z.string(),
      scan: z.string(),
      detail: z.string(),
    }),
  ),
  context: z.record(z.string(), z.union([z.string(), z.number()])),
  rows: z.array(rowSchema).optional(),
  issues: z.array(issueSchema).optional(),
  mapping: z
    .object({
      batch: z.record(z.string(), mapEntry),
      group: z.record(z.string(), mapEntry),
      subject: z.record(z.string(), mapEntry),
    })
    .nullable()
    .optional(),
  open_blocking: z.number().optional(),
  open_warnings: z.number().optional(),
  fingerprint: z.string().optional(),
  plan: z.record(z.string(), z.number()).optional(),
  format: z.enum(["pdf", "xlsx"]).nullable().optional(),
  compared_with: z.string().nullable().optional(),
  pages: z.array(z.unknown()).optional(),
  source_upload: z.string().nullable().optional(),
  rooms: z
    .array(
      z.object({
        name: z.string(),
        seats: z.number(),
        pages: z.array(z.number()),
      }),
    )
    .optional(),
  slots: z.array(z.object({ start: z.string(), end: z.string() })).optional(),
  timetable_rows: z
    .array(z.object({ batch: z.string(), group: z.string() }))
    .optional(),
  options: z
    .object({
      areas: z.array(option).optional(),
      batches: z.array(option).optional(),
      groups: z.array(option.extend({ batch_id: z.number() })).optional(),
      subjects: z.array(option).optional(),
      categories: z.array(option).optional(),
    })
    .optional(),
});
export type DocumentDetail = z.infer<typeof documentDetailSchema>;

export const calendarStatusSchema = z.object({
  configured: z.boolean(),
  detail: z.string(),
  events: z.record(z.string(), z.number()),
  calendars: z.record(z.string(), z.number()).optional().default({}),
  failures: z.array(z.string()).optional().default([]),
});
export type CalendarStatus = z.infer<typeof calendarStatusSchema>;

export const scheduleSchema = z.object({
  seats: z.array(
    z.object({
      exam: z.string(),
      room: z.string(),
      position: z.string(),
      starts: z.string(),
      ends: z.string(),
    }),
  ),
  classes: z.object({
    week_start: z.string().nullable(),
    sessions: z.array(
      z.object({
        id: z.number(),
        subject: z.string(),
        kind: z.string(),
        rooms: z.array(z.string()),
        starts: z.string(),
        ends: z.string(),
      }),
    ),
  }),
});
export type Schedule = z.infer<typeof scheduleSchema>;

export const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const ZONE = "Asia/Kolkata";

export function clockLabel(value: string) {
  return new Date(value).toLocaleTimeString("en-IN", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: ZONE,
  });
}
export function dayLabel(value: string) {
  return new Date(value).toLocaleDateString("en-IN", {
    weekday: "long",
    day: "numeric",
    month: "short",
    timeZone: ZONE,
  });
}
export function groupLabel(g: Group) {
  return g.group ? `${g.batch} · ${g.group}` : g.batch;
}
