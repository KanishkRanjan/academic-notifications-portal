"use client";
import { useState, type CSSProperties, type ReactNode } from "react";
import {
  ArrowLeft,
  CalendarDays,
  ExternalLink,
  FileText,
  History,
  Plus,
} from "lucide-react";
import {
  api,
  dateLabel,
  okSchema,
  type Detail,
  type Session,
} from "../lib/api";
import { postedAt } from "../lib/post-text";
import { portalPaths } from "../lib/content-navigation";
import { reread } from "../lib/reread";
import { dayName, Due } from "./announcements";
import { PdfPreview } from "./pdf-preview";
import { PolicyArt, policyColours } from "./policy-categories";
import { PolicyCategory } from "./policies";
import { PostBody } from "./post-body";
import { PostArt, postTile } from "./post-art";
import { PostIcon } from "./post-icon";
import { Checklist } from "./post-requests";
import { subjectNames } from "./subject-updates";

/** Tells readers that this is not the version in force. */
function VersionNotice({ post }: { post: Detail }) {
  if (post.upcoming)
    return (
      <div className="historical-warning" role="status">
        <CalendarDays aria-hidden="true" />
        <div>
          <strong>Effective {dateLabel(post.effective_at)}</strong>
          <p>This version has been published and takes effect on that date.</p>
          {post.current_revision && (
            <a href={`/?post=${post.id}`}>Read the current version</a>
          )}
        </div>
      </div>
    );
  if (!post.historical) return null;
  const timetable = post.kind === "timetable";
  return (
    <div className="historical-warning" role="alert">
      <History aria-hidden="true" />
      <div>
        <strong>You’re reading a previous version.</strong>
        <p>
          {timetable
            ? "A newer timetable was published. Check your class card."
            : "Check the current version before acting on these details."}
        </p>
        <a href={timetable ? portalPaths.timetable : `/?post=${post.id}`}>
          {timetable ? "Open your class card" : "Open the current version"}
        </a>
      </div>
    </div>
  );
}

function Versions({
  post,
  read,
}: {
  post: Detail;
  read: (id: number) => void;
}) {
  return (
    <ol className="version-list" aria-label="Versions">
      {post.history.map((version) => {
        const reading = version.id === post.revision_id;
        return (
          <li key={version.id} aria-current={reading || undefined}>
            <div>
              <p className="version-name">
                <strong>Version {version.number}</strong>
                {version.id === post.current_revision && (
                  <span className="badge green">Current</span>
                )}
              </p>
              <p>{version.summary}</p>
              <small>
                {dateLabel(version.effective_at)} · {version.author}
              </small>
            </div>
            {reading ? (
              <span className="muted small">You’re reading this</span>
            ) : (
              <button
                type="button"
                className="button"
                aria-label={`Read version ${version.number}`}
                onClick={() => read(version.id)}
              >
                Read
              </button>
            )}
          </li>
        );
      })}
    </ol>
  );
}

/**
 * One announcement, subject update, exam notice, policy or class card. A wide screen has the answer
 * and the details beside the text. A phone starts with a coloured band and keeps the answer at the
 * bottom of the screen.
 */
