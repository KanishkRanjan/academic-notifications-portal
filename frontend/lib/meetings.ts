import { z } from "zod";

export const googleStatusSchema = z.object({
  configured: z.boolean(),
  identity_connected: z.boolean(),
  organizer_connected: z.boolean(),
  can_organize: z.boolean(),
  connection_error: z.string(),
});
export const meetingsSchema = z.array(
  z.object({
    id: z.number(),
    title: z.string(),
    starts: z.string(),
    status: z.string(),
    area_id: z.number(),
    audience: z.string(),
    joinable: z.boolean(),
    cancelled: z.boolean(),
    cancel_reason: z.string(),
    /** For whoever may change it: how many people get a message, and the link if staff typed it. */
    change: z
      .object({ invited: z.number(), join_uri: z.string().nullable() })
      .nullable(),
    can_import: z.boolean(),
    can_read: z.boolean(),
    can_associate: z.boolean(),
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
      in_audience: z.boolean(),
      seconds: z.number(),
      sessions: z.number(),
    }),
  ),
  without_matched_session: z.array(
    z.object({ user_id: z.number(), name: z.string() }),
  ),
});
