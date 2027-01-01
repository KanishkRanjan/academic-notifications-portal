"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { z } from "zod";
import { ArrowLeft, Plus, Save, Download, Tags, X } from "lucide-react";
import {
  api,
  ApiError,
  announcementTopicSchema,
  topicUsageSchema,
  type TopicUsage,
  contentAllowed,
  okSchema,
  workspaceSchema,
  type PostIconName,
  type WorkspacePost,
  upload,
  type Session,
  type PortalForm,
  dateLabel,
} from "../lib/api";

import { dateTimeInput, typedMoment, wholeMoment } from "../lib/documents";
import { onReturn, useConnection } from "../lib/saved";
import { useMissed } from "../lib/reread";
import { useUnsaved } from "../lib/unsaved";
import { Categories } from "./categories";
import { AudiencePicker } from "./audience-picker";
import { InstallBand } from "./install";
import { DeviceNotifications } from "./phone";
import type { AudienceKind } from "../lib/audiences";
import { PostBody } from "./post-body";
import { IconField, PostIcon, suggestIcon } from "./post-icon";
import {
  asking,
  askingProblem,
  asksAnything,
  fields,
  RequestEditor,
} from "./post-requests";
import {
  Dialog,
  LoadError,
  SectionTabs,
  FileField,
  PageHeading,
  RestoredNote,
} from "./interaction";
import { addTimetablePath, Timetables } from "./timetables";
import {
  DeleteDialog,
  OpenedPost,
  scanResult,
  workspaceHref,
  WorkspacePosts,
} from "./workspace-posts";
import {
  routeId,
  updatePortalLocation,
  updatePortalParams,
  usePortalLocation,
} from "../lib/portal-location";
import {
  supportsContentCategories,
  workspaceLocation,
  workspacePath,
  workspaceTypes,
  type PublicationStatus,
  type WorkspaceType,
} from "../lib/content-navigation";
function errorText(e: unknown) {
  return e instanceof Error ? e.message : "The request failed.";
}
const publicationTabs = [
  { id: "drafts", label: "Unpublished" },
  { id: "published", label: "Published" },
] as const;

function workspaceType(kind: string): WorkspaceType {
  return workspaceTypes.find((item) => item.id === kind)?.id ?? "general";
}

