import { z } from "zod";
export const ruleSchema = z.enum(["inherit", "forced", "choice", "optional"]);
export const managementSchema = z.object({
  rules: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      rule: ruleSchema,
      effective: ruleSchema,
    }),
  ),
  areas: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      scope: z.string(),
      scope_path: z.array(z.string()),
    }),
  ),
  deliveries: z.array(
    z.object({
      id: z.number(),
      recipient: z.string(),
      username: z.string(),
      title: z.string(),
      version: z.number(),
      status: z.string(),
      attempts: z.number(),
      error: z.string(),
      next_attempt: z.string(),
      reason: z.string(),
    }),
  ),
  polls: z.array(
    z.object({
      id: z.number(),
      title: z.string(),
      mode: z.enum(["identified", "anonymous"]),
      options: z.array(z.string()),
      can_export: z.boolean(),
    }),
  ),
});
export type Management = z.infer<typeof managementSchema>;
export const reportsSchema = z.array(
  z.object({
    revision_id: z.number(),
    area_id: z.number(),
    acknowledgement: z.boolean(),
    can_export: z.boolean(),
    title: z.string(),
    number: z.number(),
    recipients: z.number(),
    opened: z.number(),
    acknowledged: z.number(),
    pending: z.number(),
    failed_email: z.number(),
  }),
);
export const recipientSchema = z.object({
  id: z.number(),
  user_id: z.number(),
  user__username: z.string(),
  user__first_name: z.string(),
  user__last_name: z.string(),
  opened_at: z.string().nullable(),
  acknowledged_at: z.string().nullable(),
  exempt_reason: z.string(),
  batch_id: z.number().nullable(),
  batch__name: z.string().nullable(),
  batch__year__number: z.number().nullable(),
  batch__period__name: z.string().nullable(),
});
export const guestViewsSchema = z.object({
  enabled: z.boolean(),
  total: z.number().int().nonnegative(),
  first_day: z.string().nullable(),
  timezone: z.literal("UTC"),
  daily: z.array(
    z.object({ day: z.string(), views: z.number().int().nonnegative() }),
  ),
});
export const contentReportSchema = z.object({
  guest_views: guestViewsSchema,
  recipients: z.array(recipientSchema),
  outbox: z.array(
    z.object({
      id: z.number(),
      recipient_id: z.number(),
      status: z.string(),
      attempts: z.number(),
      error: z.string(),
    }),
  ),
});
export const personalSchema = z.array(
  z.object({
    id: z.number(),
    title: z.string(),
    number: z.number(),
    opened_at: z.string().nullable(),
    acknowledged_at: z.string().nullable(),
    exempt_reason: z.string(),
  }),
);
export const pollReportSchema = z.object({
  mode: z.enum(["identified", "anonymous"]),
  people: z.array(
    z.object({ id: z.number(), username: z.string(), voted: z.boolean() }),
  ),
  aggregate: z
    .object({
      total: z.number(),
      suppressed: z.boolean(),
      counts: z.array(z.number()),
    })
    .optional(),
  answers: z
    .array(
      z.object({
        participation__user__username: z.string(),
        choice: z.number(),
      }),
    )
    .optional(),
});
export const controlsSchema = z.object({
  id: z.number(),
  synced: z.boolean(),
  category: z.string(),
  scope_id: z.number(),
  can_sync: z.boolean(),
  can_baseline: z.boolean(),
  capabilities: z.array(z.string()),
  roles: z.array(z.object({ id: z.number(), name: z.string() })),
  users: z.array(
    z.object({ id: z.number(), name: z.string(), username: z.string() }),
  ),
  overwrites: z.array(
    z.object({
      id: z.number(),
      scope_id: z.number(),
      scope: z.string(),
      role_id: z.number().nullable(),
      member_id: z.number().nullable(),
      allows: z.array(z.string()),
      denies: z.array(z.string()),
      expires: z.string().nullable(),
    }),
  ),
});
