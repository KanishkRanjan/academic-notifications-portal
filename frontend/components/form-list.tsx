import type { ReactNode } from "react";
import { Check } from "lucide-react";
import type { PortalForm } from "../lib/api";
import { portalPaths } from "../lib/content-navigation";
import { updatePortalLocation } from "../lib/portal-location";
import { moment, plural } from "../lib/reports";
import { dayName, Due, plainClick } from "./announcements";
import { PageDrawing } from "./signed-out";

const hrefOf = (form: PortalForm) =>
  `${portalPaths.forms}?version=${form.version_id}`;
const open = (form: PortalForm) => updatePortalLocation(hrefOf(form), false, 1);
const time = (value: string | null) => (value ? Date.parse(value) : 0);
const closed = (form: PortalForm) => time(form.deadline) <= Date.now();

/** A day inside a sentence: "5 Dec", or "yesterday". */
const day = (value: string) =>
  dayName(value, "date").replace(/^[TY]/, (letter) => letter.toLowerCase());

/** How much a form asks for: "3 questions, 1 file". */
function size({ schema: { fields } }: PortalForm) {
  const files = fields.filter((field) => field.type === "upload").length;
  const questions = fields.length - files;
  return [
    questions > 0 && plural(questions, "question"),
    files > 0 && plural(files, "file"),
  ]
    .filter(Boolean)
    .join(", ");
}

function past(form: PortalForm) {
  if (!form.submitted) return "You did not send this one";
  if (closed(form)) return `Closed ${day(form.deadline)}`;
  return form.editable
    ? `You can change it until ${moment(form.deadline).replaceAll(" ", "\u00a0")}`
    : "Your answers cannot be changed";
}

function Rows({
  title,
  forms,
  detail,
  state,
}: {
  title: string;
  forms: PortalForm[];
  detail: (form: PortalForm) => string;
  state: (form: PortalForm) => ReactNode;
}) {
  if (!forms.length) return null;
  return (
    <section>
      <h2>{title}</h2>
      {forms.map((form) => (
        <article className="form-row" key={form.version_id}>
          <a
            className="post-title"
            href={hrefOf(form)}
            onClick={(event) => plainClick(event, () => open(form))}
          >
            {form.title}
          </a>
          <p>{detail(form)}</p>
          <div className="form-state">{state(form)}</div>
        </article>
      ))}
    </section>
  );
}

/** Every form of this person: the most urgent one large, the others waiting, then what is over. */
export function FormList({ forms }: { forms: PortalForm[] }) {
  const mine = forms.filter((form) => form.eligible);
  const [first, ...rest] = mine
    .filter((form) => !form.submitted && !closed(form))
    .sort((a, b) => time(a.deadline) - time(b.deadline));
  const over = mine
    .filter((form) => form.submitted || closed(form))
    .sort(
      (a, b) =>
        time(b.submitted_at ?? b.deadline) - time(a.submitted_at ?? a.deadline),
    );
  // Staff who manage forms also see the ones they are not asked to fill in.
  const managed = forms
    .filter((form) => !form.eligible)
    .sort((a, b) =>
      closed(a) === closed(b)
        ? (time(a.deadline) - time(b.deadline)) * (closed(a) ? -1 : 1)
        : Number(closed(a)) - Number(closed(b)),
    );
  const sent = over.some((form) => form.submitted);
  const missed = over.some((form) => !form.submitted);
  return (
    <div className="form-list">
      {first ? (
        <section className="form-first" aria-labelledby="form-first-title">
          <PageDrawing view="forms" />
          <div>
            <p>{rest.length ? "Fill this in first" : "Waiting for you"}</p>
            <h2 id="form-first-title">{first.title}</h2>
            <p className="form-facts">
              <span>{size(first)}</span>
              <Due at={first.deadline} />
            </p>
          </div>
          <a
            className="button primary"
            href={hrefOf(first)}
            aria-label={`Fill in the form: ${first.title}`}
            onClick={(event) => plainClick(event, () => open(first))}
          >
            Fill in the form
          </a>
        </section>
      ) : (
        !managed.length && (
          <section className="form-none">
            <PageDrawing view="forms" />
            <div>
              <h2>Nothing to fill in</h2>
              <p>New forms from your college appear here.</p>
            </div>
          </section>
        )
      )}
      <Rows
        title={
          rest.length === 1 ? "Then this one" : `Then these ${rest.length}`
        }
        forms={rest}
        detail={size}
        state={(form) => <Due at={form.deadline} />}
      />
      <Rows
        title={sent && missed ? "Sent and closed" : sent ? "Sent" : "Closed"}
        forms={over}
        detail={past}
        state={(form) =>
          form.submitted_at ? (
            <span className="ack-done">
              <Check size={15} aria-hidden="true" /> Sent{" "}
              {day(form.submitted_at)}
            </span>
          ) : (
            `Closed ${day(form.deadline)}`
          )
        }
      />
      <Rows
        title="Forms you manage"
        forms={managed}
        detail={(form) =>
          [form.audience, size(form)].filter(Boolean).join(", ")
        }
        state={(form) =>
          `${closed(form) ? "Closed" : "Closes"} ${day(form.deadline)}`
        }
      />
    </div>
  );
}
