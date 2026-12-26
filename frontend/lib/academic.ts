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
  holidays: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      starts: z.string(),
      ends: z.string(),
      /** An announcement about it is up. */
      told: z.boolean(),
    }),
  ),
  /** Whether this person may also send an announcement to the whole college. */
  can_announce: z.boolean(),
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
  admission_years: z.array(
    z.object({
      year: z.number(),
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
      first_name: z.string(),
      last_name: z.string(),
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

// Batches page
const periodSchema = z.object({
  id: z.number(),
  name: z.string(),
  starts: z.string(),
  ends: z.string(),
});
const batchesSchema = z.array(
  z.object({
    id: z.number(),
    name: z.string(),
    year: z.number(),
    capacity: z.number().nullable(),
    students: z.number(),
    away: z.number(),
    labs: z.array(
      z.object({ id: z.number(), name: z.string(), students: z.number() }),
    ),
  }),
);
export const batchDirectorySchema = z.object({
  can_move: z.boolean(),
  can_edit: z.boolean(),
  years: z.array(z.number()),
  period: periodSchema.nullable(),
  unplaced: z.number(),
  batches: batchesSchema,
  upcoming: periodSchema
    .extend({
      batches: batchesSchema,
      /** Who is planned to graduate or withdraw before next year. */
      leaving: z.number(),
      /** Who has no place in next year's plan once the year change is confirmed. */
      missing: z.number(),
    })
    .nullable(),
  year_change: z
    .discriminatedUnion("state", [
      z.object({
        state: z.literal("draft"),
        name: z.string(),
        starts: z.string(),
        by: z.string(),
      }),
      z.object({
        state: z.literal("confirmed"),
        name: z.string(),
        starts: z.string(),
        undo_until: z.string(),
        operation: z.string(),
        count: z.number(),
      }),
    ])
    .nullable(),
});
export type BatchDirectory = z.infer<typeof batchDirectorySchema>;

const plannedSchema = z
  .object({ label: z.string(), starts: z.string(), status: outcomeSchema })
  .nullable();
export const batchStudentsSchema = z.object({
  total: z.number(),
  students: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      registration: z.string(),
      /** A deactivated student keeps their batch until staff move them or record that they left. */
      active: z.boolean(),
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
  notes: z.array(z.string()),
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

// Managing a batch
export const labsCheckSchema = z.object({
  labs: z.array(
    z.object({
      name: z.string(),
      students: z.number(),
      added: z.number(),
      first: z.string().nullable(),
      last: z.string().nullable(),
    }),
  ),
  without: z.number(),
  moving: z.number(),
  /** How many hold a place in each lab that is being removed, away and planned students too. */
  leaving: z.array(z.object({ id: z.number(), students: z.number() })),
  subjects: z.array(z.string()),
  /** Classes the batch has only through a lab that is being removed. */
  classes: z.array(z.string()),
  reviewed: z.string(),
});
export type LabsCheck = z.infer<typeof labsCheckSchema>;
export const labsSavedSchema = z.object({ moved: z.number() });
export const batchSavedSchema = z.object({ id: z.number() });
export const batchRemovalSchema = z.object({
  students: z.number(),
  /** Those of them whom the batch's own count leaves out. */
  overlooked: z.array(
    z.object({
      name: z.string(),
      registration: z.string(),
      active: z.boolean(),
      starts: z.string().nullable(),
    }),
  ),
  posts: z.number(),
  subjects: z.array(z.string()),
  roles: z.number(),
});
export type BatchRemoval = z.infer<typeof batchRemovalSchema>;
export const batchRemovedSchema = z.object({ deleted: z.boolean() });

// Start new year
export const yearDraftSchema = z.object({
  id: z.number(),
  name: z.string(),
  starts: z.string(),
  ends: z.string(),
  locked: z.boolean(),
  can_confirm: z.boolean(),
  /** Batches and lab groups next year already has, though the set-up leaves them out. */
  kept: z.array(z.string()),
  source: z.string(),
  by: z.string(),
  updated: z.string(),
  batches: z.array(
    z.object({
      key: z.string(),
      year: z.number(),
      name: z.string(),
      labs: z.array(z.string()),
      capacity: z.number().nullable(),
      students: z.number(),
    }),
  ),
  subjects: z.array(
    z.object({
      id: z.number(),
      label: z.string(),
      audience: z.string(),
      copy: z.boolean(),
      /** Next year already has this subject, which stays as staff set it up. */
      ready: z.boolean(),
      problem: z.string(),
    }),
  ),
  groups: z.array(
    z.object({
      batch: z.number(),
      year: z.number(),
      label: z.string(),
      to: z.string().nullable(),
      total: z.number(),
      moving: z.number(),
      exceptions: z.number(),
      problems: z.number(),
    }),
  ),
  totals: z.object({
    up: z.number(),
    repeat: z.number(),
    graduate: z.number(),
    away: z.number(),
    withdraw: z.number(),
    problems: z.number(),
    no_lab: z.number(),
    moving: z.number(),
  }),
  away: z.array(
    z.object({ id: z.number(), name: z.string(), placement: z.string() }),
  ),
  planned: z.array(z.string()),
  reviewed: z.record(z.string(), z.string()),
});
export type YearDraft = z.infer<typeof yearDraftSchema>;
export const yearReplySchema = z.object({ draft: yearDraftSchema.nullable() });

export const yearStudentsSchema = z.array(
  z.object({
    id: z.number(),
    name: z.string(),
    registration: z.string(),
    lab_now: z.string().nullable(),
    status: outcomeSchema.nullable(),
    now: outcomeSchema,
    batch: z.string().nullable(),
    lab: z.string().nullable(),
    to: z.string().nullable(),
    exception: z.boolean(),
    planned: z.boolean(),
    problem: z.string(),
  }),
);
export type YearStudent = z.infer<typeof yearStudentsSchema>[number];
export const yearConfirmedSchema = z.object({
  operation: z.string(),
  count: z.number(),
});
