import { z } from "zod";
import { ZONE } from "./documents";

const person = {
  user_id: z.number(),
  name: z.string(),
  username: z.string(),
  registration: z.string(),
  batch: z.string(),
};
const kind = z.enum(["general", "subject", "exam", "policy", "timetable"]);
export type Kind = z.infer<typeof kind>;

/** The lists a recipient can be in. Django decides them, so counts and rows always agree. */
export const groupSchema = z.enum([
  "missing",
  "not_opened",
  "opened_not_done",
  "late",
  "done",
  "excused",
]);
export type Group = z.infer<typeof groupSchema>;

export const choicesSchema = z.object({
  batches: z.array(
    z.object({ id: z.number(), label: z.string(), period: z.string() }),
  ),
  kinds: z.array(z.object({ id: kind, label: z.string() })),
});
export type Choices = z.infer<typeof choicesSchema>;

const postRowSchema = z.object({
  id: z.number(),
  revision_id: z.number(),
  number: z.number(),
  title: z.string(),
  kind,
  audience: z.string(),
  visible_from: z.string(),
  deadline: z.string().nullable(),
  acknowledgement: z.boolean(),
  important: z.boolean(),
  own_batches_only: z.boolean(),
  sent: z.number(),
  opened: z.number(),
  done: z.number(),
  missing: z.number(),
  overdue: z.number(),
});
export type PostRow = z.infer<typeof postRowSchema>;
export const postsSchema = z.array(postRowSchema);

export const studentRowSchema = z.object({
  ...person,
  batch_id: z.number().nullable(),
  last_login: z.string().nullable(),
  sent: z.number(),
  opened: z.number(),
  missing: z.number(),
  todo: z.number(),
  overdue: z.number(),
});
export type StudentRow = z.infer<typeof studentRowSchema>;
export const studentsSchema = z.array(studentRowSchema);

export const overviewSchema = z.object({
  totals: z.object({
    posts: z.number(),
    important: z.number(),
    attention: z.number(),
    sent: z.number(),
    opened: z.number(),
    missing: z.number(),
    overdue: z.number(),
  }),
  attention: z.array(postRowSchema),
  batches: z.array(
    z.object({
      id: z.number(),
      label: z.string(),
      sent: z.number(),
      opened: z.number(),
      required: z.number(),
      confirmed: z.number(),
      overdue: z.number(),
    }),
  ),
  students: z.array(studentRowSchema),
  students_behind: z.number(),
});

const recipientSchema = z.object({
  id: z.number(),
  ...person,
  batch_id: z.number().nullable(),
  opened_at: z.string().nullable(),
  acknowledged_at: z.string().nullable(),
  exempt_reason: z.string(),
  groups: z.array(groupSchema),
  email: z.string(),
  reason: z.string().nullable(),
  reminded_at: z.string().nullable(),
  can_remind: z.boolean(),
  blocked: z.string().nullable(),
});
export type RecipientRow = z.infer<typeof recipientSchema>;

const guestViewsSchema = z.object({
  enabled: z.boolean(),
  total: z.number().int().nonnegative(),
  first_day: z.string().nullable(),
  timezone: z.literal("UTC"),
  daily: z.array(
    z.object({ day: z.string(), views: z.number().int().nonnegative() }),
  ),
});
export type GuestViews = z.infer<typeof guestViewsSchema>;

const stateSchema = z.enum(["current", "replaced", "upcoming", "withdrawn"]);
export const postReportSchema = z.object({
  id: z.number(),
  revision_id: z.number(),
  number: z.number(),
  title: z.string(),
  kind,
  audience: z.string(),
  author: z.string(),
  visible_from: z.string(),
  deadline: z.string().nullable(),
  acknowledgement: z.boolean(),
  mandatory: z.boolean(),
  state: stateSchema,
  versions: z.array(
    z.object({
      revision_id: z.number(),
      number: z.number(),
      state: stateSchema,
    }),
  ),
  own_batches_only: z.boolean(),
  can_export: z.boolean(),
  can_remind: z.boolean(),
  totals: z.object({
    sent: z.number(),
    opened: z.number(),
    missing: z.number(),
    not_opened: z.number(),
    opened_not_done: z.number(),
    late: z.number(),
    done: z.number(),
    excused: z.number(),
  }),
  typical_seconds: z.number().nullable(),
  timeline: z.object({
    unit: z.enum(["hour", "day"]),
    points: z.array(
      z.object({ at: z.string(), opened: z.number(), total: z.number() }),
    ),
    later: z.number(),
  }),
  reminders: z.array(
    z.object({
      id: z.number(),
      at: z.string(),
      kind: z.enum(["staff", "due", "late", "weekly"]),
      by: z.string().nullable(),
      note: z.string(),
      students: z.number(),
      opened_after: z.number(),
      done_after: z.number(),
    }),
  ),
  batches: z.array(
    z.object({
      id: z.number().nullable(),
      label: z.string(),
      sent: z.number(),
      opened: z.number(),
      done: z.number(),
      missing: z.number(),
    }),
  ),
  recipients: z.array(recipientSchema),
  guest_views: guestViewsSchema.nullable(),
});
export type PostReport = z.infer<typeof postReportSchema>;