export function Workspace({
  session,
  changed,
  build,
}: {
  session: Session;
  changed: () => void;
  build: (form?: PortalForm) => void;
}) {
  const kinds = ["general", "subject", "exam", "policy"];
  // Django decides who each kind may reach; here we only need to know a kind is writable at all.
  const areasFor = (kind: string) =>
    session.areas.filter((area) => contentAllowed(area, "write", kind));
  const availableKinds = kinds.filter((kind) => areasFor(kind).length > 0);
  // Django lists timetables only for those who may write or publish them.
  const mayTimetable = session.areas.some((area) =>
    ["write", "publish"].some((action) =>
      contentAllowed(area, action, "timetable"),
    ),
  );
  const [workspace, setWorkspace] = useState<z.infer<typeof workspaceSchema>>({
    drafts: [],
    published: [],
    forms: [],
  });
  const { pathname, params } = usePortalLocation();
  const selection = workspaceLocation(pathname);
  const category =
    selection?.category ??
    workspaceType(
      availableKinds[0] ??
        (areasFor("timetable").length ? "timetable" : "general"),
    );
  const publication = selection?.publication ?? "drafts";
  const composeMode = params.get("compose");
  const editId = routeId(params, "edit");
  const reminderId =
    category === "general" ? routeId(params, "reminder") : null;
  const draftId = routeId(params, "draft");
  const versionId = routeId(params, "version");
  const openedId = category === "forms" ? null : (draftId ?? versionId);
  const opened = openedId
    ? (draftId ? workspace.drafts : workspace.published).find(
        (post) => post.revision_id === openedId && post.kind === category,
      )
    : undefined;
  const editsDraft = composeMode === "edit" && !!draftId;
  // The draft that is changed, or the published version that a new one starts from.
  const source = editsDraft
    ? opened
    : editId
      ? opened?.id === editId
        ? opened
        : workspace.published.find(
            (post) => post.id === editId && post.kind === category,
          )
      : undefined;
  const editorKey = editsDraft
    ? `draft:${draftId}`
    : editId
      ? `edit:${category}:${editId}:${versionId ?? ""}`
      : composeMode
        ? `compose:${category}:${composeMode}:${reminderId ?? ""}`
        : "";
  const reminder = reminderId
    ? workspace.published.find(
        (post) => post.id === reminderId && post.kind === "general",
      )
    : undefined;
  const [loadedEditor, setLoadedEditor] = useState("");
  const [workspaceReady, setWorkspaceReady] = useState(false);
  const open = !!editorKey && editorKey === loadedEditor;
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [summary, setSummary] = useState("");
  const [description, setDescription] = useState("");
  const kind = category;
  const [audience, setAudience] = useState<string[]>([]);
  const revisions = workspace.drafts.filter((post) => post.kind === category);
  const published = workspace.published.filter(
    (post) => post.kind === category,
  );
  const forms = workspace.forms.filter(
    (form) => form.published === (publication === "published"),
  );
  const [topics, setTopics] = useState<string[]>([]);
  const [availableTopics, setAvailableTopics] = useState(
    session.announcement_topics,
  );
  const [topicName, setTopicName] = useState("");
  const [topicUsage, setTopicUsage] = useState<TopicUsage>("announcements");
  const editorTopics = availableTopics.filter(
    (topic) =>
      topic.usage === "both" ||
      topic.usage === (category === "policy" ? "policies" : "announcements"),
  );
  const [topicError, setTopicError] = useState("");
  const [addingTopic, setAddingTopic] = useState(false);
  const [deleting, setDeleting] = useState<PortalForm | null>(null);
  useEffect(
    () => setAvailableTopics(session.announcement_topics),
    [session.announcement_topics],
  );
  const [topicManagerOpen, setTopicManagerOpen] = useState(false);
  const [topicStatus, setTopicStatus] = useState("");
  const topicMenu = useRef<HTMLButtonElement>(null);
  const showTopicMenu =
    supportsContentCategories(category) &&
    session.can_manage_announcement_topics;
  function closeTopicManager() {
    setTopicManagerOpen(false);
    requestAnimationFrame(() => topicMenu.current?.focus());
  }
  useEffect(() => {
    if (window.location.pathname === "/workspace") {
      const url = new URL(window.location.href);
      url.pathname = workspacePath(category, "drafts");
      updatePortalLocation(url, true);
    }
  }, [category]);

  function showWorkspace(
    nextCategory: WorkspaceType,
    nextPublication: PublicationStatus,
  ) {
    updatePortalLocation(workspacePath(nextCategory, nextPublication));
  }
  const [mandatory, setMandatory] = useState(false);
  const [reason, setReason] = useState("");
  const [asks, setAsks] = useState(() => asking());
  const [effective, setEffective] = useState("");
  const [links, setLinks] = useState("");
  const [deadline, setDeadline] = useState("");
  const [includeAction, setIncludeAction] = useState(false);
  // Empty until staff pick one. Until then the icon follows the title.
  const [icon, setIcon] = useState<PostIconName | "">("");
  const [actionLabel, setActionLabel] = useState("");
  const [actionUrl, setActionUrl] = useState("");
  // A reminder and a new version go to the same students as the post they are about.
  const fixedAudience = editsDraft
    ? source?.correction || source?.reminder_of
      ? source.audience
      : undefined
    : (source ?? reminder)?.audience;
  // What was done last, and the page that says so.
  const [done, setDone] = useState({ text: "", address: "" });
  const place =
    pathname +
    (openedId ? `?${draftId ? "draft" : "version"}=${openedId}` : "");
  const message = done.address === place ? done.text : "";
  const say = (text: string, address = place) => setDone({ text, address });
  const [loadError, setLoadError] = useState("");
  const [draftError, setDraftError] = useState("");
  const [actionError, setActionError] = useState("");
  const [saving, setSaving] = useState(false);
  const [chosen, setChosen] = useState<File[]>([]);
  const [removed, setRemoved] = useState<string[]>([]);
  const [skipCheck, setSkipCheck] = useState(false);
  const [skipReason, setSkipReason] = useState("");
  // The version that the text on the screen was written over. The list may show a newer one since.
  const [base, setBase] = useState({ id: 0, version: "" });
  const typed = {
    title,
    body,
    summary,
    description,
    audience,
    topics,
    mandatory,
    reason,
    asks,
    effective,
    links,
    deadline,
    includeAction,
    icon,
    actionLabel,
    actionUrl,
    removed,
    files: chosen.map(({ name }) => name),
    base,
  };
  const work = useUnsaved(open ? `post-${editorKey}` : "", typed, (kept) => {
    setTitle(kept.title);
    setBody(kept.body);
    setSummary(kept.summary);
    setDescription(kept.description);
    setAudience(kept.audience);
    setTopics(kept.topics);
    setMandatory(kept.mandatory);
    setReason(kept.reason);
    setAsks(kept.asks);
    setEffective(kept.effective);
    setLinks(kept.links);
    setDeadline(kept.deadline);
    setIncludeAction(kept.includeAction);
    setIcon(kept.icon);
    setActionLabel(kept.actionLabel);
    setActionUrl(kept.actionUrl);
    setRemoved(kept.removed);
    setBase(kept.base);
  });
  const editorTitle = useRef<HTMLInputElement>(null);
  const editorToggle = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (open) editorTitle.current?.focus();
  }, [open]);
  const allowed = (post: WorkspacePost, action: string) =>
    session.areas.some(
      (a) => a.id === post.area_id && contentAllowed(a, action, post.kind),
    );
  const mayDownload = (form: PortalForm) =>
    ["form.responses", "form.export"].every((wanted) =>
      session.areas.some(
        (a) => a.id === form.area_id && a.permissions.includes(wanted),
      ),
    );
  const canWrite = availableKinds.includes(category);
  // Staff choose the icon of these posts. The value is the icon when no word in the title fits.
  const ownIcon =
    kind === "general"
      ? "announcement"
      : kind === "subject"
        ? "subject"
        : kind === "exam"
          ? "exam"
          : undefined;
  const editorLabel = {
    general: "announcement",
    exam: "exam notice",
    policy: "policy",
    subject: "subject update",
    forms: "form",
    timetable: "timetable",
  }[category];
  const canAddTimetable =
    category === "timetable" &&
    areasFor("timetable").length > 0 &&
    !params.has("timetable");
  const editorAllowed = Boolean(
    editsDraft || editId
      ? source && !source.taken_down && allowed(source, "write")
      : composeMode === "new" && canWrite && (!reminderId || reminder),
  );

  useEffect(() => {
    if (!editorKey) {
      setLoadedEditor("");
      return;
    }
    if (!editorAllowed || editorKey === loadedEditor) return;
    // Nothing is chosen for the writer: an untouched draft must not reach the whole college.
    const start = source ?? reminder;
    setAudience(start?.audience_keys ?? []);
    setTitle(
      source?.title ??
        (reminder ? `Reminder: ${reminder.title}`.slice(0, 200) : ""),
    );
    // An icon that fits the title keeps following it.
    setIcon(
      start && start.icon !== suggestIcon(start.title, ownIcon)
        ? start.icon
        : "",
    );
    setBody(source?.body ?? "");
    setTopics(start?.topics.map((topic) => topic.id) ?? []);
    setDeadline(dateTimeInput(start?.deadline));
    setIncludeAction(!!start?.action_url);
    setActionLabel(start?.action_label ?? "");
    setActionUrl(start?.action_url ?? "");
    setLinks(source?.links.join("\n") ?? "");
    setAsks(asking(source?.asks));
    setMandatory(source?.mandatory_set ?? false);
    setReason(source?.mandatory_reason ?? "");
    // For other kinds it says what changed, so a new version needs its own.
    setSummary(
      source && (editsDraft || source.kind === "general") ? source.summary : "",
    );
    setDescription(source?.description ?? "");
    // A new version starts when it is published, unless the one before still waits for its start.
    setEffective(
      dateTimeInput(
        editsDraft || source?.upcoming ? source?.starts : undefined,
      ),
    );
    setBase({ id: source?.revision_id ?? 0, version: source?.version ?? "" });
    setChosen([]);
    setRemoved([]);
    setSkipCheck(false);
    setSkipReason("");
    setDraftError("");
    setActionError("");
    setLoadedEditor(editorKey);
  }, [
    editorAllowed,
    editorKey,
    editsDraft,
    loadedEditor,
    ownIcon,
    reminder,
    source,
  ]);

  useEffect(() => {
    if (draftId && category === "forms")
      document
        .getElementById(`workspace-draft-${draftId}`)
        ?.scrollIntoView({ block: "nearest" });
  }, [category, draftId, workspace]);
  /** Reads the posts again. `moved` leads to another address in the same step, so that the page never
   * looks for a version where it is not any more. */
  const refresh = useCallback(async (moved?: () => void) => {
    let found: z.infer<typeof workspaceSchema> | undefined;
    let problem = "";
    try {
      found = await api("workspace", workspaceSchema);
    } catch (err) {
      problem = errorText(err);
    }
    flushSync(() => {
      if (found) {
        setWorkspace(found);
        setWorkspaceReady(true);
      }
      setLoadError(problem);
      moved?.();
    });
  }, []);
  useEffect(() => {
    void refresh();
  }, [refresh]);
  // Once the rest of the page could be read again, or the connection is back, this is read too.
  const missed = !!useMissed();
  useEffect(() => {
    if (loadError) return onReturn(() => void refresh());
  }, [loadError, refresh]);
  const behind = useRef(false);
  useEffect(() => {
    if (behind.current && !missed && loadError) void refresh();
    behind.current = missed;
  }, [missed, loadError, refresh]);
  if (opened && !open && !editorKey && loadError)
    // What was read before may be older than what was saved, so nothing can be done with it.
    return (
      <section>
        <button
          type="button"
          className="text-button back"
          onClick={() => showWorkspace(category, publication)}
        >
          <ArrowLeft size={16} aria-hidden="true" /> Back to workspace
        </button>
        <PageHeading title="Workspace" />
        {message && (
          <p role="status" className="notice">
            {message}
          </p>
        )}
        <LoadError message={loadError} retry={() => void refresh()} />
      </section>
    );
  if (opened && !open && !editorKey)
    return (
      <OpenedPost
        key={opened.revision_id}
        post={opened}
        session={session}
        message={message}
        say={say}
        refresh={refresh}
        changed={changed}
      />
    );
  // A new address for an old draft would only confuse, so the list says what happened to it.
  const missing = !!openedId && !opened && workspaceReady && !loadError;
  const files = (source?.attachments ?? []).filter(
    ({ id }) => !removed.includes(id),
  );
  const due = wholeMoment(deadline);
  // Whoever may not decide this still sees it on a draft of somebody who did.
  const mayRequire =
    !!source?.mandatory_set ||
    session.areas.some((area) =>
      area.permissions.includes("notification.mandatory"),
    );
  const hasDeadline = kind === "general" || asksAnything(asks);
  const maySkipCheck =
    kind === "general" &&
    session.areas.some((area) => area.permissions.includes("files.scan.skip"));
  return (
    <section>
      <PageHeading
        title="Workspace"
        help="Draft, review, and publish updates for the right audience."
        actions={
          <>
            {canAddTimetable && (
              <button
                type="button"
                className="button primary"
                onClick={() => updatePortalLocation(addTimetablePath())}
              >
                <Plus size={17} aria-hidden="true" /> Add timetable
              </button>
            )}
            {(canWrite || open || category === "forms") && (
              <button
                ref={editorToggle}
                className={open ? "button" : "button primary"}
                disabled={saving}
                onClick={() => {
                  if (open)
                    updatePortalParams(
                      { compose: null, edit: null, reminder: null },
                      true,
                    );
                  else if (category === "forms") build();
                  else
                    updatePortalParams({
                      compose: "new",
                      draft: null,
                      type: null,
                      reminder: null,
                    });
                }}
              >
                {open ? <X size={17} /> : <Plus size={17} />}
                {open ? "Close editor" : `New ${editorLabel}`}
              </button>
            )}
            {showTopicMenu && (
              <button
                ref={topicMenu}
                type="button"
                className="button workspace-topic-menu"
                aria-label="Manage categories"
                aria-haspopup="dialog"
                title="Manage categories"
                onClick={() => setTopicManagerOpen(true)}
              >
                <Tags size={20} aria-hidden="true" />
              </button>
            )}
          </>
        }
      />
      {message && !open && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
      {actionError && (
        <p role="alert" className="error">
          {actionError}
        </p>
      )}
      {loadError && (
        <LoadError message={loadError} retry={() => void refresh()} />
      )}
      {showTopicMenu && topicManagerOpen && (
        <Categories
          usage={category === "policy" ? "policies" : "announcements"}
          changed={(topics) => {
            setAvailableTopics(topics);
            changed();
          }}
          close={closeTopicManager}
        />
      )}
      {deleting && (
        <DeleteDialog
          title={deleting.title}
          stays={deleting.number > 1 ? "Other versions of this form stay." : ""}
          close={() => setDeleting(null)}
          remove={async () => {
            await api(`forms/${deleting.version_id}/delete`, okSchema, {});
            setDeleting(null);
            await refresh();
            changed();
            say("Draft deleted.");
            setActionError("");
          }}
        />
      )}
      {missing && (
        <p className="notice" role="status">
          {draftId
            ? "This draft is not here any more. It was published or deleted."
            : "This version is not here any more. A newer one took its place."}
        </p>
      )}
      {editorKey && !missing && !open && workspaceReady && !editorAllowed && (
        <p className="notice" role="status">
          This editor is unavailable. Check your publishing permissions.
        </p>
      )}
      {open && (
        <form
          className="editor workspace-editor"
          onSubmit={async (e) => {
            e.preventDefault();
            if (fixedAudience === undefined && !audience.length) {
              setDraftError("Choose who receives this before saving.");
              return;
            }
            const problem = askingProblem(asks);
            if (problem) {
              setDraftError(problem);
              return;
            }
            if (saving) return;
            setSaving(true);
            setDraftError("");
            try {
              const result = await api(
                "posts",
                z.object({ id: z.number(), revision_id: z.number() }),
                {
                  title,
                  body,
                  summary,
                  description: kind === "policy" ? description : "",
                  kind,
                  icon: ownIcon ? icon || suggestIcon(title, ownIcon) : "",
                  topics: supportsContentCategories(kind)
                    ? topics.filter((id) =>
                        editorTopics.some((topic) => topic.id === id),
                      )
                    : [],
                  mandatory,
                  mandatory_reason: reason,
                  ...fields(asks),
                  deadline: hasDeadline
                    ? typedMoment(deadline, (source ?? reminder)?.deadline)
                    : null,
                  action_label: includeAction ? actionLabel : "",
                  action_url: includeAction ? actionUrl : "",
                  // Left empty, Django starts it at the moment it is published.
                  effective_at: typedMoment(effective, source?.starts),
                  links: links.split("\n").filter(Boolean),
                  ...(editsDraft
                    ? {
                        revision_id: draftId,
                        version: base.version,
                        remove_files: removed,
                      }
                    : source
                      ? {
                          item_id: source.id,
                          base_revision: base.id,
                          remove_files: removed,
                          reminder_of: source.reminder_of,
                        }
                      : { reminder_of: reminderId }),
                  ...(fixedAudience === undefined || (!source && reminder)
                    ? { audience }
                    : {}),
                },
              );
              work.saved();
              const failed: string[] = [];
              for (const file of chosen)
                try {
                  await upload(
                    `revisions/${result.revision_id}/upload${skipCheck ? "-without-scan" : ""}`,
                    file,
                    skipCheck ? skipReason : undefined,
                  );
                } catch (error) {
                  failed.push(
                    `${file.name} was not added. ${errorText(error)}`,
                  );
                }
              const address = `${workspacePath(category, "drafts")}?draft=${result.revision_id}`;
              say(["Draft saved.", ...failed].join(" "), address);
              await refresh(() => {
                if (editsDraft) updatePortalParams({ compose: null }, true);
                else updatePortalLocation(address, true, 0);
              });
              window.scrollTo(0, 0);
            } catch (e) {
              setDraftError(errorText(e));
              // Somebody may have changed or published it, so opening it again shows that.
              if (e instanceof ApiError) void refresh();
            } finally {
              setSaving(false);
            }
          }}
        >
          <h2>
            {reminder
              ? "New reminder"
              : editsDraft
                ? "Edit draft"
                : source
                  ? `New ${editorLabel} version`
                  : `New ${editorLabel}`}
          </h2>
          {work.restored && (
            <RestoredNote startAgain={work.startAgain}>
              If you had chosen new files, choose them again.
            </RestoredNote>
          )}
          {source && !editsDraft && (
            <p className="notice">
              Students keep the published version until you publish this one.
            </p>
          )}
          {editsDraft && source && source.state !== "draft" && (
            <p className="notice">
              Once you save, this policy has to be reviewed and approved again.
            </p>
          )}
          <AudiencePicker
            kind={kind as AudienceKind}
            value={audience}
            onChange={(keys) => {
              setAudience(keys);
              if (composeMode === "new")
                updatePortalParams({ audience: keys.join(",") || null }, true);
            }}
            fixed={fixedAudience}
          />
          {supportsContentCategories(kind) && !!editorTopics.length && (
            <fieldset className="category-fields">
              <legend>Categories (optional)</legend>
              {editorTopics.map((topic) => (
                <label className="choice" key={topic.id}>
                  <input
                    type="checkbox"
                    checked={topics.includes(topic.id)}
                    onChange={(e) => {
                      const checked = e.target.checked;
                      setTopics((selected) =>
                        checked
                          ? [...selected, topic.id]
                          : selected.filter((id) => id !== topic.id),
                      );
                    }}
                  />
                  {topic.label}
                </label>
              ))}
            </fieldset>
          )}
          <label className="field">
            Title
            <input
              required
              ref={editorTitle}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              maxLength={200}
            />
          </label>
          {kind === "policy" && (
            <label className="field">
              Short description (optional)
              <input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                maxLength={140}
                aria-describedby="policy-description-help"
              />
              <small className="muted" id="policy-description-help">
                One line under the title that says what the policy is about. For
                example: Time off for a wedding, a death or an emergency at
                home. Left empty, students see the start of the message.
              </small>
            </label>
          )}
          {ownIcon && (
            <IconField
              key={editorKey}
              title={title}
              value={icon}
              fallback={ownIcon}
              onChange={setIcon}
            />
          )}
          <label className="field">
            Message
            <textarea
              aria-label="Message"
              required
              className="body-editor"
              value={body}
              onChange={(e) => setBody(e.target.value)}
            />
            {kind === "general" && (
              <small className="muted">
                Use # for a heading, - for a list item, or [Link
                name](https://example.com) for a named link.
              </small>
            )}
          </label>
          <label className="field">
            {kind === "general" ? "Short summary" : "Change summary"}
            <input
              required
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              maxLength={500}
            />
          </label>
          <div className="two-columns">
            <label className="field">
              Effective at, leave blank for now
              <input
                type="datetime-local"
                value={effective}
                onChange={(e) => setEffective(e.target.value)}
                onInput={(e) => setEffective(e.currentTarget.value)}
              />
            </label>
          </div>
          <label className="field">
            Links, one per line
            <textarea
              value={links}
              onChange={(e) => setLinks(e.target.value)}
            />
          </label>
          <div className="two-columns">
            {kind === "general" && (
              <label className="field">
                Deadline (optional)
                <input
                  type="datetime-local"
                  value={deadline}
                  onChange={(e) => setDeadline(e.target.value)}
                />
              </label>
            )}
            <div className="field">
              <span id="draft-files">
                {files.length ? "Files" : "Files (optional)"}
              </span>
              {files.length > 0 && (
                <ul className="draft-files" aria-labelledby="draft-files">
                  {files.map((file) => (
                    <li key={file.id}>
                      <strong>{file.filename}</strong>
                      <span>{scanResult(file.scan)}</span>
                      <button
                        type="button"
                        className="text-button danger-text"
                        aria-label={`Remove ${file.filename}`}
                        onClick={() => setRemoved([...removed, file.id])}
                      >
                        Remove
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <FileField
                key={editorKey}
                multiple
                accept=".pdf,.png,.jpg,.jpeg,.docx,.xlsx"
                aria-labelledby="draft-files"
                onChange={(event) =>
                  setChosen(Array.from(event.currentTarget.files ?? []))
                }
              />
              {chosen.length > 0 && maySkipCheck && (
                <label className="choice">
                  <input
                    type="checkbox"
                    checked={skipCheck}
                    onChange={(e) => setSkipCheck(e.target.checked)}
                  />
                  Skip the malware check
                </label>
              )}
              {chosen.length > 0 && maySkipCheck && skipCheck && (
                <label className="field">
                  Reason (kept in the activity log)
                  <input
                    required
                    maxLength={500}
                    value={skipReason}
                    onChange={(e) => setSkipReason(e.target.value)}
                  />
                </label>
              )}
            </div>
          </div>
          {kind === "general" && (
            <>
              <label className="choice">
                <input
                  type="checkbox"
                  checked={includeAction}
                  onChange={(e) => setIncludeAction(e.target.checked)}
                />
                Add an action link
              </label>
              {includeAction && (
                <div className="two-columns">
                  <label className="field">
                    Link label
                    <input
                      required
                      maxLength={80}
                      value={actionLabel}
                      onChange={(e) => setActionLabel(e.target.value)}
                    />
                  </label>
                  <label className="field">
                    Link URL
                    <input
                      required
                      type="url"
                      maxLength={2000}
                      value={actionUrl}
                      onChange={(e) => setActionUrl(e.target.value)}
                    />
                  </label>
                </div>
              )}
            </>
          )}
          {supportsContentCategories(kind) && title && summary && (
            <details className="workspace-post-preview">
              <summary>Preview announcement</summary>
              <div className="icon-now">
                {ownIcon && (
                  <PostIcon name={icon || suggestIcon(title, ownIcon)} />
                )}
                <div>
                  <strong>{title}</strong>
                  <p>{summary}</p>
                </div>
              </div>
              {hasDeadline && due && <p>Deadline {dateLabel(due)}</p>}
              {includeAction && actionLabel && (
                <p className="muted">{actionLabel}</p>
              )}
              {kind === "general" && <PostBody text={body} />}
            </details>
          )}
          <RequestEditor
            value={asks}
            onChange={setAsks}
            audience={
              fixedAudience === undefined
                ? audience
                : ((source ?? reminder)?.audience_keys ?? audience)
            }
            kept={
              source?.asks.target_title
                ? {
                    value: asking(source.asks).target,
                    label: source.asks.target_title,
                  }
                : undefined
            }
          />
          {kind !== "general" && asksAnything(asks) && (
            <label className="field">
              Deadline (optional)
              <input
                type="datetime-local"
                value={deadline}
                onChange={(e) => setDeadline(e.target.value)}
              />
            </label>
          )}
          {mayRequire && (
            <label className="choice">
              <input
                type="checkbox"
                checked={mandatory}
                onChange={(e) => setMandatory(e.target.checked)}
              />
              Mandatory notification
            </label>
          )}
          {mandatory && (
            <label className="field">
              Why is it mandatory?
              <input
                required
                maxLength={500}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
          )}
          {draftError && (
            <p role="alert" className="error">
              {draftError}
            </p>
          )}
          <button
            className="button primary"
            disabled={
              saving || (fixedAudience === undefined && !audience.length)
            }
          >
            <Save size={16} />
            {saving ? "Saving draft…" : "Save draft"}
          </button>
        </form>
      )}
      {!open && (
        <SectionTabs
          label="Workspace categories"
          items={workspaceTypes.filter(
            ({ id }) => id !== "timetable" || id === category || mayTimetable,
          )}
          selected={category}
          onSelect={(next) => {
            showWorkspace(next, publication);
            setTopicManagerOpen(false);
            say("");
          }}
        >
          {category === "timetable" ? (
            <Timetables publication={publication} changed={changed} />
          ) : (
            <SectionTabs
              label="Publication status"
              items={[...publicationTabs]}
              selected={publication}
              onSelect={(next) => showWorkspace(category, next)}
            >
              <h2 className="visually-hidden">
                {publicationTabs.find(({ id }) => id === publication)?.label}
              </h2>
              {category !== "forms" && workspaceReady && (
                <WorkspacePosts
                  posts={publication === "published" ? published : revisions}
                  me={session.user?.id}
                  drafts={publication === "drafts"}
                />
              )}
              {category === "forms" && (
                <div className="workspace-list">
                  {!forms.length && workspaceReady && (
                    <p className="empty">
                      No{" "}
                      {publication === "published"
                        ? "published"
                        : "unpublished"}{" "}
                      forms yet.
                    </p>
                  )}
                  {forms.map((f) => (
                    <div
                      className="draft-row"
                      key={f.version_id}
                      id={`workspace-draft-${f.version_id}`}
                    >
                      <div>
                        <span className="badge purple">
                          {f.published ? "Published" : "Draft"}
                        </span>
                        <h3>{f.title}</h3>
                        <p className="muted small">
                          Version {f.number} · {f.audience} · Closes{" "}
                          {dateLabel(f.deadline)}
                        </p>
                      </div>
                      <div className="draft-actions">
                        <button className="button" onClick={() => build(f)}>
                          New version
                        </button>
                        {!f.published && (
                          <button
                            className="button primary"
                            onClick={async () => {
                              try {
                                await api(
                                  `forms/${f.version_id}/publish`,
                                  okSchema,
                                  {},
                                );
                                await refresh();
                                changed();
                                say("Form published.");
                                setActionError("");
                              } catch (e) {
                                say("");
                                setActionError(errorText(e));
                              }
                            }}
                          >
                            Publish
                          </button>
                        )}
                        {!f.published && (
                          <button
                            className="button"
                            onClick={() => setDeleting(f)}
                          >
                            Delete draft
                          </button>
                        )}
                        {f.published && mayDownload(f) && (
                          <a
                            className="button"
                            href={`/api/export/form/${f.version_id}`}
                          >
                            <Download size={16} />
                            Responses
                          </a>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </SectionTabs>
          )}
        </SectionTabs>
      )}
    </section>
  );
}
const preferencesSchema = z.array(
  z.object({ category_id: z.number(), inbox: z.boolean(), email: z.boolean() }),
);
const DELIVERY = [
  { label: "Inbox and email", inbox: true, email: true },
  { label: "Inbox only", inbox: true, email: false },
  { label: "Off", inbox: false, email: false },
];
const CATEGORY_ICONS: Record<string, PostIconName> = {
  Academics: "subject",
  Policies: "policy",
};
const categoryIcon = (name: string) =>
  CATEGORY_ICONS[name] ?? suggestIcon(name);

export function Preferences({
  session,
  changePassword,
}: {
  session: Session;
  changePassword: () => void;
}) {
  const [preferences, setPreferences] = useState<z.infer<
    typeof preferencesSchema
  > | null>(null);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");
  const { offline } = useConnection();
  const staff = session.user?.category === "management";
  const always = session.categories.filter(
    (category) => category.notification_rule === "forced",
  );
  const [failed, setFailed] = useState("");
  const load = useCallback(() => {
    setFailed("");
    api("preferences", preferencesSchema)
      .then(setPreferences)
      .catch((e) => setFailed(errorText(e)));
  }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (!saved) return;
    const timer = setTimeout(() => setSaved(false), 2500);
    return () => clearTimeout(timer);
  }, [saved]);
  async function choose(id: number, inbox: boolean, email: boolean) {
    const next = { category_id: id, inbox, email };
    setSaved(false);
    setError("");
    try {
      await api("preferences", okSchema, next);
      setPreferences((all) => [
        ...(all ?? []).filter((p) => p.category_id !== id),
        next,
      ]);
      setSaved(true);
    } catch (e) {
      setError(errorText(e));
    }
  }
  return (
    <section>
      <PageHeading
        title="Preferences"
        help="Choose how much you want to hear about each one."
        actions={
          <span role="status" className="preference-saved">
            {saved && "Saved"}
          </span>
        }
      />
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <InstallBand />
      {failed && <LoadError message={failed} retry={load} />}
      {preferences && (
        <>
          <div className="preference-list">
            <DeviceNotifications
              phoneKey={session.integrations.phone}
              failed={setError}
            />
            {session.categories
              .filter((category) => !always.includes(category))
              .map(({ id, name }) => {
                const current = preferences.find(
                  (p) => p.category_id === id,
                ) ?? { inbox: true, email: true };
                return (
                  <div className="preference-row" key={id}>
                    <strong>
                      <PostIcon name={categoryIcon(name)} size={26} />
                      {name}
                    </strong>
                    <div
                      className="preference-choice"
                      role="radiogroup"
                      aria-label={name}
                    >
                      {DELIVERY.map(({ label, inbox, email }) => (
                        <label key={label}>
                          <input
                            type="radio"
                            name={`preference-${id}`}
                            disabled={offline}
                            checked={
                              current.inbox === inbox && current.email === email
                            }
                            onChange={() => void choose(id, inbox, email)}
                          />
                          {label}
                        </label>
                      ))}
                    </div>
                  </div>
                );
              })}
          </div>
          <div className="preference-always">
            <PostIcon
              name={always[0] ? categoryIcon(always[0].name) : "important"}
              size={24}
            />
            <div>
              <strong>
                Always sent to you:{" "}
                {always.length
                  ? always.map((category) => category.name).join(", ")
                  : "required notices"}
              </strong>
              <p>
                {always.length > 0 && "So is anything marked as required. "}
                You get these in your inbox and by email.
              </p>
            </div>
          </div>
        </>
      )}
      {staff && (
        <>
          <p className="fine-print">
            {session.integrations.email.startsWith("local")
              ? "Email is off on this portal: messages are saved to a folder instead of being sent."
              : "Email is on. Check that a test message arrives before you rely on it."}
            {!session.integrations.phone &&
              " Device notifications are not set up on this portal."}
          </p>
          <div className="preference-password">
            <h2>Password</h2>
            <button className="button" onClick={changePassword}>
              Change password
            </button>
          </div>
        </>
      )}
    </section>
  );
}
