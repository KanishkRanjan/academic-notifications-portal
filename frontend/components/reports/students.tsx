"use client";
import { useState } from "react";
import {
  routeId,
  updatePortalParams,
  usePortalLocation,
} from "../../lib/portal-location";
import {
  dueLabel,
  KIND_NAMES,
  moment,
  plural,
  REQUEST_NAMES,
  studentReportSchema,
  studentsSchema,
  type StudentReport,
} from "../../lib/reports";
import { openPost } from "./overview";
import {
  DetailHeading,
  Filters,
  ListChoice,
  Loading,
  Stat,
  StudentName,
  matches,
  useFilters,
  useReport,
} from "./shared";
import { usePage } from "../interaction";

export function Students({
  canExport,
}: {
  /** Whether this person may download reports about this type of post, or about any without one. */
  canExport: (kind: string | null) => boolean;
}) {
  const { params } = usePortalLocation();
  const student = routeId(params, "student");
  return student ? (
    <Student key={student} id={student} />
  ) : (
    <StudentList canExport={canExport} />
  );
}

const LISTS = [
  { id: "all", label: "Everyone" },
  { id: "overdue", label: "Overdue" },
  { id: "todo", label: "Something to do" },
  { id: "never", label: "Never signed in" },
] as const;
type List = (typeof LISTS)[number]["id"];

