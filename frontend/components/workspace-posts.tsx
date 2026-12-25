"use client";
import { useEffect, useId, useState, type ReactNode } from "react";
import { Check, Send } from "lucide-react";
import {
  api,
  contentAllowed,
  dateLabel,
  okSchema,
  type Session,
  type WorkspacePost,
} from "../lib/api";
import { workspacePath } from "../lib/content-navigation";
import {
  openItem,
  returnToPortalList,
  updatePortalLocation,
  updatePortalParams,
} from "../lib/portal-location";
import { uploadStatusSchema } from "../lib/uploads";
import { DayList, excerpt, ListRow } from "./announcements";
import { ReasonDialog } from "./document-review";
import { Dialog } from "./interaction";
import { PostPage } from "./post-page";

type Kind = "general" | "subject" | "exam" | "policy";

const pathOf = (post: WorkspacePost) =>
  workspacePath(
    post.kind as Kind,
    post.state === "published" ? "published" : "drafts",
  );
/** The address of one version in Workspace. */
export const workspaceHref = (post: WorkspacePost) =>
  `${pathOf(post)}?${post.state === "published" ? "version" : "draft"}=${post.revision_id}`;

const pending = (scan: string) => ["quarantined", "scanning"].includes(scan);
/** Files that keep a version from being approved or published. */
const blocking = (post: WorkspacePost) =>
  post.attachments.filter(
    ({ scan }) =>
      scan !== "clean" && !(post.kind === "general" && scan === "bypassed"),
  );
/** What the check found, in one or two words. */
export const scanResult = (scan: string) =>
  pending(scan)
    ? "Being checked"
    : ({ clean: "Checked", bypassed: "Check skipped", rejected: "Not safe" }[
        scan
      ] ?? "Could not be checked");

function fileCount(post: WorkspacePost) {
  const count = post.attachments.length;
  if (!count) return "";
  const files = count === 1 ? "1 file" : `${count} files`;
  const held = blocking(post);
  if (held.some(({ scan }) => !pending(scan)))
    return `${files}, not all passed the check`;
  return held.length ? `${files}, still being checked` : files;
}

/** The unpublished or published posts of one kind. A row opens the post. */
export function WorkspacePosts({
  posts,
  me,
  drafts,
}: {
  posts: WorkspacePost[];
  me: number | undefined;
  drafts: boolean;
}) {
  const posted = (post: WorkspacePost) =>
    drafts ? post.saved_at : (post.published_at ?? post.effective_at);
  const row = (post: WorkspacePost) => {
    const files = drafts && fileCount(post);
    const details: ReactNode[] = [
      drafts && post.author_id !== me && (
        <span key="author">By {post.author}</span>
      ),
      files && <span key="files">{files}</span>,
      post.upcoming && (
        <span key="starts">Starts {dateLabel(post.effective_at)}</span>
      ),
      drafts && post.correction && (
        <span className="badge general" key="version">
          New version
        </span>
      ),
      post.state === "review" && (
        <span className="badge exam" key="review">
          In review
        </span>
      ),
      post.state === "approved" && (
        <span className="badge green" key="approved">
          Approved
        </span>
      ),
      post.taken_down && (
        <span className="badge phone-only" key="down">
          Taken down
        </span>
      ),
    ].filter(Boolean);
    return (
      <ListRow
        id={`workspace-post-${post.revision_id}`}
        className={!drafts && post.taken_down ? " is-gone" : ""}
        icon={post.icon}
        posted={posted(post)}
        title={post.title}
        href={workspaceHref(post)}
        open={() => openItem(workspaceHref(post))}
        excerpt={(post.kind === "policy" && post.description) || excerpt(post)}
        details={details}
        status={<span>{post.audience}</span>}
      />
    );
  };
  const newest = [...posts].sort((a, b) => posted(b).localeCompare(posted(a)));
  const shown = drafts ? newest : newest.filter((post) => !post.taken_down);
  const gone = drafts ? [] : newest.filter((post) => post.taken_down);
  if (!posts.length)
    return (
      <div className="empty">
        <Check aria-hidden="true" />
        <h3>{drafts ? "No drafts waiting" : "Nothing published here yet"}</h3>
      </div>
    );
  return (
    <>
      {shown.length > 0 && (
        <DayList
          items={shown}
          byDay
          posted={posted}
          row={row}
          nothing="posts"
        />
      )}
      {gone.length > 0 && (
        <section className="announcement-list" aria-label="Taken down">
          <h3 className="notice-day">Taken down</h3>
          {gone.map((post) => (
            <div key={post.revision_id}>{row(post)}</div>
          ))}
        </section>
      )}
    </>
  );
}

