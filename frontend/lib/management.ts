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
});
export type Management = z.infer<typeof managementSchema>;
/** One page of emails and device notifications, newest first. */
export const deliveriesSchema = z.object({
  rows: z.array(
    z.object({
      id: z.number(),
      recipient: z.string(),
      username: z.string(),
      title: z.string(),
      version: z.number(),
      channel: z.enum(["email", "phone"]),
      status: z.string(),
      attempts: z.number(),
      error: z.string(),
      next_attempt: z.string(),
      reason: z.string(),
      /** Why a failed message cannot be sent again. */
      blocked: z.string(),
    }),
  ),
  more: z.boolean(),
  /** How many failed messages this person can send again, on all pages. */
  failed: z.number(),
});
export const retriedSchema = z.object({ count: z.number() });
export type Delivery = z.infer<typeof deliveriesSchema>["rows"][number];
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
      name: z.string(),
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
      version: z.string(),
      members: z.number(),
      can_edit: z.boolean(),
      can_assign: z.boolean(),
      locked_reason: z.string(),
    }),
  ),
  scope_tree: z.array(scopeNodeSchema),
  users: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      username: z.string(),
      can_assign: z.boolean(),
    }),
  ),
  assignments: z.array(
    z.object({
      id: z.number(),
      user_id: z.number(),
      person: z.string(),
      username: z.string(),
      active: z.boolean(),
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
      can_remove: z.boolean(),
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

export const auditSchema = z.object({
  rows: z.array(
    z.object({
      id: z.number(),
      actor: z.string(),
      action: z.string(),
      /** The post, person or other thing it was done to, when this reader may see its name. */
      about: z.string(),
      reason: z.string(),
      details: z.record(z.string(), z.unknown()),
      at: z.string(),
    }),
  ),
  /** Whether there are older entries than these. */
  more: z.boolean(),
});
