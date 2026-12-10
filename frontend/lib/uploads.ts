import { z } from "zod";
export const uploadStatusSchema = z.object({
  id: z.string(),
  filename: z.string(),
  scan: z.enum([
    "quarantined",
    "scanning",
    "clean",
    "rejected",
    "error",
    "bypassed",
  ]),
  detail: z.string(),
  attempts: z.number().int().nonnegative(),
  scanned_at: z.string().nullable(),
  can_retry: z.boolean(),
  removed: z.boolean(),
});