/** Asks whether students hear about a corrected post, and says when that is not a choice. */
function PublishDialog({
  post,
  publish,
  close,
}: {
  post: WorkspacePost;
  publish: (tell: boolean) => Promise<void>;
  close: () => void;
}) {
  const heading = useId();
  const [tell, setTell] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const { students = 0, problem = "" } = post.correction ?? {};
  const choices = [
    {
      value: true,
      label: "Tell students again",
      about: "Everyone gets a new message and answers again.",
    },
    {
      value: false,
      label: "Fix it quietly",
      about: problem
        ? `Not possible, because ${problem}.`
        : "No message. Answers students gave are kept.",
    },
  ];
  return (
    <Dialog heading={heading} onDismiss={close}>
      <h2 id={heading}>Publish the corrected post</h2>
      <p className="muted">
        {post.title}
        <br />
        {students === 1
          ? "1 student already got this post."
          : `${students || "No"} students already got this post.`}
      </p>
      <form
        onSubmit={async (event) => {
          event.preventDefault();
          setBusy(true);
          setError("");
          try {
            await publish(tell);
          } catch (e) {
            setError(
              e instanceof Error ? e.message : "This was not published.",
            );
            setBusy(false);
          }
        }}
      >
        <fieldset className="big-choices">
          <legend className="visually-hidden">Tell students</legend>
          {choices.map(({ value, label, about }) => (
            <label key={label}>
              <input
                type="radio"
                name="tell"
                checked={tell === value}
                disabled={!value && !!problem}
                onChange={() => setTell(value)}
              />
              <span>{label}</span>
              <small>{about}</small>
            </label>
          ))}
        </fieldset>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button type="button" className="button" onClick={close}>
            Cancel
          </button>
          <button className="button primary" disabled={busy}>
            Publish
          </button>
        </div>
      </form>
    </Dialog>
  );
}

export function DeleteDialog({
  title,
  files = false,
  stays = "",
  remove,
  close,
}: {
  title: string;
  /** Whether files go with it. */
  files?: boolean;
  /** What is not deleted. */
  stays?: string;
  remove: () => Promise<void>;
  close: () => void;
}) {
  const heading = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Dialog heading={heading} onDismiss={close}>
      <h2 id={heading}>Delete this draft</h2>
      <p className="muted">
        “{title}” {files ? "and its files are" : "is"} deleted. This cannot be
        undone. {stays}
      </p>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="dialog-actions">
        <button
          type="button"
          className="button"
          data-initial-focus
          onClick={close}
        >
          Cancel
        </button>
        <button
          type="button"
          className="button danger-button"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            setError("");
            try {
              await remove();
            } catch (e) {
              setError(
                e instanceof Error ? e.message : "This was not deleted.",
              );
              setBusy(false);
            }
          }}
        >
          Delete
        </button>
      </div>
    </Dialog>
  );
}

