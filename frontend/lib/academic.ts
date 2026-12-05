import { z } from "zod";
import type { Detail } from "./api";
export const academicSchema = z.object({
  time_zone: z.string(),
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
      area_count: z.number(),
      areas: z.array(z.object({ id: z.number(), category__name: z.string() })),
    }),
  ),
  cohorts: z.array(z.object({ id: z.number(), name: z.string() })),
  subjects: z.array(
    z.object({ id: z.number(), name: z.string(), code: z.string() }),
  ),
  offerings: z.array(
    z.object({
      id: z.number(),
      area_id: z.number().nullable(),
      subject: z.number(),
      period: z.number(),
      batches: z.array(z.number()),
      enrolled: z.number(),
    }),
  ),
  students: z.array(
    z.object({
      id: z.number(),
      username: z.string(),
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
  | { type: "new" }
  | { type: "targeted"; kind: "subject" | "timetable"; areaId: number }
  | { type: "revision"; post: Detail };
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
