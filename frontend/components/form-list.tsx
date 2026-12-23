import type { ReactNode } from "react";
import { ArrowLeft, Check, Plus } from "lucide-react";
import { dateLabel, type PortalForm } from "../lib/api";
import type { ReadingNode } from "../lib/audiences";
import { portalPaths } from "../lib/content-navigation";
import {
  openItem,
  plainClick,
  updatePortalLocation,
} from "../lib/portal-location";
import { plural } from "../lib/reports";
import {
  DayList,
  dayName,
  Due,
  KindButtons,
  ListRow,
  Waiting,
} from "./announcements";
import { FirstItem, PlainRow } from "./first-item";
import { PageHeading } from "./interaction";
import { PostArt, postTile } from "./post-art";
import { PageDrawing } from "./signed-out";
import { filterUpdates, UpdateFilters } from "./update-filters";

const hrefOf = (form: PortalForm) =>
  `${portalPaths.forms}?version=${form.version_id}`;
/** Opens a form. With `replace`, going back still leads to the list. */
export const openForm = (form: PortalForm, replace = false) =>
  openItem(hrefOf(form), replace);

export const isClosed = (form: PortalForm) =>
  Date.parse(form.deadline) <= Date.now();
const waits = (form: PortalForm) =>
  form.eligible && !form.submitted && !isClosed(form);
/** The forms this person still has to fill in, soonest deadline first. */
export const waitingForms = (forms: PortalForm[]) =>
  forms
    .filter(waits)
    .sort((a, b) => Date.parse(a.deadline) - Date.parse(b.deadline));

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

const state = (form: PortalForm) =>
  form.submitted ? "sent" : isClosed(form) ? "closed" : "open";

/** A form as the search, the filters and the sorting see it. Its questions can be searched too. */
const listed = (form: PortalForm) => ({
  ...form,
  kind: state(form),
  summary: "",
  body: form.schema.fields.map(({ label }) => label).join(" "),
  topics: [],
  effective_at: form.published_at ?? form.deadline,
});
const posted = (form: PortalForm) => form.published_at ?? form.deadline;

function Row({ form, showDate }: { form: PortalForm; showDate: boolean }) {
  const now = state(form);
  const details = [
    form.description && <span key="size">{size(form)}</span>,
    !form.audience_keys.includes("college") && (
      <span key="audience">{form.audience}</span>
    ),
    showDate && (
      <span className="wide-only" key="date">
        Posted {dateLabel(posted(form))}
      </span>
    ),
  ].filter(Boolean);
  return (
    <ListRow
      icon={form.icon}
      posted={posted(form)}
      title={form.title}
      href={hrefOf(form)}
      open={() => openForm(form)}
      excerpt={form.description || size(form)}
      details={details}
      status={
        now === "sent" ? (
          <span className="ack-done">
            <Check size={15} aria-hidden="true" /> Submitted
          </span>
        ) : now === "open" ? (
          <Due at={form.deadline} closes={!form.eligible} />
        ) : (
          `Closed ${dayName(form.deadline, "date")}`
        )
      }
    />
  );
}

/** Built from the parts of the Announcements page, so that both look and work the same. */
export function FormsPage({
  forms,
  ready,
  failed,
  params,
  tree,
  create,
}: {
  forms: PortalForm[];
  ready: boolean;
  /** Shown instead of the list when it could not be loaded. */
  failed: ReactNode;
  params: URLSearchParams;
  tree: ReadingNode[];
  /** Opens the form editor, for whoever may manage forms. */
  create?: () => void;
}) {
  const waiting = waitingForms(forms);
  if (params.get("type") === "todo")
    return (
      <>
        <a
          className="text-button back-to-list"
          href={portalPaths.forms}
          onClick={(event) =>
            plainClick(event, () => updatePortalLocation(portalPaths.forms))
          }
        >
          <ArrowLeft size={16} aria-hidden="true" /> All forms
        </a>
        <PageHeading
          title="Needs your response"
          help={
            waiting.length
              ? `${plural(waiting.length, "form")}, soonest deadline first`
              : ready && "You have filled in every form."
          }
        />
        {failed}
        {waiting.length > 0 && (
          <DayList
            items={waiting}
            byDay={false}
            posted={posted}
            nothing="forms"
            row={(form) => <Row form={form} showDate />}
          />
        )}
      </>
    );
  const all = forms.map(listed);
  const shown = filterUpdates(all, params, "forms", tree);
  const narrowed = !!params.get("q") || shown.length < all.length;
  const byDay = !["oldest", "title"].includes(params.get("sort") ?? "");
  const selected = params.get("type") ?? "";
  const kinds = [
    { type: "", label: "All" },
    { type: "open", label: waiting.length ? "Pending" : "Open" },
    { type: "sent", label: "Submitted" },
    { type: "closed", label: "Closed" },
  ].filter(
    ({ type }) =>
      !type || type === selected || all.some(({ kind }) => kind === type),
  );
  const [first, ...rest] = narrowed ? [] : waiting;
  return (
    <>
      <PageHeading
        title="Forms"
        help={
          create
            ? "Forms sent to students, and until when they can answer."
            : all.length > 0 && "What your college asks you to fill in."
        }
        actions={
          (all.length > 0 || create) && (
            <>
              {all.length > 0 && (
                <UpdateFilters
                  posts={all}
                  tree={tree}
                  params={params}
                  kind="forms"
                />
              )}
              {create && (
                <button className="button primary create-form" onClick={create}>
                  <Plus size={17} aria-hidden="true" />
                  Create a form
                </button>
              )}
            </>
          )
        }
      />
      {failed}
      {first && (
        <Waiting
          first={
            <FirstItem
              art={<PostArt name={first.icon} />}
              tile={postTile(first.icon)}
              label={
                rest.length ? "Respond to this first" : "Needs your response"
              }
              title={first.title}
              detail={first.description}
              facts={
                <>
                  <span>{size(first)}</span>
                  <Due at={first.deadline} />
                </>
              }
              action="Fill in the form"
              href={hrefOf(first)}
              open={() => openForm(first)}
            />
          }
          rest={rest.map((form) => (
            <PlainRow
              key={form.version_id}
              title={form.title}
              detail={size(form)}
              state={<Due at={form.deadline} />}
              href={hrefOf(form)}
              open={() => openForm(form)}
            />
          ))}
        />
      )}
      {all.length > 0 ? (
        <section aria-labelledby="forms-heading">
          <div className="section-heading announcement-heading">
            <h2 id="forms-heading">All forms</h2>
            <KindButtons kinds={kinds} selected={selected} />
          </div>
          {shown.length > 0 && shown.length < all.length && (
            <p role="status" className="count-label">
              {shown.length} of {plural(all.length, "form")}
            </p>
          )}
          <DayList
            items={shown}
            byDay={byDay}
            posted={posted}
            nothing="forms"
            row={(form) => <Row form={form} showDate={!byDay} />}
          />
        </section>
      ) : (
        ready && (
          <div className="first-list">
            <section className="first-none">
              <PageDrawing view="forms" />
              <div>
                <h2>Nothing to fill in</h2>
                <p>New forms from your college appear here.</p>
              </div>
            </section>
          </div>
        )
      )}
    </>
  );
}
