import type { Post } from "../lib/api";
import { updatePortalParams } from "../lib/portal-location";

/** The filter for posts from subjects that this student does not take. */
const OTHER = "other";

const has = (post: Post, code: string) =>
  post.subjects.some((subject) => subject.code === code);

/** Two subjects can share a name, such as a theory course and its lab. */
function subjectsIn(posts: Post[]) {
  const subjects = [
    ...new Map(
      posts.flatMap((post) => post.subjects.map((s) => [s.code, s] as const)),
    ).values(),
  ].sort((a, b) => a.name.localeCompare(b.name));
  return subjects.map(({ code, name }) => ({
    code,
    label: subjects.some((s) => s.name === name && s.code !== code)
      ? `${name} (${code})`
      : name,
  }));
}

export const subjectNames = (post: Post) =>
  post.subjects.map(({ name }) => name).join(", ");

/**
 * What the Subject updates page lists. A student starts with the posts sent to them, and a search
 * covers every subject. Everyone else sees every subject.
 */
export function subjectFeed(posts: Post[], params: URLSearchParams) {
  const all = posts.filter((post) => post.kind === "subject");
  const mine = all.filter((post) => post.eligible);
  const others = mine.length ? all.filter((post) => !post.eligible) : [];
  const own = subjectsIn(mine);
  const choices = mine.length ? own : subjectsIn(all);
  const chosen = params.get("subject") ?? "";
  const selected =
    (chosen === OTHER && others.length) ||
    subjectsIn(all).some(({ code }) => code === chosen)
      ? chosen
      : "";
  let listed = mine.length && !params.get("q") ? mine : all;
  if (selected === OTHER) listed = others;
  else if (selected)
    listed = (own.some(({ code }) => code === selected) ? mine : all).filter(
      (post) => has(post, selected),
    );
  return {
    posts: listed,
    choices,
    selected,
    student: mine.length > 0,
    others: others.length > 0,
  };
}

/** A student gets a button for each of their subjects. A visitor could need hundreds, so a menu. */
export function SubjectFilter({
  choices,
  selected,
  student,
  others,
}: Omit<ReturnType<typeof subjectFeed>, "posts">) {
  const choose = (subject: string) =>
    updatePortalParams({ subject: subject || null });
  if (!student)
    return choices.length > 1 ? (
      <label className="subject-menu">
        <span className="visually-hidden">Subject</span>
        <select
          value={selected}
          onChange={(event) => choose(event.target.value)}
        >
          <option value="">All subjects</option>
          {choices.map(({ code, label }) => (
            <option key={code} value={code}>
              {label}
            </option>
          ))}
        </select>
      </label>
    ) : null;
  const buttons = [
    { code: "", label: "All" },
    ...choices,
    ...(others ? [{ code: OTHER, label: "Other subjects" }] : []),
  ];
  if (buttons.length < 3) return null;
  return (
    <div
      className="announcement-kinds subject-kinds"
      role="group"
      aria-label="Subject"
    >
      {buttons.map(({ code, label }) => (
        <button
          key={code}
          type="button"
          aria-pressed={selected === code}
          onClick={() => choose(code)}
        >
          {label}
        </button>
      ))}
    </div>
  );
}
