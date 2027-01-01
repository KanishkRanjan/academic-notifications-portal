import { z } from "zod";
import { ZONE } from "./documents";
import {
  asking,
  copyOf,
  drop,
  forget,
  isOffline,
  keepReady,
  keeps,
  lost,
  noteRead,
  save,
} from "./saved";
import {
  changes,
  forgetPage,
  forgetVisit,
  nowVisiting,
  remember,
} from "./visited";
export const areaSchema = z.object({
  id: z.number(),
  name: z.string(),
  scope_id: z.number(),
  batch_id: z.number().nullable(),
  category_id: z.number(),
  permissions: z.array(z.string()),
});
export const topicUsageSchema = z.enum(["announcements", "policies", "both"]);
export type TopicUsage = z.infer<typeof topicUsageSchema>;

export const announcementTopicSchema = z.object({
  id: z.string(),
  label: z.string(),
  usage: topicUsageSchema,
});
export const topicCountsSchema = z.array(
  announcementTopicSchema.extend({ posts: z.number() }),
);
export const sessionSchema = z.object({
  csrf: z.string(),
  google_signin: z.boolean(),
  can_manage_announcement_topics: z.boolean(),
  announcement_topics: z.array(announcementTopicSchema),
  user: z
    .object({
      id: z.number(),
      name: z.string(),
      username: z.string(),
      registration: z.string().default(""),
      category: z.enum(["student", "management"]),
      super_admin: z.boolean(),
      must_change_password: z.boolean().default(false),
    })
    .nullable(),
  areas: z.array(areaSchema),
  categories: z.array(
    z.object({
      id: z.number(),
      name: z.string(),
      notification_rule: z.string(),
    }),
  ),
  integrations: z.object({
    email: z.string(),
    meet: z.string(),
    /** The key a device needs to accept notifications, or empty when they are off. */
    phone: z.string(),
  }),
});
export type Session = z.infer<typeof sessionSchema>;
/** One thing a post asks for, with the reader's own progress. Others get only the request. */
export const postRequestSchema = z.object({
  kind: z.enum(["link", "file", "confirm", "reply", "form", "poll"]),
  question: z.string(),
  options: z.array(z.string()),
  url: z.string(),
  title: z.string(),
  target: z.number().nullable(),
  due: z.string().nullable(),
  done: z.boolean(),
  at: z.string().nullable(),
  late: z.boolean(),
  closed: z.boolean(),
  reply: z
    .object({ choice: z.number().nullable(), text: z.string() })
    .nullable(),
});
export type PostRequest = z.infer<typeof postRequestSchema>;
/** What each kind of post is called wherever it is named: badges, page titles and the overview. */
export const POST_KINDS = {
  general: "Announcement",
  subject: "Subject update",
  exam: "Exam notice",
  policy: "Policy",
  timetable: "Class card",
  meeting: "Meeting",
};
/** The same requests as staff write them. */
export const requestFieldsSchema = z.object({
  acknowledgement: z.boolean(),
  question: z.string(),
  options: z.array(z.string()),
  form_id: z.number().nullable(),
  poll_id: z.number().nullable(),
  open_link: z.boolean(),
  open_file: z.boolean(),
});
export type RequestFields = z.infer<typeof requestFieldsSchema>;
const requestChoice = z.object({
  id: z.number(),
  title: z.string(),
  deadline: z.string(),
});
export const requestChoicesSchema = z.object({
  forms: z.array(requestChoice),
  polls: z.array(requestChoice),
});
export const postIconSchema = z.enum([
  "announcement",
  "lab",
  "exam",
  "policy",
  "library",
  "subject",
  "calendar",
  "holiday",
  "sport",
  "award",
  "transport",
  "food",
  "hostel",
  "fees",
  "computer",
  "health",
  "event",
  "placement",
  "important",
  "form",
]);
export type PostIconName = z.infer<typeof postIconSchema>;
export const postSchema = z.object({
  id: z.number(),
  revision_id: z.number(),
  number: z.number(),
  kind: z.string(),
  /** Inbox only: the meeting that a message is about. */
  meeting_id: z.number().nullable(),
  topics: z.array(announcementTopicSchema),
  title: z.string(),
  body: z.string(),
  summary: z.string(),
  // Policies only: what the policy is about, in one line.
  description: z.string(),
  icon: postIconSchema,
  area_id: z.number(),
  scope_id: z.number(),
  action_label: z.string(),
  action_url: z.string(),
  reminder_of: z.number().nullable(),
  announcement_notice: z.boolean(),
  area: z.string(),
  audience: z.string(),
  audience_keys: z.array(z.string()),
  subjects: z.array(z.object({ code: z.string(), name: z.string() })),
  category_id: z.number(),
  category: z.string(),
  author: z.string(),
  author_id: z.number(),
  effective_at: z.string(),
  published_at: z.string().nullable(),
  mandatory: z.boolean(),
  requests: z.array(postRequestSchema),
  excused: z.boolean(),
  // Inbox only: when it arrived, whether it is unread, what is left to do, and by when.
  at: z.string().optional(),
  unread: z.boolean().optional(),
  todo: z.boolean().optional(),
  due: z.string().nullable().optional(),
  reminded_at: z.string().optional(),
  reminder_note: z.string().optional(),
  eligible: z.boolean(),
  deadline: z.string().nullable(),
  state: z.string(),
});
export type Post = z.infer<typeof postSchema>;
export const detailSchema = postSchema.extend({
  // The reader's own seat or classes on a seating-plan or timetable notice; never public text.
  personal: z.array(z.string()).default([]),
  links: z.array(z.string()),
  current_revision: z.number().nullable(),
  historical: z.boolean(),
  upcoming: z.boolean(),
  history: z.array(
    z.object({
      id: z.number(),
      number: z.number(),
      summary: z.string(),
      effective_at: z.string(),
      author: z.string(),
    }),
  ),
  attachments: z.array(
    z.object({
      id: z.string(),
      filename: z.string(),
      mime: z.string(),
      scan: z.string(),
    }),
  ),
});
export type Detail = z.infer<typeof detailSchema>;
export const fieldSchema = z.object({
  id: z.string(),
  type: z.enum([
    "text",
    "textarea",
    "number",
    "date",
    "select",
    "radio",
    "checkbox",
    "multi",
    "upload",
  ]),
  label: z.string(),
  required: z.boolean().optional(),
  options: z.array(z.string()).optional(),
});
export type Field = z.infer<typeof fieldSchema>;
export const formSchema = z.object({
  id: z.number(),
  version_id: z.number(),
  number: z.number(),
  title: z.string(),
  /** What the form is for, in a sentence or two, or empty. */
  description: z.string(),
  icon: postIconSchema,
  author: z.string(),
  area_id: z.number(),
  audience: z.string(),
  audience_keys: z.array(z.string()),
  schema: z.object({ fields: z.array(fieldSchema) }),
  published: z.boolean(),
  published_at: z.string().nullable(),
  deadline: z.string(),
  editable: z.boolean(),
  eligible: z.boolean(),
  submitted: z.boolean(),
  receipt: z.string().nullable(),
  answers: z.record(z.string(), z.unknown()).nullable(),
  submitted_at: z.string().nullable(),
  updated_at: z.string().nullable(),
});
export type PortalForm = z.infer<typeof formSchema>;
export const pollSchema = z.object({
  id: z.number(),
  title: z.string(),
  area_id: z.number(),
  audience: z.string(),
  audience_keys: z.array(z.string()),
  options: z.array(z.string()),
  mode: z.enum(["identified", "anonymous"]),
  deadline: z.string(),
  opened: z.boolean(),
  /** Whether it was over when it was read. A copy on a device from before may not say. */
  closed: z.boolean().default(false),
  threshold: z.number(),
  /** Names what a voter reads, so that nobody votes in a poll that was corrected meanwhile. */
  version: z.string(),
  /** What this person may still correct. After the first vote it is only the deadline. */
  change: z.enum(["all", "deadline"]).nullable(),
  /** Whether this person is asked to vote. */
  eligible: z.boolean(),
  voted: z.boolean(),
  /** Only once this person voted or the poll closed. */
  results: z
    .object({
      total: z.number(),
      suppressed: z.boolean(),
      counts: z.array(z.number()),
    })
    .nullable(),
});
export type Poll = z.infer<typeof pollSchema>;
let csrf = "";
export class ApiError extends Error {
  readonly fields: Record<string, string[]>;
  constructor(message: string, fields: Record<string, string[]> = {}) {
    super(message);
    this.fields = fields;
  }
}
function apiError(raw: unknown, fallback: string, status?: number) {
  const parsed = z
    .object({
      detail: z.union([z.string(), z.array(z.string())]),
      fields: z.record(z.string(), z.array(z.string())).optional(),
    })
    .safeParse(raw);
  // Django's own words for a missing item name its model or only say "Not permitted."
  if (
    parsed.success &&
    (/matches the given query/.test(String(parsed.data.detail)) ||
      (status === 404 && String(parsed.data.detail) === "Not permitted."))
  )
    return new ApiError(
      "This is not available. It may have been removed, or you may not have access to it.",
    );
  return parsed.success
    ? new ApiError(String(parsed.data.detail), parsed.data.fields)
    : new ApiError(fallback);
}

