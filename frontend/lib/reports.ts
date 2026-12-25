import { z } from "zod";
import { postIconSchema } from "./api";
import { collegeDaySchema, scheduleSchema, ZONE } from "./documents";

const person = {
  user_id: z.number(),
  name: z.string(),
  username: z.string(),
  registration: z.string(),
  batch: z.string(),
};
const kind = z.enum(["general", "subject", "exam", "policy", "timetable"]);
export type Kind = z.infer<typeof kind>;

const requestKind = z.enum([
  "link",
  "file",
  "confirm",
  "reply",
  "form",
  "poll",
]);
export type RequestKind = z.infer<typeof requestKind>;

/** The lists a recipient can be in. Django decides them, so counts and rows always agree. */
export const groupSchema = z.enum([
  "missing",
  "not_opened",
  "opened_not_done",
  "late",
  "done",
  "excused",
  ...requestKind.options.map((kind) => `todo_${kind}` as const),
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
  asks: z.boolean(),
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
      finished: z.number(),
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
  steps: z.partialRecord(
    requestKind,
    z.object({
      done: z.boolean(),
      at: z.string().nullable(),
      late: z.boolean(),
    }),
  ),
  reply: z
    .object({
      choice: z.number().nullable(),
      text: z.string(),
      changed_at: z.string().nullable(),
    })
    .nullable(),
  exempt_reason: z.string(),
  groups: z.array(groupSchema),
  email: z.string(),
  phone: z.string(),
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
  requests: z.array(
    z.object({
      kind: requestKind,
      title: z.string(),
      question: z.string(),
      options: z.array(z.object({ label: z.string(), count: z.number() })),
      due: z.string().nullable(),
      asked: z.number(),
      done: z.number(),
    }),
  ),
  hidden_requests: z.array(requestKind),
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
      done_after: z.number().nullable(),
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
      asks: z.boolean(),
      left: z.array(requestKind),
      visible_from: z.string(),
      due: z.string().nullable(),
      opened_at: z.string().nullable(),
      done_at: z.string().nullable(),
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

/** A request as a column heading, and what a student who has not done it is missing. */
export const REQUEST_NAMES: Record<
  RequestKind,
  { column: string; todo: string }
> = {
  link: { column: "Opened the link", todo: "Link not opened" },
  file: { column: "Opened the file", todo: "File not opened" },
  confirm: { column: "Confirmed", todo: "Not confirmed" },
  reply: { column: "Replied", todo: "No reply" },
  form: { column: "Filled in the form", todo: "Form not filled in" },
  poll: { column: "Answered the poll", todo: "Poll not answered" },
};

// --- the overview -------------------------------------------------------------------------------

const homeTask = z.object({
  type: z.enum(["post", "form", "poll"]),
  id: z.number(),
  title: z.string(),
  icon: postIconSchema,
  left: z.array(requestKind),
  due: z.string().nullable(),
});
export type HomeTask = z.infer<typeof homeTask>;
const homeWaiting = z.object({
  type: z.enum(["post", "form", "timetable", "seating", "email"]),
  id: z.union([z.number(), z.string()]),
  title: z.string(),
  kind: z.enum([...kind.options, "form", "seating", "email"]),
  step: z.enum([
    "finish",
    "open",
    "approve",
    "publish",
    "check",
    "fix",
    "retry",
  ]),
  detail: z.string(),
  count: z.number(),
});
export type HomeWaiting = z.infer<typeof homeWaiting>;
const homeMeetings = z.array(
  z.object({
    id: z.number(),
    title: z.string(),
    starts: z.string(),
    minutes: z.number().nullable(),
    audience: z.string(),
    group: z.string().nullable(),
  }),
);
const collegeClasses = z.array(
  collegeDaySchema.shape.sessions.element.omit({ overlaps: true }),
);
/** What Django lets this person see. A section their role does not allow is null. */
export const homeSchema = z.object({
  student: z
    .object({
      tasks: z.array(homeTask),
      classes: z.object({
        date: z.string().nullable(),
        sessions: scheduleSchema.shape.classes.shape.sessions,
        covered: z.boolean(),
        /** The college day this was read on, and the name of its holiday. */
        today: z.string(),
        holiday: z.string().nullable(),
        /** Whether the student is in a batch now. */
        placed: z.boolean(),
      }),
      seats: scheduleSchema.shape.seats,
      meetings: homeMeetings,
    })
    .nullable(),
  staff: z
    .object({
      waiting: z.array(homeWaiting).nullable(),
      missing: z.array(postRowSchema).nullable(),
      actions: z.array(
        z.enum(["announcement", "form", "timetable", "batches", "meeting"]),
      ),
      today: z.object({
        classes: z.number(),
        holiday: z.string().nullable(),
        now: collegeClasses,
        next: collegeClasses,
        missing: collegeDaySchema.shape.missing,
        meetings: homeMeetings,
      }),
    })
    .nullable(),
});
export type Home = z.infer<typeof homeSchema>;

/** A moment in the college's time, such as "22 Dec, 14:05". Another year is named. */
export function moment(value: string, timeZone = ZONE) {
  const year = (at: Date) =>
    at.toLocaleString("en-IN", { year: "numeric", timeZone });
  const at = new Date(value);
  return at.toLocaleString("en-IN", {
    day: "numeric",
    month: "short",
    ...(year(at) !== year(new Date()) && { year: "numeric" }),
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone,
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
