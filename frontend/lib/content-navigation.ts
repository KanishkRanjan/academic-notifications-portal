export const publicSections = {
  general: "/announcements",
  exam: "/examinations",
  policy: "/policies",
} as const;

export function publicSection(path: string) {
  return (Object.keys(publicSections) as (keyof typeof publicSections)[]).find(
    (key) => publicSections[key] === path,
  );
}

export const portalPaths = {
  overview: "/",
  ...publicSections,
  subject: "/subject-updates",
  timetable: "/class-card",
  forms: "/forms",
  polls: "/polls",
  meetings: "/meetings",
  inbox: "/inbox",
  workspace: "/workspace",
  builder: "/form-studio",
  access: "/permissions",
  roster: "/academic-administration",
  preferences: "/preferences",
  reports: "/reports",
} as const;

/** Where a message leads: to its meeting, or to the post itself. */
export const inboxHref = (row: { id: number; meeting_id: number | null }) =>
  row.meeting_id
    ? `${portalPaths.meetings}?meeting=${row.meeting_id}`
    : `${portalPaths.inbox}?post=${row.id}`;

export type View = keyof typeof portalPaths;

export function portalView(path: string, params: URLSearchParams): View {
  if (workspaceLocation(path)) return "workspace";
  if (path === "/" && params.has("meet")) return "meetings";
  return (
    (Object.keys(portalPaths) as View[]).find(
      (view) => portalPaths[view] === path,
    ) ?? "overview"
  );
}

export const workspaceTypes = [
  { id: "general", label: "Announcements", slug: "announcements" },
  { id: "exam", label: "Examinations", slug: "examinations" },
  { id: "policy", label: "Policies", slug: "policies" },
  { id: "subject", label: "Subjects", slug: "subjects" },
  { id: "forms", label: "Forms", slug: "forms" },
  { id: "timetable", label: "Timetables", slug: "timetables" },
] as const;

export type WorkspaceType = (typeof workspaceTypes)[number]["id"];
export type PublicationStatus = "drafts" | "published";

export function workspaceLocation(path: string) {
  const [, root, slug, status] = path.split("/");
  if (root !== "workspace") return null;
  const category = workspaceTypes.find((item) => item.slug === slug);
  if (!category || (status !== "unpublished" && status !== "published")) {
    return null;
  }
  return {
    category: category.id,
    publication:
      status === "published" ? ("published" as const) : ("drafts" as const),
  };
}

export function workspacePath(
  category: WorkspaceType,
  publication: PublicationStatus,
) {
  const slug = workspaceTypes.find((item) => item.id === category)?.slug;
  return `/workspace/${slug}/${publication === "drafts" ? "unpublished" : "published"}`;
}

export function supportsContentCategories(kind: string) {
  return kind === "general" || kind === "policy";
}

export const addTimetablePath = (batch?: number) =>
  `${workspacePath("timetable", "drafts")}?timetable=new${batch ? `&batches=${batch}` : ""}`;
