import { z } from "zod";

/** Where a role or override applies. Rows without an id cannot be picked. */
export type ScopeNode = {
  id: number | null;
  label: string;
  summary: string;
  sections: string[];
  children: ScopeNode[];
};
const scopeNodeSchema: z.ZodType<ScopeNode> = z.lazy(() =>
  z.object({
    id: z.number().nullable(),
    label: z.string(),
    summary: z.string(),
    sections: z.array(z.string()),
    children: z.array(scopeNodeSchema),
  }),
);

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
  scope_tree: z.array(scopeNodeSchema),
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
  scope: z.string(),
  can_sync: z.boolean(),
  can_baseline: z.boolean(),
  capabilities: z.array(z.string()),
  catalogue: z.array(z.lazy(() => catalogueEntrySchema)),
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

export const catalogueEntrySchema = z.object({
  key: z.string(),
  group: z.string(),
  label: z.string(),
  description: z.string(),
  global_only: z.boolean(),
  owner_only: z.boolean(),
  danger: z.boolean(),
});
export type CatalogueEntry = z.infer<typeof catalogueEntrySchema>;

export const assignmentStatusSchema = z.enum([
  "scheduled",
  "active",
  "ended",
  "removed",
]);

export const rolesSchema = z.object({
  is_owner: z.boolean(),
  time_zone: z.string(),
  can_manage: z.boolean(),
  can_assign: z.boolean(),
  can_audit: z.boolean(),
  catalogue: z.array(catalogueEntrySchema),
  delegatable: z.array(z.string()),
  roles: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      description: z.string(),
      rank: z.number(),
      capabilities: z.array(z.string()),
      google_required: z.boolean(),
      members: z.number(),
      can_edit: z.boolean(),
      can_assign: z.boolean(),
      locked_reason: z.string(),
    }),
  ),
  scope_tree: z.array(scopeNodeSchema),
  users: z.array(
    z.object({ id: z.number(), name: z.string(), username: z.string() }),
  ),
  assignments: z.array(
    z.object({
      id: z.number(),
      user_id: z.number(),
      role_id: z.number(),
      role: z.string(),
      scope_id: z.number(),
      scope: z.string(),
      starts: z.string(),
      ends: z.string().nullable(),
      status: assignmentStatusSchema,
      assigned_by: z.string(),
      reason: z.string(),
      revoked_at: z.string().nullable(),
    }),
  ),
});
export type RolesData = z.infer<typeof rolesSchema>;

export const impactSchema = z.object({
  added: z.array(z.string()),
  removed: z.array(z.string()),
  people: z.array(z.string()),
  scopes: z.array(z.string()),
  assignments: z.number(),
});

export const explainSchema = z.object({
  permissions: z.array(z.string()),
  not_counted: z.array(
    z.object({
      role: z.string(),
      scope: z.string(),
      status: z.enum(["scheduled", "ended"]),
      starts: z.string(),
      ends: z.string().nullable(),
    }),
  ),
  bypass: z.boolean(),
  person: z.string(),
  owner: z.boolean(),
  synced: z.boolean(),
  section: z.string(),
  scope: z.string(),
  stages: z.array(
    z.object({
      stage: z.string(),
      reason: z.string().optional(),
      source: z.string().optional(),
      roles: z.array(z.string()).optional(),
      allows: z.array(z.string()).optional(),
      denies: z.array(z.string()).optional(),
      permissions: z.array(z.string()).optional(),
    }),
  ),
});

export const auditSchema = z.array(
  z.object({
    id: z.number(),
    actor: z.string(),
    action: z.string(),
    target: z.string(),
    reason: z.string(),
    details: z.record(z.string(), z.unknown()),
    at: z.string(),
  }),
);
