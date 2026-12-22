import { z } from "zod";

/** The kinds Django builds an audience tree for. The category follows the kind. */
export type AudienceKind =
  | "general"
  | "exam"
  | "policy"
  | "subject"
  | "timetable"
  | "form"
  | "poll"
  | "meeting";

export type AudienceNode = {
  key: string | null;
  label: string;
  summary: string;
  count: number;
  children: AudienceNode[];
};

export const audienceNodeSchema: z.ZodType<AudienceNode> = z.lazy(() =>
  z.object({
    key: z.string().nullable(),
    label: z.string(),
    summary: z.string(),
    count: z.number(),
    children: z.array(audienceNodeSchema),
  }),
);

/** The public tree readers filter by: every current audience, without counts. */
export type ReadingNode = {
  key: string | null;
  label: string;
  summary: string;
  children: ReadingNode[];
};

export const readingNodeSchema: z.ZodType<ReadingNode> = z.lazy(() =>
  z.object({
    key: z.string().nullable(),
    label: z.string(),
    summary: z.string(),
    children: z.array(readingNodeSchema),
  }),
);

export const audienceCountSchema = z.object({ count: z.number() });

export function students(count: number) {
  return `${count} ${count === 1 ? "student" : "students"}`;
}