/** Sent when Django says nobody is signed in, so a page left open can stop showing the last person. */
export const SIGNED_OUT = "portal:signed-out";

export const UNREACHABLE =
  "Could not reach the portal. Check your connection and try again.";
/** How long a page waits for the portal when this device has a copy to show. */
const PATIENCE = 4000;

/** The portal itself holds these for as long as it is open, so they need no second place. */
const OPENS = new Set([
  "session",
  "public/posts",
  "public/announcements",
  "public/audiences",
  "inbox",
  "forms",
  "polls",
]);

/** The longest that a page waits by itself when the portal says that too much was asked. */
const SHORT_WAIT = 5;

type Answer = { response: Response; raw: unknown } | null;
/** What is being read, so that two parts of a page that need the same thing ask for it once. */
const reading = new Map<string, { at: number; answer: Promise<Answer> }>();
const TOGETHER = 250;

/** The portal's answer, or null when it could not be reached. */
async function ask(path: string, body?: unknown): Promise<Answer> {
  if (body === undefined) {
    const same = reading.get(path);
    if (same && Date.now() - same.at < TOGETHER) return same.answer;
    const answer = send(path);
    reading.set(path, { at: Date.now(), answer });
    void answer
      .catch(() => {})
      .then(() => {
        if (reading.get(path)?.answer === answer) reading.delete(path);
      });
    return answer;
  }
  if (!changes(path)) return send(path, body);
  // What was read before this, or is on its way, may show how things were.
  const startAgain = () => {
    reading.clear();
    forgetVisit();
  };
  startAgain();
  return send(path, body).finally(startAgain);
}

