import { z } from "zod";
export const onboardingSchema = z.object({
  staff: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      username: z.string(),
      email: z.string(),
      active: z.boolean(),
      protected: z.boolean(),
    }),
  ),
  invitations: z.array(
    z.object({
      id: z.string(),
      user_id: z.number(),
      username: z.string(),
      email: z.string(),
      created: z.string(),
      status: z.string(),
      attempts: z.number(),
      error: z.string(),
      pending: z.boolean(),
    }),
  ),
  imports: z.array(
    z.object({
      id: z.string(),
      count: z.number(),
      confirmed: z.boolean(),
      created: z.string(),
    }),
  ),
});
export const importPreviewSchema = z.object({
  id: z.string().nullable(),
  rows: z.array(
    z.object({
      row: z.number(),
      username: z.string(),
      email: z.string(),
      first_name: z.string(),
      last_name: z.string(),
      registration: z.string(),
    }),
  ),
  errors: z.array(
    z.object({ row: z.number(), field: z.string(), message: z.string() }),
  ),
  confirmed: z.boolean(),
});
export type RecoveryMode =
  { kind: "request" } | { kind: "reset"; uid: string; token: string };
