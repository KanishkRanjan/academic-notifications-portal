import { useEffect, useState } from "react";
import { X } from "lucide-react";
import {
  announcementTopicSchema,
  api,
  okSchema,
  topicCountsSchema,
  topicUsageSchema,
  type TopicUsage,
} from "../lib/api";
import { plural } from "../lib/reports";
import { reread } from "../lib/reread";
import { Dialog, FormDialog } from "./interaction";
import { MissedNotice } from "./missed-notice";

type Topic = { id: string; label: string; usage: TopicUsage };
type Counted = Topic & { posts: number };

const USAGE: Record<TopicUsage, string> = {
  announcements: "Announcements",
  policies: "Policies",
  both: "Both",
};
const pathOf = (topic: Topic) =>
  `announcement-topics/${encodeURIComponent(topic.id)}`;
const having = (posts: number) =>
  plural(posts, "post has this category", "posts have this category");

/** Add a category, or give one another name or place. */
function CategoryForm({
  topic,
  usage: first,
  saved,
  remove,
  close,
}: {
  /** The category to change, or nothing for a new one. */
  topic?: Counted;
  usage: TopicUsage;
  saved: () => Promise<void>;
  remove?: () => void;
  close: () => void;
}) {
  const [label, setLabel] = useState(topic?.label ?? "");
  const [usage, setUsage] = useState(topic?.usage ?? first);
  return (
    <FormDialog
      title={topic ? "Edit category" : "Add category"}
      confirm={topic ? "Save changes" : "Add category"}
      remove={remove && { label: "Delete", run: remove }}
      close={close}
      save={async () => {
        await api(
          topic ? pathOf(topic) : "announcement-topics",
          announcementTopicSchema,
          { label: label.trim(), usage },
        );
        await reread(saved);
      }}
    >
      <label className="field">
        Name
        <input
          required
          data-initial-focus={topic ? undefined : ""}
          maxLength={60}
          value={label}
          onChange={(event) => setLabel(event.target.value)}
        />
      </label>
      <label className="field">
        Available in
        <select
          value={usage}
          onChange={(event) =>
            setUsage(topicUsageSchema.parse(event.target.value))
          }
        >
          {topicUsageSchema.options.map((value) => (
            <option value={value} key={value}>
              {USAGE[value]}
            </option>
          ))}
        </select>
      </label>
      {!!topic?.posts && (
        <p className="muted">
          {having(topic.posts)}. {topic.posts === 1 ? "It gets" : "They get"}{" "}
          the new name too.
        </p>
      )}
      {!!topic?.posts && usage !== "both" && usage !== topic.usage && (
        <p className="notice" role="status">
          {usage === "policies"
            ? "Announcements that have this category lose it. They get it back if you choose Both again."
            : "Policies that have this category lose it. They get it back if you choose Both again."}
        </p>
      )}
    </FormDialog>
  );
}

/** Every category, with a window to change or delete each. */
export function Categories({
  usage,
  changed,
  close,
}: {
  /** Where a new category is used, unless staff choose otherwise. */
  usage: TopicUsage;
  /** The categories after each change. */
  changed: (topics: Topic[]) => void;
  close: () => void;
}) {
  const [topics, setTopics] = useState<Counted[] | null>(null);
  const [failed, setFailed] = useState("");
  const [shown, setShown] = useState<{
    window: "add" | "edit" | "delete";
    topic?: Counted;
  } | null>(null);
  const load = () => api("announcement-topics", topicCountsSchema);
  useEffect(() => {
    let active = true;
    load().then(
      (found) => active && setTopics(found),
      (e: unknown) =>
        active &&
        setFailed(e instanceof Error ? e.message : "Could not load them."),
    );
    return () => {
      active = false;
    };
  }, []);
  const saved = async () => {
    const found = await load();
    setTopics(found);
    changed(found.map(({ id, label, usage }) => ({ id, label, usage })));
  };
  const back = () => setShown(null);
  const topic = shown?.topic;

  if (topic && shown.window === "delete")
    return (
      <FormDialog
        title={`Delete “${topic.label}”?`}
        confirm="Delete category"
        danger
        save={async () => {
          await api(`${pathOf(topic)}/delete`, okSchema, {});
          await reread(saved);
        }}
        close={back}
      >
        <p className="muted">
          {topic.posts
            ? `${having(topic.posts)}. ${topic.posts === 1 ? "It stays" : "They stay"}, without the category. `
            : "No post has this category. "}
          This cannot be undone.
        </p>
      </FormDialog>
    );
  if (shown)
    return (
      <CategoryForm
        key={topic?.id ?? "new"}
        topic={topic}
        usage={usage}
        saved={saved}
        remove={topic && (() => setShown({ window: "delete", topic }))}
        close={() => setShown((now) => (now?.window === "delete" ? now : null))}
      />
    );
  return (
    <Dialog heading="categories-heading" onDismiss={close} dismissOnBackdrop>
      <button
        type="button"
        className="icon-button modal-close"
        aria-label="Close categories"
        onClick={close}
      >
        <X size={20} aria-hidden="true" />
      </button>
      <h2 id="categories-heading">Categories</h2>
      <MissedNotice />
      {failed ? (
        <p className="error" role="alert">
          {failed}
        </p>
      ) : !topics ? (
        <p role="status">Loading categories…</p>
      ) : (
        <ul className="category-rows">
          {topics.map((row) => (
            <li key={row.id}>
              <strong>{row.label}</strong>
              <span>{USAGE[row.usage]}</span>
              <button
                type="button"
                className="text-button"
                aria-label={`Edit ${row.label}`}
                onClick={() => setShown({ window: "edit", topic: row })}
              >
                Edit
              </button>
            </li>
          ))}
        </ul>
      )}
      <button
        type="button"
        className="button primary"
        onClick={() => setShown({ window: "add" })}
      >
        Add category
      </button>
    </Dialog>
  );
}