export function PostPage({
  post,
  session,
  categories,
  offline,
  partial,
  backLabel,
  login,
  back,
  read,
  changed,
  edit,
  staff,
}: {
  post: Detail;
  session: Session | null;
  categories: Session["announcement_topics"];
  offline: boolean;
  /** Only the text is on this device, without files, links and earlier versions. */
  partial: boolean;
  /** The page that `back` returns to. */
  backLabel: string;
  login: () => void;
  back: () => void;
  /** Opens another version. */
  read: (revision: number) => void;
  changed: () => Promise<void>;
  edit?: () => void;
  /** Workspace shows the post with what staff can do with it. */
  staff?: {
    /** When this version was saved, for one that is not published. */
    saved: string | null;
    notice?: ReactNode;
    /** The buttons, the most likely one first. On a phone they stay at the bottom of the screen. */
    buttons: ReactNode;
    /** What stops this version from being published. */
    problem?: ReactNode;
    remove?: ReactNode;
  };
}) {
  const [error, setError] = useState("");
  const [versions, setVersions] = useState(false);
  // A picture or PDF that is already open stays when the connection goes.
  const [reached, setReached] = useState(!offline);
  if (!offline && !reached) setReached(true);
  const policy = post.kind === "policy";
  const draft = !!staff?.saved;
  const answerable = !!staff || (!post.historical && !post.upcoming);
  const mine =
    !staff && !!session?.user && post.eligible && !post.excused && answerable;
  const asksLink = post.requests.find((r) => r.kind === "link")?.url;
  const about = post.topics.map(({ label }) => label).join(", ");
  const above = post.kind === "subject" ? subjectNames(post) : about;
  // The answer says when it is due, so the date is repeated only for whoever has nothing to answer.
  const deadline = post.deadline && !(mine && post.requests.length) && (
    <Due at={post.deadline} />
  );
  const starts = dateLabel(post.effective_at);
  // A draft without a start time of its own starts when it is published.
  const waits = Date.parse(post.effective_at) > Date.now();
  const since = !draft && (policy || post.upcoming);
  const when = staff?.saved
    ? dayName(staff.saved)
    : since
      ? starts
      : dateLabel(postedAt(post));
  const audience =
    post.audience === "All students" ? "all students" : post.audience;

  /** Records the first time the link or file is opened, only when the post asks for it. */
  function track(kind: "link" | "file") {
    if (!mine || !post.requests.some((r) => r.kind === kind && !r.done)) return;
    setError("");
    api(`revisions/${post.revision_id}/open-${kind}`, okSchema, {})
      .then(() => reread(changed))
      .catch(() =>
        setError(`Could not record that you opened the ${kind}. Try again.`),
      );
  }

  const files =
    post.upcoming && !staff
      ? []
      : post.attachments.filter(
          (a) =>
            a.scan === "clean" ||
            (post.kind === "general" && a.scan === "bypassed"),
        );
  const facts: [string, ReactNode][] = [
    ["From", post.author],
    [draft ? "Saved" : since ? "Applies from" : "Posted", when],
    ["For", post.audience],
  ];
  if (draft && waits) facts.push(["Applies from", starts]);
  if (draft && post.attachments.length > 0)
    facts.push(["Files", post.attachments.map((a) => a.filename).join(", ")]);

  return (
    <div className="post-frame">
      <div className="post-page">
        <header
          className="post-top"
          style={
            {
              "--band": policy
                ? policyColours(post, categories).tile
                : postTile(post.icon),
            } as CSSProperties
          }
        >
          <button type="button" className="text-button" onClick={back}>
            <ArrowLeft size={17} aria-hidden="true" />
            {backLabel}
          </button>
          <div className="post-heading">
            <div>
              {policy ? (
                <PolicyCategory post={post} categories={categories} />
              ) : (
                <p className="post-about">
                  <PostIcon name={post.icon} />
                  {above && <span>{above}</span>}
                </p>
              )}
              <h1>{post.title}</h1>
              <p className="post-byline">
                {draft && "Draft by "}
                {post.author}, for {audience}
                <br />
                {draft && "Saved "}
                {since && "From "}
                {draft && ["Today", "Yesterday"].includes(when)
                  ? when.toLowerCase()
                  : when}
              </p>
              {deadline}
            </div>
            <span className="post-art">
              {policy ? (
                <PolicyArt post={post} categories={categories} />
              ) : (
                <PostArt name={post.icon} />
              )}
            </span>
          </div>
        </header>
        <article className="post-text">
          {staff?.notice}
          {!draft && <VersionNotice post={post} />}
          {post.personal.length > 0 && (
            <div className="notice" role="note" aria-label="Just for you">
              {post.personal.map((line) => (
                <p key={line}>{line}</p>
              ))}
            </div>
          )}
          <PostBody text={post.body} />
          {/* The answer has the same button when it asks for this link. */}
          {post.action_url && !(mine && asksLink === post.action_url) && (
            <a className="button primary" href={post.action_url}>
              {post.action_label}
            </a>
          )}
          {post.reminder_of && (
            <a
              className="attachment"
              href={`/announcements?post=${post.reminder_of}`}
            >
              Original announcement
            </a>
          )}
          {post.links.map((link) => (
            <a
              className="attachment"
              key={link}
              href={link}
              target="_blank"
              rel="noreferrer"
              onClick={() => {
                if (link === asksLink) track("link");
              }}
            >
              <ExternalLink size={17} aria-hidden="true" />
              {link}
            </a>
          ))}
          {files.map((file) => (
            <div className="attachment-block" key={file.id}>
              {file.scan === "bypassed" && (
                <p className="mandatory-label">Malware scan skipped</p>
              )}
              {!reached ? null : file.mime.startsWith("image/") ? (
                <img
                  className="inline-image"
                  alt={file.filename}
                  src={`/api/files/${file.id}`}
                />
              ) : file.mime === "application/pdf" ? (
                <PdfPreview
                  src={`/api/files/${file.id}`}
                  filename={file.filename}
                />
              ) : null}
              <a
                className="attachment"
                href={`/api/files/${file.id}`}
                target="_blank"
                rel="noreferrer"
                onClick={() => track("file")}
              >
                <FileText size={18} aria-hidden="true" />
                {file.filename}
                <ExternalLink size={14} aria-hidden="true" />
              </a>
            </div>
          ))}
          {offline && (partial || files.length > 0) && (
            <p className="muted small offline-files">
              {partial ? "Files and links show" : "Files open"} when you’re back
              online.
            </p>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
        </article>
        <aside
          aria-label={
            staff ? "Actions and details" : "Your response and details"
          }
        >
          {staff && <div className="post-tools">{staff.buttons}</div>}
          {staff?.problem}
          {post.requests.length > 0 && answerable && (
            <Checklist
              post={post}
              signedIn={!!session?.user}
              offline={offline}
              staff={!!staff}
              login={login}
              changed={changed}
              track={track}
            />
          )}
          <dl className="post-facts">
            {facts.map(([name, value]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{value}</dd>
              </div>
            ))}
            {post.history.length > 1 && (
              <div className="post-version">
                <dt>Version {post.number}</dt>
                <dd>
                  <button
                    type="button"
                    className="text-button"
                    aria-expanded={versions}
                    onClick={() => setVersions((shown) => !shown)}
                  >
                    {versions ? "Hide" : "See"} all {post.history.length}
                  </button>
                </dd>
              </div>
            )}
          </dl>
          {versions && <Versions post={post} read={read} />}
          {edit && (
            <button type="button" className="button post-edit" onClick={edit}>
              <Plus size={16} aria-hidden="true" />
              Create new version
            </button>
          )}
          {staff?.remove}
        </aside>
      </div>
    </div>
  );
}