/** Reads something for later, as `keepReady` does. Says whether the portal gave it. */
const readAhead = async (path: string) => !!(await ask(path))?.response.ok;
/** Reads pages a student has not opened today, so that they are there without a connection. */
export const prepare = (paths: string[]) => keepReady(paths, readAhead);

async function send(path: string, body?: unknown): Promise<Answer> {
  const asked = asking();
  const visit = nowVisiting();
  const go = () =>
    fetch("/api/" + path, {
      method: body === undefined ? "GET" : "POST",
      credentials: "same-origin",
      cache: "no-store",
      headers:
        body === undefined
          ? {}
          : { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).catch(() => null);
  let response = await go();
  // Reading is tried once more by itself. What somebody saves is sent again only by them.
  if (response?.status === 429 && body === undefined) {
    const seconds = Number(response.headers.get("Retry-After"));
    if (seconds > 0 && seconds <= SHORT_WAIT) {
      await new Promise((resolve) => setTimeout(resolve, seconds * 1000));
      response = await go();
    }
  }
  const raw: unknown = await response?.json().catch(() => null);
  // A server in front of the portal says this when the portal itself does not answer.
  if (!response || (raw === null && [502, 503, 504].includes(response.status)))
    return null;
  if (response.ok && body === undefined) {
    if (!OPENS.has(path)) remember(path, raw, visit);
    await save(path, raw, asked);
  }
  // What is gone from the portal is not readable without a connection either.
  if (response.status === 404 && body === undefined) {
    forgetPage(path);
    await drop(path);
  }
  return { response, raw };
}

export async function api<T>(
  path: string,
  schema: z.ZodType<T>,
  body?: unknown,
): Promise<T> {
  const answer = ask(path, body);
  if (body === undefined) {
    const late = Symbol("late");
    const first = await Promise.race([
      answer,
      new Promise<typeof late>((resolve) =>
        setTimeout(() => resolve(late), isOffline() ? 1000 : PATIENCE),
      ),
    ]);
    if (first === null || first === late) {
      const copy = await copyOf(path);
      const kept = copy ? schema.safeParse(copy.data) : null;
      if (copy && kept?.success) {
        lost();
        noteRead(path, copy.at);
        return kept.data;
      }
    }
  }
  const reached = await answer;
  if (!reached) {
    lost();
    throw new Error(UNREACHABLE);
  }
  const { response, raw } = reached;
  if (!response.ok) {
    const error = apiError(
      raw,
      "The request could not be completed.",
      response.status,
    );
    if (error.message === "Sign in to continue.")
      window.dispatchEvent(new Event(SIGNED_OUT));
    throw error;
  }
  if (path === "logout") {
    await forget();
    tellOtherTabs();
  }
  const parsed = schema.safeParse(raw);
  if (!parsed.success)
    throw new Error(
      "The server returned an unexpected response. Refresh the page and try again.",
    );
  if (body === undefined && keeps(path)) noteRead(path, Date.now());
  return parsed.data;
}
export async function loadSession() {
  const session = await api("session", sessionSchema);
  if (session.csrf) csrf = session.csrf;
  const person = session.user?.id ?? 0;
  // Other tabs of this browser still show whoever was signed in before.
  if (shown !== null && shown !== person) {
    forgetVisit();
    tellOtherTabs();
  }
  shown = person;
  return session;
}

/** Who this tab shows: a person's number, 0 for a visitor, null before the portal has said. */
let shown: number | null = null;
const tabs =
  typeof window === "undefined" || !("BroadcastChannel" in window)
    ? null
    : new BroadcastChannel("campus-person");
const tellOtherTabs = () => tabs?.postMessage(null);

/** Runs when another tab of this browser signed somebody in or out. */
export function onOtherTab(listener: () => void) {
  tabs?.addEventListener("message", listener);
  return () => tabs?.removeEventListener("message", listener);
}
export const okSchema = z.object({ ok: z.boolean() });
export async function upload(path: string, file: File, reason?: string) {
  const body = new FormData();
  body.set("file", file);
  if (reason !== undefined) body.set("reason", reason);
  const response = await fetch("/api/" + path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrf },
    body,
  }).catch(() => {
    throw new Error(UNREACHABLE);
  });
  forgetVisit();
  const result: unknown = await response.json().catch(() => null);
  if (!response.ok) throw apiError(result, "The file could not be uploaded.");
  return z.object({ id: z.string(), scan: z.string() }).parse(result);
}
/** Sends several files (and plain fields) as one multipart POST and parses the reply. */
export async function postFiles<T>(
  path: string,
  files: File[],
  fields: Record<string, string>,
  schema: z.ZodType<T>,
): Promise<T> {
  const body = new FormData();
  for (const file of files) body.append("files", file);
  for (const [key, value] of Object.entries(fields)) body.set(key, value);
  const response = await fetch("/api/" + path, {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrf },
    body,
  }).catch(() => {
    throw new Error(UNREACHABLE);
  });
  forgetVisit();
  const raw: unknown = await response.json().catch(() => null);
  if (!response.ok) throw apiError(raw, "The files could not be uploaded.");
  const parsed = schema.safeParse(raw);
  if (!parsed.success)
    throw new Error(
      "The server returned an unexpected response. Refresh the page and try again.",
    );
  return parsed.data;
}
/** "draft" as "Draft", for status words that come from the database. */
export const capital = (word: string) =>
  word.charAt(0).toUpperCase() + word.slice(1).replaceAll("_", " ");