function StudentList({
  canExport,
}: {
  canExport: (kind: string | null) => boolean;
}) {
  const { params } = usePortalLocation();
  const filters = useFilters();
  const report = useReport("reports/students" + filters, studentsSchema);
  const [term, setTerm] = useState("");
  const [list, setList] = useState<List>("all");
  const all = report.data ?? [];
  const inList = (id: List) =>
    all.filter(
      (s) =>
        id === "all" ||
        (id === "overdue" && s.overdue > 0) ||
        (id === "todo" && s.todo > 0) ||
        (id === "never" && !s.last_login),
    );
  const rows = inList(list).filter((s) => matches(s, term));
  const page = usePage(rows, `${filters} ${list} ${term}`);
  return (
    <section aria-label="Students">
      <Filters />
      <Loading report={report}>
        <div className="report-tools">
          <ListChoice
            label="Students to show"
            selected={list}
            onSelect={setList}
            options={LISTS.map((l) => ({ ...l, count: inList(l.id).length }))}
          />
          <label className="field">
            Find a student
            <input
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              placeholder="Name or roll number"
            />
          </label>
          {canExport(params.get("kind")) && all.length > 0 && (
            <a className="button" href={"/api/export/students" + filters}>
              Download all
            </a>
          )}
        </div>
        {rows.length ? (
          <div
            className="table-wrap"
            role="region"
            aria-label="Students"
            tabIndex={0}
          >
            <table className="report-table stacked-table">
              <thead>
                <tr>
                  <th>Student</th>
                  <th>Opened</th>
                  <th>To do</th>
                  <th>Overdue</th>
                  <th>Last sign-in</th>
                </tr>
              </thead>
              <tbody>
                {page.rows.map((s) => (
                  <tr key={s.user_id}>
                    <td>
                      <StudentName person={s} />
                    </td>
                    <td data-label="Opened">
                      {s.opened} of {s.sent}
                    </td>
                    <td data-label="To do">{s.todo}</td>
                    <td data-label="Overdue">
                      {s.overdue ? (
                        <span className="is-late">{s.overdue}</span>
                      ) : (
                        0
                      )}
                    </td>
                    <td data-label="Last sign-in">
                      {s.last_login ? moment(s.last_login) : "Never"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {page.more}
          </div>
        ) : (
          <p className="empty">
            {all.length
              ? "No students match."
              : "No students received a post for these filters."}
          </p>
        )}
      </Loading>
    </section>
  );
}

type StudentPost = StudentReport["posts"][number];

function status(post: StudentPost) {
  if (post.exempt_reason && post.groups.includes("excused"))
    return `Excused: ${post.exempt_reason}`;
  if (post.groups.includes("missing"))
    return [
      !post.opened_at && "Not opened while signed in",
      ...post.left.map((kind) => REQUEST_NAMES[kind].todo),
    ]
      .filter(Boolean)
      .join(", ");
  if (post.asks)
    return `Done${post.done_at ? ` ${moment(post.done_at)}` : ""}${post.groups.includes("late") ? ", late" : ""}`;
  return post.opened_at ? `Opened ${moment(post.opened_at)}` : "";
}

function PostLines({ posts }: { posts: StudentPost[] }) {
  return (
    <ul className="student-lines">
      {posts.map((post) => (
        <li key={post.id}>
          <div>
            <button
              type="button"
              className="text-button report-name"
              onClick={() => openPost(post.item_id)}
            >
              {post.title}
            </button>
            <small>
              {KIND_NAMES[post.kind]} · posted {moment(post.visible_from)}
              {post.reminded_at && ` · reminded ${moment(post.reminded_at)}`}
            </small>
          </div>
          <span>
            {status(post)}
            {post.groups.includes("missing") && post.due && (
              <small className={post.groups.includes("late") ? "is-late" : ""}>
                {dueLabel(post.due)}
              </small>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}

export function Student({
  id,
  onlyForms = false,
}: {
  id: number;
  /** For staff who see forms and polls, but no reports of posts and no list of students. */
  onlyForms?: boolean;
}) {
  const report = useReport(`reports/students/${id}`, studentReportSchema);
  const data = report.data;
  const missing = data?.posts.filter((p) => p.groups.includes("missing")) ?? [];
  const rest = data?.posts.filter((p) => !p.groups.includes("missing")) ?? [];
  return (
    <section aria-label="One student">
      <Loading report={report}>
        {data && (
          <>
            <DetailHeading
              title={data.name}
              back={onlyForms ? "Forms & polls" : "All students"}
              close={() => updatePortalParams({ student: null })}
            >
              <p className="muted">
                {[data.registration || data.username, data.batch].join(" · ")} ·{" "}
                {data.last_login
                  ? `Last signed in ${moment(data.last_login)}`
                  : "Has never signed in"}
              </p>
            </DetailHeading>
            {!onlyForms && (
              <>
                <dl className="report-stats">
                  <Stat
                    label="Opened while signed in"
                    value={data.posts.filter((p) => p.opened_at).length}
                    hint={`of ${plural(data.posts.length, "post")} since they joined`}
                  />
                  <Stat
                    label="Something still to do"
                    value={missing.filter((p) => p.asks).length}
                  />
                  <Stat
                    label="Overdue"
                    value={
                      missing.filter((p) => p.groups.includes("late")).length
                    }
                  />
                </dl>
                <h3>Missing now</h3>
                {missing.length ? (
                  <PostLines posts={missing} />
                ) : (
                  <p className="empty">Nothing missing.</p>
                )}
              </>
            )}
            {data.forms.length > 0 && (
              <>
                <h3>Forms and polls</h3>
                <ul className="student-lines">
                  {data.forms.map((f) => (
                    <li key={f.type + f.id}>
                      <div>
                        <button
                          type="button"
                          className="text-button report-name"
                          onClick={() =>
                            updatePortalParams({
                              tab: "forms",
                              student: null,
                              [f.type]: String(f.id),
                            })
                          }
                        >
                          {f.title}
                        </button>
                        <small>{f.type === "form" ? "Form" : "Poll"}</small>
                      </div>
                      <span>
                        {f.finished
                          ? "Finished"
                          : f.closed
                            ? "Closed without an answer"
                            : "Not finished"}
                        {!f.finished && !f.closed && (
                          <small>{dueLabel(f.deadline)}</small>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              </>
            )}
            {rest.length > 0 && (
              <>
                <h3>Done</h3>
                <PostLines posts={rest} />
              </>
            )}
            <p className="fine-print">
              Only posts, forms and polls you have permission to report on are
              listed, from every academic year.
              {!onlyForms &&
                " The list of students counts only the time that is chosen there."}
            </p>
          </>
        )}
      </Loading>
    </section>
  );
}
