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
  usePage,
  useReport,
} from "./shared";

export function Students({ canExport }: { canExport: boolean }) {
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
  { id: "todo", label: "Something to confirm" },
  { id: "never", label: "Never signed in" },
] as const;
type List = (typeof LISTS)[number]["id"];

function StudentList({ canExport }: { canExport: boolean }) {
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
          {canExport && all.length > 0 && (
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
            <table className="report-table">
              <thead>
                <tr>
                  <th>Student</th>
                  <th>Opened</th>
                  <th>To confirm</th>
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
                    <td data-label="To confirm">{s.todo}</td>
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
    return post.acknowledgement
      ? post.opened_at
        ? "Opened, not confirmed"
        : "Not opened while signed in, not confirmed"
      : "Not opened while signed in";
  if (post.acknowledged_at)
    return `Confirmed ${moment(post.acknowledged_at)}${post.groups.includes("late") ? ", late" : ""}`;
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
            {post.groups.includes("missing") &&
              post.acknowledgement &&
              post.deadline && (
                <small
                  className={post.groups.includes("late") ? "is-late" : ""}
                >
                  {dueLabel(post.deadline)}
                </small>
              )}
          </span>
        </li>
      ))}
    </ul>
  );
}

function Student({ id }: { id: number }) {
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
              back="All students"
              close={() => updatePortalParams({ student: null })}
            >
              <p className="muted">
                {[data.registration || data.username, data.batch].join(" · ")} ·{" "}
                {data.last_login
                  ? `Last signed in ${moment(data.last_login)}`
                  : "Has never signed in"}
              </p>
            </DetailHeading>
            <dl className="report-stats">
              <Stat
                label="Opened while signed in"
                value={data.posts.filter((p) => p.opened_at).length}
                hint={`of ${plural(data.posts.length, "post")}`}
              />
              <Stat
                label="Still to confirm"
                value={missing.filter((p) => p.acknowledgement).length}
              />
              <Stat
                label="Overdue"
                value={missing.filter((p) => p.groups.includes("late")).length}
              />
            </dl>
            <h3>Missing now</h3>
            {missing.length ? (
              <PostLines posts={missing} />
            ) : (
              <p className="empty">Nothing missing.</p>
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
              listed.
            </p>
          </>
        )}
      </Loading>
    </section>
  );
}
