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
});
export type RecoveryMode =
  { kind: "request" } | { kind: "reset"; uid: string; token: string };
