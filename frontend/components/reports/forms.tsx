"use client";
import { Fragment, useState } from "react";
import {
  routeId,
  updatePortalParams,
  usePortalLocation,
} from "../../lib/portal-location";
import {
  formReportSchema,
  formsSchema,
  moment,
  plural,
  pollReportSchema,
  type Answer,
  type FormReport,
  type PollReport,
} from "../../lib/reports";
import {
  DetailHeading,
  ListChoice,
  Loading,
  ShareBar,
  Stat,
  StudentName,
  matches,
  useReport,
} from "./shared";
import { usePage } from "../interaction";

export function FormsAndPolls() {
  const { params } = usePortalLocation();
  const form = routeId(params, "form");
  const poll = routeId(params, "poll");
  if (form) return <Form key={form} id={form} />;
  if (poll) return <Poll key={poll} id={poll} />;
  return <FormList />;
}

const back = () => updatePortalParams({ form: null, poll: null, batch: null });

function FormList() {
  const report = useReport("reports/forms", formsSchema);
  const forms = report.data?.forms ?? [];
  const polls = report.data?.polls ?? [];
  const rows = [
    ...forms.map((f) => ({
      ...f,
      type: "form" as const,
      detail: f.replaced
        ? `Form, version ${f.number}, replaced by a newer one`
        : "Form",
    })),
    ...polls.map((p) => ({
      ...p,
      type: "poll" as const,
      detail: p.mode === "anonymous" ? "Anonymous poll" : "Poll",
    })),
  ];
  const page = usePage(rows);
  return (
    <section aria-label="Forms and polls">
      <Loading report={report}>
        {rows.length ? (
          <div
            className="table-wrap"
            role="region"
            aria-label="Forms and polls"
            tabIndex={0}
          >
            <table className="report-table stacked-table">
              <thead>
                <tr>
                  <th>Form or poll</th>
                  <th>Closes</th>
                  <th>Finished</th>
                  <th>Not finished</th>
                </tr>
              </thead>
              <tbody>
                {page.rows.map((r) => (
                  <tr key={r.type + r.id}>
                    <td>
                      <button
                        type="button"
                        className="text-button report-name"
                        onClick={() =>
                          updatePortalParams({
                            [r.type]: String(r.id),
                            batch: null,
                          })
                        }
                      >
                        {r.title}
                      </button>
                      <small>
                        {r.detail} · {r.audience}
                      </small>
                    </td>
                    <td data-label="Closes">
                      {moment(r.deadline)}
                      {!r.open && <small>Closed</small>}
                    </td>
                    <td data-label="Finished">
                      <ShareBar
                        label={`${r.finished} of ${r.asked}`}
                        part={r.finished}
                        whole={r.asked}
                      />
                    </td>
                    <td data-label="Not finished">{r.asked - r.finished}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="empty">No published forms or polls yet.</p>
        )}
        {page.more}
      </Loading>
    </section>
  );
}

type Person = {
  user_id: number;
  name: string;
  username: string;
  registration: string;
  batch_id: number | null;
  batch: string;
  finished: boolean;
};
type List = "waiting" | "finished" | "all";

/** The chosen batch, list and search over the people asked to finish a form or poll. */
function usePeople<T extends Person>(people: T[]) {
  const { params } = usePortalLocation();
  const [term, setTerm] = useState("");
  const [list, setList] = useState<List>("waiting");
  const batches = new Map<
    string,
    { id: string; label: string; asked: number; finished: number }
  >();
  for (const p of people) {
    const id = String(p.batch_id ?? "none");
    const row = batches.get(id) ?? {
      id,
      label: p.batch || "No batch",
      asked: 0,
      finished: 0,
    };
    row.asked++;
    if (p.finished) row.finished++;
    batches.set(id, row);
  }
  const chosen = batches.get(params.get("batch") ?? "");
  const here = people.filter(
    (p) => !chosen || String(p.batch_id ?? "none") === chosen.id,
  );
  const inList = (l: List) =>
    here.filter((p) => l === "all" || p.finished === (l === "finished"));
  const rows = inList(list).filter((p) => matches(p, term));
  const page = usePage(rows, `${list} ${chosen?.id} ${term}`);
  return {
    page,
    chosen,
    several: batches.size > 1,
    controls: (
      <>
        {batches.size > 1 && (
          <>
            <h3>By batch</h3>
            <div
              className="batch-bars"
              role="group"
              aria-label="Filter by batch"
            >
              {[...batches.values()].map((b) => (
                <button
                  type="button"
                  key={b.id}
                  aria-pressed={b === chosen}
                  onClick={() =>
                    updatePortalParams({ batch: b === chosen ? null : b.id })
                  }
                >
                  <ShareBar label={b.label} part={b.finished} whole={b.asked} />
                  <small>
                    {b.finished} of {b.asked} finished
                  </small>
                </button>
              ))}
            </div>
          </>
        )}
        <h3>Students{chosen && ` in ${chosen.label}`}</h3>
        <div className="report-tools">
          <ListChoice
            label="Students to show"
            selected={list}
            onSelect={setList}
            options={[
              {
                id: "waiting",
                label: "Not finished",
                count: inList("waiting").length,
              },
              {
                id: "finished",
                label: "Finished",
                count: inList("finished").length,
              },
              { id: "all", label: "Everyone", count: here.length },
            ]}
          />
          <label className="field">
            Find a student
            <input
              value={term}
              onChange={(e) => setTerm(e.target.value)}
              placeholder="Name or roll number"
            />
          </label>
        </div>
        {!rows.length && (
          <p className="empty">
            {inList(list).length
              ? "No students match your search."
              : list === "waiting"
                ? "Everyone has finished."
                : "No students in this list."}
          </p>
        )}
      </>
    ),
  };
}

function Heading({ data }: { data: FormReport | PollReport }) {
  return (
    <DetailHeading title={data.title} back="All forms and polls" close={back}>
      <p className="muted">
        {data.audience} · {data.open ? "closes" : "closed"}{" "}
        {moment(data.deadline)}
      </p>
    </DetailHeading>
  );
}

function Finished({ data }: { data: FormReport | PollReport }) {
  const finished = data.people.filter((p) => p.finished).length;
  return (
    <dl className="report-stats">
      <Stat label="Asked" value={data.people.length} hint="students" />
      <Stat label="Finished" value={finished} />
      <Stat label="Not finished" value={data.people.length - finished} />
    </dl>
  );
}

function BatchNote({ open }: { open: boolean }) {
  return (
    <p className="fine-print">
      {open
        ? "Students are listed under the batch they are in today."
        : "Students are listed under the batch they were in when this closed."}
    </p>
  );
}

function AnswerText({ value }: { value: Answer }) {
  if (value === null) return <em>Left blank</em>;
  if (value === true) return "Ticked";
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "object")
    return ["clean", "bypassed"].includes(value.scan) ? (
      <a href={`/api/files/${value.id}`} target="_blank" rel="noreferrer">
        {value.filename}
      </a>
    ) : (
      `${value.filename} (not checked yet)`
    );
  return String(value);
}

function Question({
  question,
  responses,
}: {
  question: FormReport["questions"][number];
  responses: number;
}) {
  const { range } = question;
  return (
    <li>
      <strong>{question.label}</strong>
      <small>
        {plural(question.answered, "answer")}
        {question.blank > 0 && ` · ${question.blank} left it blank`}
      </small>
      {question.options.map((o) => (
        <ShareBar
          key={o.label}
          label={`${o.label}: ${o.count}`}
          part={o.count}
          whole={responses}
        />
      ))}
      {range && (
        <small>
          From {range.lowest} to {range.highest}
          {range.average !== null && `, average ${range.average}`}
        </small>
      )}
    </li>
  );
}

function Form({ id }: { id: number }) {
  const report = useReport(`reports/forms/${id}`, formReportSchema);
  return (
    <section aria-label="One form">
      <Loading report={report}>
        {report.data && <FormBody data={report.data} />}
      </Loading>
    </section>
  );
}

function FormBody({ data }: { data: FormReport }) {
  const people = usePeople(data.people);
  const [reading, setReading] = useState<number | null>(null);
  const responses = data.people.filter((p) => p.finished).length;
  return (
    <>
      <Heading data={data} />
      <Finished data={data} />
      {data.can_export && responses > 0 && (
        <a className="button" href={`/api/export/form/${data.id}`}>
          Download responses
        </a>
      )}
      {responses > 0 && (
        <>
          <h3>Answers to each question</h3>
          <ul className="question-list">
            {data.questions.map((q) => (
              <Question key={q.id} question={q} responses={responses} />
            ))}
          </ul>
        </>
      )}
      {people.controls}
      {people.page.rows.length > 0 && (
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
                <th>Submitted</th>
                <th>Left blank</th>
                <th>
                  <span className="visually-hidden">Response</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {people.page.rows.map((p) => (
                <Fragment key={p.user_id}>
                  <tr>
                    <td>
                      <StudentName person={p} hideBatch={!people.several} />
                    </td>
                    <td data-label="Submitted">
                      {p.submitted_at ? moment(p.submitted_at) : "Not yet"}
                      {p.edited_at && (
                        <small>Edited {moment(p.edited_at)}</small>
                      )}
                    </td>
                    <td data-label="Left blank">
                      {p.answers
                        ? plural(
                            p.answers.filter((a) => a === null).length,
                            "question",
                          )
                        : "–"}
                    </td>
                    <td>
                      {p.answers && (
                        <button
                          type="button"
                          className="button"
                          aria-expanded={reading === p.user_id}
                          onClick={() =>
                            setReading(reading === p.user_id ? null : p.user_id)
                          }
                        >
                          {reading === p.user_id
                            ? "Hide answers"
                            : "Read answers"}
                          <span className="visually-hidden">
                            {" "}
                            from {p.name}
                          </span>
                        </button>
                      )}
                    </td>
                  </tr>
                  {p.answers && reading === p.user_id && (
                    <tr className="answers-row">
                      <td colSpan={4}>
                        <dl>
                          {data.questions.map((q, i) => (
                            <div key={q.id}>
                              <dt>{q.label}</dt>
                              <dd>
                                <AnswerText value={p.answers![i]} />
                              </dd>
                            </div>
                          ))}
                        </dl>
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
          {people.page.more}
        </div>
      )}
      <BatchNote open={data.open} />
    </>
  );
}

function Poll({ id }: { id: number }) {
  const report = useReport(`reports/polls/${id}`, pollReportSchema);
  return (
    <section aria-label="One poll">
      <Loading report={report}>
        {report.data && <PollBody data={report.data} />}
      </Loading>
    </section>
  );
}

function PollBody({ data }: { data: PollReport }) {
  const people = usePeople(data.people);
  const { results } = data;
  const named = data.people.some((p) => p.choice !== null);
  return (
    <>
      <Heading data={data} />
      <Finished data={data} />
      {data.can_export && (
        <a className="button" href={`/api/export/poll/${data.id}`}>
          Download
        </a>
      )}
      {results && (
        <>
          <h3>Results</h3>
          {results.suppressed ? (
            <p className="notice">
              {Date.parse(data.deadline) > Date.now()
                ? "Results appear when the poll closes. Until then, each new vote would show who chose what."
                : "Too few votes to show results without giving away who chose what."}
            </p>
          ) : (
            <ul className="question-list">
              <li>
                {data.options.map((option, i) => (
                  <ShareBar
                    key={option}
                    label={`${option}: ${results.counts[i]}`}
                    part={results.counts[i]}
                    whole={results.total}
                  />
                ))}
              </li>
            </ul>
          )}
        </>
      )}
      {data.mode === "anonymous" && (
        <p className="notice">
          This poll is anonymous. You can see who took part, never when or what
          they chose.
        </p>
      )}
      {people.controls}
      {people.page.rows.length > 0 && (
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
                <th>Took part</th>
                {named && <th>Choice</th>}
              </tr>
            </thead>
            <tbody>
              {people.page.rows.map((p) => (
                <tr key={p.user_id}>
                  <td>
                    <StudentName person={p} hideBatch={!people.several} />
                  </td>
                  <td data-label="Took part">
                    {p.finished ? "Yes" : "Not yet"}
                  </td>
                  {named && (
                    <td data-label="Choice">
                      {p.choice === null ? "–" : data.options[p.choice]}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
          {people.page.more}
        </div>
      )}
      <BatchNote open={data.open} />
    </>
  );
}