/** What is wrong with the files, and what to do about it. */
function FileProblems({
  post,
  refresh,
}: {
  post: WorkspacePost;
  refresh: () => Promise<void>;
}) {
  const [error, setError] = useState("");
  const [retry, setRetry] = useState<string[]>([]);
  const held = blocking(post);
  const waiting = held.filter(({ scan }) => pending(scan));
  const stopped = held.filter(({ scan }) => !pending(scan));
  const checking = waiting.length > 0;
  const failed = stopped
    .filter(({ scan }) => scan === "error")
    .map(({ id }) => id)
    .join();
  // The page looks again by itself while a file is being checked.
  useEffect(() => {
    if (!checking) return;
    const timer = setInterval(() => void refresh().catch(() => {}), 5000);
    return () => clearInterval(timer);
  }, [checking, refresh]);
  useEffect(() => {
    let current = true;
    Promise.all(
      failed
        .split(",")
        .filter(Boolean)
        .map((id) => api(`files/${id}/status`, uploadStatusSchema)),
    ).then(
      (all) =>
        current &&
        setRetry(all.filter((f) => f.can_retry).map((file) => file.id)),
      () => {},
    );
    return () => {
      current = false;
    };
  }, [failed]);
  if (!held.length) return null;
  return (
    <div className="post-problem" role="status">
      {waiting.length > 0 && (
        <p>
          <strong>{waiting.map((file) => file.filename).join(", ")}</strong>{" "}
          {waiting.length === 1 ? "is" : "are"} still being checked. You can{" "}
          {post.state === "review" ? "approve" : "publish"} when that is done.
        </p>
      )}
      {stopped.map(({ id, filename, scan }) => (
        <p key={id}>
          <strong>{filename}</strong>{" "}
          {scan === "rejected"
            ? "did not pass the malware check. Remove it from the draft."
            : "could not be checked. Remove it, or check it again."}{" "}
          {retry.includes(id) && (
            <button
              type="button"
              className="text-button"
              onClick={async () => {
                setError("");
                try {
                  await api(`files/${id}/retry`, okSchema, {});
                  await refresh();
                } catch (e) {
                  setError(e instanceof Error ? e.message : "Try again.");
                }
              }}
            >
              Check again
            </button>
          )}
        </p>
      ))}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

/** One version, opened: what students see or will see, and what this person can do with it. */
export function OpenedPost({
  post,
  session,
  message,
  say,
  refresh,
  changed,
}: {
  post: WorkspacePost;
  session: Session;
  /** What was done on this page just now. */
  message: string;
  /** Leaves a message for the page that opens next. */
  say: (message: string, address: string) => void;
  refresh: () => Promise<void>;
  changed: () => void;
}) {
  const [asking, setAsking] = useState<"" | "publish" | "delete" | "down">("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const published = post.state === "published";
  const policy = post.kind === "policy";
  const list = pathOf(post);
  const here = workspaceHref(post);
  const may = (action: string) =>
    session.areas.some(
      (area) =>
        area.id === post.area_id && contentAllowed(area, action, post.kind),
    );
  const step = published
    ? ""
    : policy && post.state === "draft"
      ? "review"
      : post.state === "review"
        ? "approve"
        : "publish";
  const own = step === "approve" && post.own_work;
  const allowed = !!step && may(step) && !own;
  const held = step !== "review" && blocking(post).length > 0;

  async function run(work: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await work();
    } catch (e) {
      setError(e instanceof Error ? e.message : "The request failed.");
    } finally {
      setBusy(false);
    }
  }
  /** After a change that keeps this page, or that leads to another one. */
  async function done(text: string, address = here) {
    say(text, address);
    if (address !== here) updatePortalLocation(address, true, 0);
    setAsking("");
    await refresh();
    changed();
    document.querySelector("main")?.focus();
    window.scrollTo(0, 0);
  }
  async function publish(tell: boolean) {
    await api(`revisions/${post.revision_id}/publish`, okSchema, {
      tell,
      version: post.version,
    });
    await done(
      tell ? "Published." : "Corrected. Students were not told.",
      `${workspacePath(post.kind as Kind, "published")}?version=${post.revision_id}`,
    );
  }
  const move = (action: "review" | "approve", text: string) =>
    run(async () => {
      await api(`revisions/${post.revision_id}/${action}`, okSchema, {
        version: post.version,
      });
      await done(text);
    });

  const main = (
    label: ReactNode,
    onClick: () => void,
    disabled = false,
  ): ReactNode => (
    <button
      type="button"
      className="button primary"
      disabled={busy || disabled}
      onClick={onClick}
    >
      {label}
    </button>
  );
  const buttons = post.taken_down ? (
    published &&
    may("publish") &&
    main("Put back", () =>
      run(async () => {
        await api(`posts/${post.id}/put-back`, okSchema, {});
        await done("Students see this post again.");
      }),
    )
  ) : published ? (
    may("write") && (
      <>
        {main("New version", () =>
          updatePortalParams({ edit: String(post.id) }, false, 2),
        )}
        {post.kind === "general" && !post.upcoming && (
          <button
            type="button"
            className="button"
            onClick={() =>
              updatePortalLocation(
                `${workspacePath("general", "drafts")}?compose=new&reminder=${post.id}`,
              )
            }
          >
            Create reminder
          </button>
        )}
      </>
    )
  ) : (
    <>
      {allowed &&
        (step === "publish"
          ? main(
              <>
                <Send size={16} aria-hidden="true" />
                Publish
              </>,
              () =>
                post.correction
                  ? setAsking("publish")
                  : void run(() => publish(true)),
              held,
            )
          : step === "approve"
            ? main(
                "Approve",
                () => move("approve", "Approved. It can be published now."),
                held,
              )
            : main("Send for review", () =>
                move("review", "Sent for review."),
              ))}
      {may("write") && (
        <button
          type="button"
          className="button"
          onClick={() => updatePortalParams({ compose: "edit" }, false, 2)}
        >
          Edit
        </button>
      )}
    </>
  );
  const waits = post.taken_down
    ? ""
    : own
      ? "Another staff member has to approve this version."
      : step && !allowed
        ? {
            review:
              "A staff member who may send policies for review has to do that.",
            approve: "This version is waiting for approval.",
            publish:
              "A staff member who may publish to these students has to publish this.",
          }[step]
        : "";
  const removable = published
    ? !post.taken_down && may("publish")
    : may("write");
  return (
    <>
      <PostPage
        key={post.revision_id}
        // An earlier version of a post that is taken down cannot be opened either.
        post={post.taken_down ? { ...post, history: [] } : post}
        session={session}
        categories={session.announcement_topics}
        offline={false}
        partial={false}
        backLabel={published ? "Published" : "Unpublished"}
        back={() => returnToPortalList(list)}
        login={() => {}}
        read={(revision) =>
          updatePortalLocation(`/?post=${post.id}&revision=${revision}`)
        }
        changed={refresh}
        staff={{
          saved: published ? null : post.saved_at,
          notice: (
            <>
              {message && (
                <p className="notice" role="status">
                  {message}
                </p>
              )}
              {error && (
                <p className="error" role="alert">
                  {error}
                </p>
              )}
              {post.correction && post.kind !== "general" && (
                <p className="muted small post-change">
                  What changed: {post.summary}
                </p>
              )}
              {post.taken_down && (
                <p className="notice">
                  This post is taken down, so students cannot see it.
                  {!published &&
                    " Put it back before you publish this version."}
                </p>
              )}
            </>
          ),
          buttons,
          problem: (
            <>
              {waits && <p className="post-problem">{waits}</p>}
              {!published && <FileProblems post={post} refresh={refresh} />}
            </>
          ),
          remove: removable && (
            <button
              type="button"
              className="text-button post-remove"
              onClick={() => setAsking(published ? "down" : "delete")}
            >
              {published ? "Take down" : "Delete draft"}
            </button>
          ),
        }}
      />
      {asking === "publish" && (
        <PublishDialog
          post={post}
          publish={publish}
          close={() => setAsking("")}
        />
      )}
      {asking === "delete" && (
        <DeleteDialog
          title={post.title}
          files={post.attachments.length > 0}
          stays={post.correction ? "The published post stays as it is." : ""}
          close={() => setAsking("")}
          remove={async () => {
            await api(`revisions/${post.revision_id}/delete`, okSchema, {});
            await done("Draft deleted.", list);
          }}
        />
      )}
      {asking === "down" &&
        (post.seating_plan ? (
          <Dialog
            heading="seating-notice-heading"
            onDismiss={() => setAsking("")}
          >
            <h2 id="seating-notice-heading">This notice has a seating plan</h2>
            <p className="muted">
              Students would still see their seats, so it cannot be taken down
              here. Take down or replace the plan under Academic administration,
              Seating plans.
            </p>
            <div className="dialog-actions">
              <button
                type="button"
                className="button"
                onClick={() => setAsking("")}
              >
                Close
              </button>
            </div>
          </Dialog>
        ) : (
          <ReasonDialog
            heading="Take down this post"
            body={`“${post.title}” disappears for everyone, and nobody is told. Emails and phone notifications already sent cannot be called back. You can put the post back later.`}
            required
            confirm="Take down"
            close={() => setAsking("")}
            run={async (reason) => {
              await api(`posts/${post.id}/take-down`, okSchema, { reason });
              await done("");
            }}
          />
        ))}
    </>
  );
}