export function dateLabel(value: string) {
  return new Date(value).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: ZONE,
  });
}

export function contentAllowed(
  area: Session["areas"][number],
  action: string,
  kind?: string,
): boolean {
  // The server lists every type that “Any type” stands for, and leaves out a type that is denied.
  return area.permissions.some((p) =>
    kind
      ? p === `content.${kind}.${action}`
      : p.startsWith("content.") &&
        p.split(".").length === 3 &&
        p.endsWith(`.${action}`),
  );
}

/** A version as Workspace shows it to the staff who may work on it. */
const workspacePostSchema = detailSchema.extend({
  asks: requestFieldsSchema.extend({ target_title: z.string() }),
  saved_at: z.string(),
  mandatory_set: z.boolean(),
  mandatory_reason: z.string(),
  taken_down: z.boolean(),
  /** Written by a seating plan, which it belongs to. */
  seating_plan: z.boolean(),
  /** For an unpublished version of a published post. `problem` says why it cannot be a quiet fix. */
  correction: z
    .object({
      students: z.number(),
      /** Whether the published version that starts last has started. */
      begun: z.boolean(),
      problem: z.string(),
      /** Planned versions that would later take the place of this one. */
      waiting: z.array(
        z.object({ title: z.string(), effective_at: z.string() }),
      ),
      /** Newer than the version this draft was started from, so the draft may lack its changes. */
      newer: z
        .object({ title: z.string(), effective_at: z.string() })
        .nullable(),
    })
    .nullable(),
  /** The start somebody chose, or null when it starts on publication. */
  starts: z.string().nullable(),
  /** Names this content, so that nobody approves or publishes something they have not seen. */
  version: z.string(),
  /** This person wrote it or changed its text or files, and so cannot approve it. */
  own_work: z.boolean(),
});
export type WorkspacePost = z.infer<typeof workspacePostSchema>;
export const workspaceSchema = z.object({
  drafts: z.array(workspacePostSchema),
  published: z.array(workspacePostSchema),
  forms: z.array(formSchema),
});
