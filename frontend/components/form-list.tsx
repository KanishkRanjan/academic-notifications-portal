import type { ReactNode } from "react";
import { Check } from "lucide-react";
import type { PortalForm } from "../lib/api";
import { portalPaths } from "../lib/content-navigation";
import { updatePortalLocation } from "../lib/portal-location";
import { moment, plural } from "../lib/reports";
import { dayName, Due } from "./announcements";
import { FirstItem, PlainRow, restTitle } from "./first-item";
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
        <PlainRow
          key={form.version_id}
          title={form.title}
          detail={detail(form)}
          state={state(form)}
          href={hrefOf(form)}
          open={() => open(form)}
        />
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
    <div className="first-list">
      {first ? (
        <FirstItem
          art={<PageDrawing view="forms" />}
          tile="#ffe8d1"
          label={rest.length ? "Fill this in first" : "Waiting for you"}
          title={first.title}
          facts={
            <>
              <span>{size(first)}</span>
              <Due at={first.deadline} />
            </>
          }
          action="Fill in the form"
          href={hrefOf(first)}
          open={() => open(first)}
        />
      ) : (
        !managed.length && (
          <section className="first-none">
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