export const studentReportSchema = z.object({
  ...person,
  last_login: z.string().nullable(),
  posts: z.array(
    z.object({
      id: z.number(),
      item_id: z.number(),
      title: z.string(),
      kind,
      important: z.boolean(),
      acknowledgement: z.boolean(),
      visible_from: z.string(),
      deadline: z.string().nullable(),
      opened_at: z.string().nullable(),
      acknowledged_at: z.string().nullable(),
      exempt_reason: z.string(),
      reminded_at: z.string().nullable(),
      groups: z.array(groupSchema),
    }),
  ),
  forms: z.array(
    z.object({
      type: z.enum(["form", "poll"]),
      id: z.number(),
      title: z.string(),
      deadline: z.string(),
      closed: z.boolean(),
      finished: z.boolean(),
    }),
  ),
});
export type StudentReport = z.infer<typeof studentReportSchema>;

const askedSchema = {
  id: z.number(),
  title: z.string(),
  audience: z.string(),
  deadline: z.string(),
  open: z.boolean(),
  asked: z.number(),
  finished: z.number(),
};
export const formsSchema = z.object({
  forms: z.array(
    z.object({ ...askedSchema, number: z.number(), replaced: z.boolean() }),
  ),
  polls: z.array(
    z.object({ ...askedSchema, mode: z.enum(["identified", "anonymous"]) }),
  ),
});

const answerSchema = z.union([
  z.string(),
  z.number(),
  z.boolean(),
  z.array(z.string()),
  z.object({ id: z.string(), filename: z.string(), scan: z.string() }),
  z.null(),
]);
export type Answer = z.infer<typeof answerSchema>;
const finisher = {
  ...person,
  batch_id: z.number().nullable(),
  finished: z.boolean(),
};
export const formReportSchema = z.object({
  id: z.number(),
  title: z.string(),
  number: z.number(),
  audience: z.string(),
  deadline: z.string(),
  open: z.boolean(),
  can_export: z.boolean(),
  questions: z.array(
    z.object({
      id: z.string(),
      label: z.string(),
      type: z.string(),
      required: z.boolean(),
      answered: z.number(),
      blank: z.number(),
      options: z.array(z.object({ label: z.string(), count: z.number() })),
      range: z
        .object({
          lowest: z.string(),
          highest: z.string(),
          average: z.string().nullable(),
        })
        .nullable(),
    }),
  ),
  people: z.array(
    z.object({
      ...finisher,
      submitted_at: z.string().nullable(),
      edited_at: z.string().nullable(),
      answers: z.array(answerSchema).nullable(),
    }),
  ),
});
export type FormReport = z.infer<typeof formReportSchema>;

export const pollReportSchema = z.object({
  id: z.number(),
  title: z.string(),
  mode: z.enum(["identified", "anonymous"]),
  options: z.array(z.string()),
  audience: z.string(),
  deadline: z.string(),
  open: z.boolean(),
  can_export: z.boolean(),
  results: z
    .object({
      total: z.number(),
      suppressed: z.boolean(),
      counts: z.array(z.number()),
    })
    .nullable(),
  people: z.array(z.object({ ...finisher, choice: z.number().nullable() })),
});
export type PollReport = z.infer<typeof pollReportSchema>;

export const remindSchema = z.object({
  reminded: z.number(),
  left_out: z.number(),
});

export const KIND_NAMES: Record<Kind, string> = {
  general: "Announcement",
  subject: "Subject update",
  exam: "Examination",
  policy: "Policy",
  timetable: "Timetable",
};

/** A moment in the college's time, such as "22 Dec, 14:05". */
export function moment(value: string) {
  return new Date(value).toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
    timeZone: ZONE,
  });
}

export function day(value: string) {
  return new Date(value).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    timeZone: ZONE,
  });
}

/** "3 days", for how long something took or how late it is. */
export function duration(seconds: number) {
  const units: [number, string][] = [
    [86400, "day"],
    [3600, "hour"],
    [60, "minute"],
  ];
  for (const [size, name] of units) {
    const count = Math.round(seconds / size);
    if (count >= 1) return `${count} ${name}${count === 1 ? "" : "s"}`;
  }
  return "under a minute";
}

export function plural(count: number, one: string, many = one + "s") {
  return `${count.toLocaleString("en-IN")} ${count === 1 ? one : many}`;
}

/** Whether a deadline has passed, in words. */
export function dueLabel(deadline: string) {
  const late = (Date.now() - new Date(deadline).getTime()) / 1000;
  return late > 0
    ? `${duration(late)} late`
    : `due in ${duration(-late)}, ${moment(deadline)}`;
}
