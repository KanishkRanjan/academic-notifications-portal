import { z } from "zod";

export const googleStatusSchema = z.object({
  configured: z.boolean(),
  identity_connected: z.boolean(),
  /** Whether Campus makes the links of new meetings itself. */
  automatic: z.boolean(),
  /** The Google accounts that make the links, only for whoever may connect one. */
  accounts: z
    .array(
      z.object({
        id: z.number(),
        email: z.string(),
        /** How many people one call takes. */
        capacity: z.number(),
        current: z.boolean(),
        working: z.boolean(),
      }),
    )
    .nullable(),
  connection_error: z.string(),
});
/** The calls a meeting would be divided into. */
export const meetingPlanSchema = z.object({
  divide: z.enum(["fit", "batch", "lab", "all"]),
  limit: z.number(),
  students: z.number(),
  calls: z.array(
    z.object({
      audience: z.string(),
      students: z.number(),
      starts: z.string(),
      /** It starts before the one before it is over. */
      overlaps: z.boolean(),
    }),
  ),
});
export type MeetingPlan = z.infer<typeof meetingPlanSchema>;
export const meetingsSchema = z.array(
  z.object({
    id: z.number(),
    title: z.string(),
    starts: z.string(),
    /** How long a call of a divided meeting is, when the calls follow each other. */
    minutes: z.number().nullable(),
    /** The same for all calls of a divided meeting. Only staff get it. */
    group: z.string().nullable(),
    invited: z.number().nullable(),
    link: z.string(),
    status: z.string(),
    area_id: z.number(),
    audience: z.string(),
    joinable: z.boolean(),
    cancelled: z.boolean(),
    cancel_reason: z.string(),
    /** For whoever may change it: the link if staff may type one, and who gets in if Google made it. */
    change: z
      .object({
        join_uri: z.string().nullable(),
        entry: z.enum(["open", "invited"]).nullable(),
      })
      .nullable(),
    /** Who gets in at the link that Google made, and whether Google did it. */
    entry: z
      .object({
        wanted: z.enum(["open", "invited"]),
        state: z.enum(["set", "waiting", "failed"]),
      })
      .nullable(),
    /** How far the guest list at Google is, when only invited students get in without asking. */
    guests: z
      .object({ added: z.number(), refused: z.number(), waiting: z.number() })
      .nullable(),
    can_import: z.boolean(),
    can_read: z.boolean(),
    error: z.string(),
    conferences: z.array(
      z.object({
        id: z.number(),
        resource: z.string(),
        status: z.string(),
        starts: z.string().nullable(),
        ends: z.string().nullable(),
        imported_at: z.string().nullable(),
      }),
    ),
    jobs: z.array(
      z.object({
        id: z.string(),
        kind: z.string(),
        status: z.string(),
        attempts: z.number(),
        error: z.string(),
      }),
    ),
  }),
);
export type GoogleStatus = z.infer<typeof googleStatusSchema>;
export type Meeting = z.infer<typeof meetingsSchema>[number];

/** "Year 1 · Batch A, Year 1 · Batch B" in fewer words: "Year 1 · Batches A, B". */
export function shortAudience(label: string) {
  const parts = label.split(", ");
  const [year] = parts[0].split(" · ");
  const start = `${year} · Batch `;
  const names = parts.map((part) => part.slice(start.length));
  return parts.length > 1 &&
    parts.every((part) => part.startsWith(start)) &&
    names.every((name) => !name.includes(" · "))
    ? `${year} · Batches ${names.join(", ")}`
    : label;
}

export const attendanceSchema = z.object({
  conference_id: z.number(),
  resource: z.string(),
  status: z.string(),
  imported_at: z.string().nullable(),
  explanation: z.string(),
  rows: z.array(
    z.object({
      user_id: z.number().nullable(),
      display_name: z.string(),
      portal_name: z.string().nullable(),
      registration: z.string(),
      in_audience: z.boolean(),
      seconds: z.number(),
      sessions: z.number(),
    }),
  ),
  without_matched_session: z.array(
    z.object({
      user_id: z.number(),
      name: z.string(),
      registration: z.string(),
    }),
  ),
});
