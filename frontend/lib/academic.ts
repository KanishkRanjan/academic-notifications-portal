import { z } from "zod";
import type { Detail } from "./api";
export const academicSchema = z.object({
  time_zone: z.string(),
  calendar_date: z.string(),
  current_period_id: z.number().nullable(),
  years: z.array(z.object({ id: z.number(), number: z.number() })),
  periods: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      starts: z.string(),
      ends: z.string(),
    }),
  ),
  batches: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      label: z.string(),
      year: z.number(),
      period: z.number(),
      labs: z.array(z.object({ id: z.number(), name: z.string() })),
      area_count: z.number(),
      areas: z.array(z.object({ id: z.number(), category__name: z.string() })),
    }),
  ),
  cohorts: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      study_year: z.number().nullable(),
    }),
  ),
  subjects: z.array(
    z.object({ id: z.number(), name: z.string(), code: z.string() }),
  ),
  offerings: z.array(
    z.object({
      id: z.number(),
      area_id: z.number().nullable(),
      subject: z.number(),
      period: z.number(),
      audience: z.array(z.string()),
      enrolled: z.number(),
    }),
  ),
  students: z.array(
    z.object({
      id: z.number(),
      username: z.string(),
      user_id: z.number(),
      name: z.string(),
      registration: z.string(),
      email: z.string(),
      cohort: z.string(),
      active: z.boolean(),
      batch: z.string().nullable(),
      batch_id: z.number().nullable(),
      status: z.string().nullable(),
      history: z.array(
        z.object({
          id: z.number(),
          cancelled_at: z.string().nullable(),
          correction_reason: z.string().nullable(),
          batch: z.string(),
          starts: z.string(),
          ends: z.string().nullable(),
          status: z.string(),
        }),
      ),
    }),
  ),
});
export type AcademicData = z.infer<typeof academicSchema>;
export type WorkspaceStart =
  | { type: "targeted"; kind: "subject" | "timetable"; audience: string }
  | { type: "revision"; post: Detail };
export function collegeDate(date: Date, timeZone: string) {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

export function periodAt(data: AcademicData, timestamp: string) {
  if (!timestamp) return data.current_period_id;
  const date = collegeDate(new Date(timestamp), data.time_zone);
  return (
    data.periods.find((period) => period.starts <= date && date <= period.ends)
      ?.id ?? null
  );
}

export function errorMessage(value: unknown) {
  return value instanceof Error
    ? value.message
    : "The request could not be completed.";
}

export const outcomeSchema = z.enum([
  "active",
  "repeat",
  "defer",
  "leave",
  "withdraw",
  "graduate",
]);

export const scheduledSchema = z.array(
  z.object({
    id: z.number(),
    student_id: z.number(),
    name: z.string(),
    registration: z.string(),
    batch_id: z.number(),
    batch: z.string(),
    status: outcomeSchema,
    starts: z.string(),
    previous_batch_id: z.number().nullable(),
    previous_batch: z.string().nullable(),
    has_later_change: z.boolean(),
  }),
);

// Batches page
export const batchDirectorySchema = z.object({
  period: z
    .object({ id: z.number(), name: z.string(), ends: z.string() })
    .nullable(),
  unplaced: z.number(),
  batches: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      year: z.number(),
      students: z.number(),
      away: z.number(),
      labs: z.array(
        z.object({ id: z.number(), name: z.string(), students: z.number() }),
      ),
    }),
  ),
});
export type BatchDirectory = z.infer<typeof batchDirectorySchema>;

const plannedSchema = z
  .object({ label: z.string(), starts: z.string() })
  .nullable();
export const batchStudentsSchema = z.object({
  total: z.number(),
  students: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      registration: z.string(),
      batch_id: z.number().nullable(),
      year: z.number().nullable(),
      placement: z.string().nullable(),
      lab_id: z.number().nullable(),
      lab: z.string().nullable(),
      status: outcomeSchema.nullable(),
      planned: plannedSchema,
    }),
  ),
});
export type BatchStudent = z.infer<
  typeof batchStudentsSchema
>["students"][number];

export const moveCheckSchema = z.object({
  at: z.string(),
  needs_confirmation: z.boolean(),
  changes: z.array(
    z.object({
      student_id: z.number(),
      name: z.string(),
      before: z.string().nullable(),
      after: z.string(),
      batch_id: z.number(),
      lab_group_id: z.number().nullable(),
      warnings: z.array(z.string()),
      subjects_end: z.array(z.string()),
      subjects_start: z.array(z.string()),
      planned: plannedSchema,
    }),
  ),
});
export type MoveCheck = z.infer<typeof moveCheckSchema>;
export const movedSchema = z.object({ id: z.string(), count: z.number() });
export const undoneSchema = movedSchema.extend({
  skipped: z.array(z.object({ name: z.string(), why: z.string() })),
});

export const recentMovesSchema = z.array(
  z.object({
    id: z.string(),
    kind: z.enum(["move", "year", "undo"]),
    count: z.number(),
    names: z.array(z.string()),
    to: z.string().nullable(),
    status: outcomeSchema.nullable(),
    starts: z.string(),
    at: z.string(),
    by: z.string(),
    reason: z.string(),
    undo_until: z.string(),
    can_undo: z.boolean(),
  }),
);
export type RecentMove = z.infer<typeof recentMovesSchema>[number];
