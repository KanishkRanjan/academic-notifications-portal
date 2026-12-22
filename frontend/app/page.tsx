"use client";
import {
  Fragment,
  useCallback,
  useEffect,
  useState,
  useRef,
  type MouseEvent,
} from "react";
import Image from "next/image";
import { z } from "zod";
import {
  ArrowLeft,
  Bell,
  BookOpen,
  CalendarDays,
  Check,
  ChevronRight,
  FileText,
  GraduationCap,
  LayoutDashboard,
  LogIn,
  LogOut,
  Megaphone,
  Menu,
  Plus,
  Search,
  Settings2,
  ShieldCheck,
  Users,
  Vote,
  X,
  ExternalLink,
  BarChart3,
  History,
  Inbox,
} from "lucide-react";
import { Dialog, LoadError } from "../components/interaction";
import { filterUpdates, UpdateFilters } from "../components/update-filters";
import { AudiencePicker } from "../components/audience-picker";
import { readingNodeSchema, type ReadingNode } from "../lib/audiences";
import { PostBody } from "../components/post-body";
import { PolicyCategories } from "../components/policy-categories";
import {
  SavePolicyLibrary,
  useOfflinePolicies,
} from "../components/offline-policies";
import {
  offlinePolicies,
  supportsOfflinePolicies,
} from "../lib/offline-policies";
import {
  api,
  contentAllowed,
  loadSession,
  sessionSchema,
  postSchema,
  workspaceSchema,
  detailSchema,
  formSchema,
  pollSchema,
  okSchema,
  type Session,
  type Post,
  type Detail,
  type PortalForm,
  type Poll,
  dateLabel,
} from "../lib/api";
import { PdfPreview } from "../components/pdf-preview";
import { Meetings } from "../components/meetings";
import { FormBuilder, ResponseForm } from "../components/forms";
import { Workspace, Preferences } from "../components/manage";
import { RolesManager } from "../components/roles";

import { RecoveryDialog } from "../components/recovery";
import type { RecoveryMode } from "../lib/onboarding";
import { Reports } from "../components/reporting";
import { AcademicAdmin } from "../components/academic";
import { StaffClassCards } from "../components/class-cards";
import { MySchedule } from "../components/my-schedule";
import { PasswordDialog } from "../components/password";
import type { WorkspaceStart } from "../lib/academic";
import {
  portalPaths,
  portalView,
  workspacePath,
  workspaceTypes,
  type View,
} from "../lib/content-navigation";
import {
  routeId,
  returnToPortalList,
  updatePortalLocation,
  updatePortalParams,
  usePortalLocation,
} from "../lib/portal-location";

const navigation = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "general", label: "Announcements", icon: Megaphone },
  { id: "subject", label: "Subject updates", icon: BookOpen },
  { id: "exam", label: "Examinations", icon: GraduationCap },
  { id: "policy", label: "Policies", icon: ShieldCheck },
  { id: "timetable", label: "Class card", icon: CalendarDays },
  { id: "forms", label: "Forms", icon: FileText },
  { id: "polls", label: "Polls", icon: Vote },
  { id: "meetings", label: "Meetings", icon: CalendarDays },
] satisfies { id: View; label: string; icon: typeof Bell }[];
const kindLabel: Record<string, string> = {
  general: "General",
  subject: "Academics",
  exam: "Examinations",
  policy: "Policy",
  timetable: "Class card",
};
function takeRecoveryLink(): RecoveryMode | null {
  const params = new URLSearchParams(window.location.hash.slice(1));
  const uid = params.get("reset_uid"),
    token = params.get("reset_token");
  const mode: RecoveryMode | null =
    window.location.hash === "#recover"
      ? { kind: "request" }
      : uid && token
        ? { kind: "reset", uid, token }
        : null;
  if (mode)
    updatePortalLocation(
      window.location.pathname + window.location.search,
      true,
    );
  return mode;
}

export default function Portal() {
  const offline = useOfflinePolicies();
  const [session, setSession] = useState<Session | null>(null);
  const [posts, setPosts] = useState<Post[]>([]);
  const [announcements, setAnnouncements] = useState<Post[]>([]);
  const [readingTree, setReadingTree] = useState<ReadingNode[]>([]);
  const [inbox, setInbox] = useState<Post[]>([]);
  const [forms, setForms] = useState<PortalForm[]>([]);
  const [polls, setPolls] = useState<Poll[]>([]);
  const { pathname, params } = usePortalLocation();
  const view = portalView(pathname, params);
  const postId = routeId(params, "post");
  const revisionId = routeId(params, "revision");
  const sourceNotice = params.get("source") === "notice";
  const focusNotice = routeId(params, "notice");
  const formVersion =
    view === "forms" || view === "builder" ? routeId(params, "version") : null;
  const activeForm =
    view === "forms"
      ? forms.find((form) => form.version_id === formVersion)
      : undefined;
  const [reading, setReading] = useState<{
    key: string;
    post: Detail | null;
  } | null>(null);
  const readingKey = postId
    ? `${postId}:${revisionId ?? "current"}:${sourceNotice}`
    : "";
  const detail = reading?.key === readingKey ? reading.post : null;
  const [loginOpen, setLoginOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [recovery, setRecovery] = useState<RecoveryMode | null>(null);
  const mustChangePassword = session?.user?.must_change_password ?? false;
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [classCards, setClassCards] = useState<
    | { kind: "loading" }
    | { kind: "ready"; posts: Post[] }
    | { kind: "error"; message: string }
  >({ kind: "loading" });
  const [classCardRetry, setClassCardRetry] = useState(0);
  const [mobile, setMobile] = useState(false);
  const sidebar = useRef<HTMLElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    if (mobile)
      sidebar.current?.querySelector<HTMLAnchorElement>("nav a")?.focus();
  }, [mobile]);
  useEffect(() => {
    const onPopState = () => {
      setError("");
      setMobile(false);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);
  function closeMenu() {
    setMobile(false);
    menuButton.current?.focus();
  }
  const refresh = useCallback(async () => {
    const current = await loadSession();
    setSession(current);
    const [currentPosts, notices, audienceTree] = await Promise.all([
      api("public/posts", z.array(postSchema)),
      api("public/announcements", z.array(postSchema)),
      // Only the audience filter needs this, so updates still load without it.
      api("public/audiences", z.array(readingNodeSchema)).catch(() => []),
    ]);
    setPosts(currentPosts);
    setReadingTree(audienceTree);
    setAnnouncements(notices);
    if (current.user && !current.user.must_change_password) {
      const [i, f, p] = await Promise.all([
        api("inbox", z.array(postSchema)),
        api("forms", z.array(formSchema)),
        api("polls", z.array(pollSchema)),
      ]);
      setInbox(i);
      setForms(f);
      setPolls(p);
    } else {
      setInbox([]);
      setForms([]);
      setPolls([]);
    }
  }, []);
  useEffect(() => {
    const onHashChange = () => {
      const mode = takeRecoveryLink();
      if (mode)
        void loadSession()
          .then(() => setRecovery(mode))
          .catch((e) =>
            setError(
              e instanceof Error ? e.message : "Could not open recovery.",
            ),
          );
    };
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);
  useEffect(() => {
    if (
      view !== "timetable" ||
      session?.user?.category !== "student" ||
      session.user.must_change_password
    )
      return;
    let active = true;
    setClassCards({ kind: "loading" });
    void api("class-cards", z.array(postSchema)).then(
      (posts) => {
        if (active) setClassCards({ kind: "ready", posts });
      },
      (err: unknown) => {
        if (active)
          setClassCards({
            kind: "error",
            message:
              err instanceof Error
                ? err.message
                : "Could not load your class card.",
          });
      },
    );
    return () => {
      active = false;
    };
  }, [view, session?.user, classCardRetry]);
  const guestViewsRecorded = useRef(new Set<number>());
  const postRequest = useRef(0);
  const readPost = useCallback(
    async (id: number, revision: number | null, notice = false) => {
      const requestId = ++postRequest.current;
      const key = `${id}:${revision ?? "current"}:${notice}`;
      try {
        const post = await api(
          `public/posts/${id}${revision ? `?revision=${revision}${notice ? "&notice=1" : ""}` : ""}`,
          detailSchema,
        );
        if (requestId !== postRequest.current) return;
        setReading({ key, post });
        if (
          post.kind === "policy" &&
          !revision &&
          !post.historical &&
          supportsOfflinePolicies()
        ) {
          void offlinePolicies({ type: "save-policy", id }).catch(() => {});
        }
        if (post.upcoming) return;
        const s = await loadSession();
        if (s.user && !s.user.must_change_password)
          await api(`revisions/${post.revision_id}/open`, okSchema, {});
        if (!s.user && !guestViewsRecorded.current.has(post.revision_id)) {
          guestViewsRecorded.current.add(post.revision_id);
          void api(
            `public/revisions/${post.revision_id}/view`,
            okSchema,
            {},
          ).catch(() => {
            guestViewsRecorded.current.delete(post.revision_id);
          });
        }
      } catch (e) {
        if (requestId !== postRequest.current) return;
        setReading((current) =>
          current?.key === key && current.post ? current : { key, post: null },
        );
        setError(
          e instanceof Error ? e.message : "Could not open announcement.",
        );
      }
    },
    [],
  );

  function openPost(id: number, revision?: number, notice = false) {
    setError("");
    const previous = Number(window.history.state?.portalBackSteps) || 0;
    const steps = postId ? (previous ? previous + 1 : undefined) : 1;
    updatePortalParams(
      {
        post: String(id),
        revision: revision ? String(revision) : null,
        source: notice ? "notice" : null,
      },
      false,
      steps,
    );
    main.current?.focus();
    window.scrollTo(0, 0);
  }

  useEffect(() => {
    if (view === "general" && !postId && focusNotice && announcements.length) {
      document
        .getElementById(`notice-${focusNotice}`)
        ?.scrollIntoView({ block: "center" });
    }
  }, [announcements, focusNotice, postId, view]);

  const userId = session?.user?.id;
  useEffect(() => {
    postRequest.current++;
    setReading(null);
    if (postId && !loading) void readPost(postId, revisionId, sourceNotice);
    return () => {
      postRequest.current++;
    };
  }, [postId, revisionId, sourceNotice, loading, userId, readPost]);
  useEffect(() => {
    void (async () => {
      try {
        const recoveryMode = takeRecoveryLink();
        await refresh();
        if (recoveryMode) setRecovery(recoveryMode);
        const p = new URLSearchParams(window.location.search);

        if (p.get("google-signin") === "failed")
          setError(
            "Could not sign in. Use your registered college Google account or contact management.",
          );
        if (p.has("google-signin"))
          updatePortalParams({ "google-signin": null }, true);
        const recoveryToken = new URLSearchParams(
          window.location.hash.slice(1),
        ).get("student_recovery");
        if (recoveryToken) {
          updatePortalLocation("/", true);
          const result = await api(
            "student-google/redeem",
            z.object({ url: z.url() }),
            { token: recoveryToken },
          );
          window.location.assign(result.url);
        }
      } catch (e) {
        setError(e instanceof Error ? e.message : "Unable to connect.");
      } finally {
        setLoading(false);
      }
    })();
  }, [refresh]);
  const currentPolicyId =
    detail?.kind === "policy" && !detail.historical ? detail.id : null;
  useEffect(() => {
    if (currentPolicyId === null) return;
    const reconnect = () => window.location.reload();
    window.addEventListener("online", reconnect);
    return () => window.removeEventListener("online", reconnect);
  }, [currentPolicyId]);
  function go(destination: string, replace = false) {
    setError("");
    setMobile(false);
    updatePortalLocation(destination, replace);
    main.current?.focus();
  }

  function followNavigation(event: MouseEvent<HTMLAnchorElement>) {
    if (
      event.ctrlKey ||
      event.metaKey ||
      event.shiftKey ||
      event.altKey ||
      event.button !== 0
    )
      return;
    event.preventDefault();
    go(event.currentTarget.href);
  }

  function navigate(next: View) {
    go(portalPaths[next]);
  }

  function compose(start: WorkspaceStart) {
    if (start.type === "revision") {
      const kind = start.post.kind;
      const category =
        workspaceTypes.find((item) => item.id === kind)?.id ?? "general";
      go(`${workspacePath(category, "published")}?edit=${start.post.id}`);
    } else if (start.type === "targeted") {
      go(
        `${workspacePath(start.kind, "drafts")}?compose=targeted&audience=${encodeURIComponent(start.audience)}`,
      );
    }
  }

  const pending = inbox.filter((p) => p.acknowledgement && !p.acknowledged);
  const can = (permission: string) =>
    session?.areas.some(
      (a) =>
        a.permissions.includes(permission) ||
        (permission.startsWith("content.") &&
          contentAllowed(a, permission.split(".")[1])),
    ) ?? false;
  const canManagePublishing =
    !!session?.areas.some((a) =>
      ["write", "review", "approve", "publish"].some((action) =>
        contentAllowed(a, action),
      ),
    ) ||
    can("form.manage") ||
    !!session?.can_manage_announcement_topics;
  const policyCategories = (session?.announcement_topics ?? []).filter(
    (topic) => topic.usage !== "announcements",
  );
  const policyCategoryId = view === "policy" ? params.get("category") : null;
  const policyCategory = policyCategories.find(
    (topic) => topic.id === policyCategoryId,
  );
  const feedPosts =
    view === "inbox"
      ? inbox
      : view === "general"
        ? announcements
        : posts.filter(
            (post) =>
              post.kind === view &&
              (!policyCategoryId ||
                (policyCategory &&
                  post.topics.some((topic) => topic.id === policyCategory.id))),
          );
  const filtered = filterUpdates(feedPosts, params, view, readingTree);
  const groupByPostedDay =
    view === "general" &&
    !["oldest", "title"].includes(params.get("sort") ?? "");
  const extraTitles: Partial<Record<View, string>> = {
    workspace: "Publishing workspace",
    builder: "Form studio",
    access: "Permissions",
    roster: "Academic administration",
    preferences: "Notification preferences",
    reports: "Reports & controls",
    inbox: "Your inbox",
  };
  const canReport =
    session?.areas.some((a) =>
      a.permissions.some(
        (p) =>
          p === "content.reports" ||
          /^content\.\w+\.reports$/.test(p) ||
          [
            "poll.participation",
            "notification.retry",
            "notification.rules.manage",
            "overwrites.manage",
          ].includes(p),
      ),
    ) ?? false;
  const pageTitle = detail
    ? detail.kind === "timetable"
      ? "Class card"
      : "Announcement"
    : (navigation.find((n) => n.id === view)?.label ??
      extraTitles[view] ??
      "Campus");
  const privateView = [
    "timetable",
    "forms",
    "polls",
    "inbox",
    "workspace",
    "builder",
    "access",
    "roster",
    "preferences",
    "reports",
    "meetings",
  ].includes(view);
  return (
    <div className="app-shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside
        id="campus-navigation"
        ref={sidebar}
        aria-label="Campus navigation"
        onKeyDown={(event) => {
          if (mobile && event.key === "Escape") closeMenu();
        }}
        onBlur={(event) => {
          if (
            mobile &&
            event.relatedTarget &&
            !event.currentTarget.contains(event.relatedTarget) &&
            event.relatedTarget !== menuButton.current
          )
            setMobile(false);
        }}
        className={`sidebar ${mobile ? "mobile-open" : ""}`}
      >
        <a
          className="brand"
          href="/"
          aria-label="Newton School of Technology home"
        >
          <Image
            className="brand-mark"
            src="/newton-school-mark.svg"
            width={32}
            height={42}
            alt=""
          />
          <span>
            Newton School
            <br />
            of Technology
          </span>
        </a>
        <div className="nav-label">YOUR CAMPUS</div>
        <nav>
          {navigation.map((n) => (
            <a
              key={n.id}
              aria-current={view === n.id && !detail ? "page" : undefined}
              className={`nav-item ${view === n.id && !detail ? "active" : ""}`}
              href={portalPaths[n.id]}
              onClick={followNavigation}
            >
              <n.icon size={19} />
              <span>{n.label}</span>
              {n.id === "policy" && pending.length > 0 && (
                <span className="nav-count">{pending.length}</span>
              )}
            </a>
          ))}
        </nav>
        {session?.user && (
          <>
            <div className="nav-label">PERSONAL</div>
            <a
              aria-current={view === "inbox" && !detail ? "page" : undefined}
              className={`nav-item ${view === "inbox" ? "active" : ""}`}
              href={portalPaths.inbox}
              onClick={followNavigation}
            >
              <Inbox size={19} />
              <span>Your inbox</span>
              {pending.length > 0 && (
                <span className="nav-count">{pending.length}</span>
              )}
            </a>
            <a
              className="nav-item"
              aria-current={
                view === "preferences" && !detail ? "page" : undefined
              }
              href={portalPaths.preferences}
              onClick={followNavigation}
            >
              <Settings2 size={19} />
              Preferences
            </a>
          </>
        )}
        {(canManagePublishing ||
          canReport ||
          can("roles.manage") ||
          can("academic.manage") ||
          can("accounts.provision") ||
          can("accounts.recover") ||
          can("roster.manage") ||
          can("documents.import")) && (
          <>
            <div className="nav-label">MANAGE</div>
            {canManagePublishing && (
              <>
                <a
                  aria-current={
                    view === "workspace" && !detail ? "page" : undefined
                  }
                  className={`nav-item ${view === "workspace" ? "active" : ""}`}
                  href={portalPaths.workspace}
                  onClick={followNavigation}
                >
                  <FileText size={19} />
                  Workspace
                </a>
              </>
            )}
            {canReport && (
              <a
                className="nav-item"
                aria-current={
                  view === "reports" && !detail ? "page" : undefined
                }
                href={portalPaths.reports}
                onClick={followNavigation}
              >
                <BarChart3 size={19} />
                Reports & controls
              </a>
            )}
            {(can("roles.manage") ||
              can("roles.assign") ||
              can("audit.read")) && (
              <a
                className="nav-item"
                aria-current={view === "access" && !detail ? "page" : undefined}
                href={portalPaths.access}
                onClick={followNavigation}
              >
                <ShieldCheck size={19} />
                Permissions
              </a>
            )}
            {(can("roster.manage") ||
              can("academic.manage") ||
              can("accounts.provision") ||
              can("accounts.recover") ||
              can("documents.import")) && (
              <a
                className="nav-item"
                aria-current={view === "roster" && !detail ? "page" : undefined}
                href={portalPaths.roster}
                onClick={followNavigation}
              >
                <Users size={19} />
                Academic administration
              </a>
            )}
          </>
        )}
        <div className="sidebar-bottom">
          {session?.user ? (
            <div className="account">
              <span className="avatar">{session.user.name.charAt(0)}</span>
              <div>
                <strong>{session.user.name}</strong>
                <small>{session.user.username}</small>
              </div>
              <button
                title="Sign out"
                aria-label="Sign out"
                onClick={async () => {
                  await api("logout", okSchema, {});
                  await refresh();
                  navigate("overview");
                }}
              >
                <LogOut size={17} />
              </button>
            </div>
          ) : (
            <button
              className="button sign-in"
              onClick={() => setLoginOpen(true)}
            >
              <LogIn size={17} />
              Sign in to your account
            </button>
          )}
        </div>
      </aside>
      <div className="main-shell">
        <header className="topbar">
          <div className="breadcrumb">
            <button
              className="mobile-menu"
              ref={menuButton}
              aria-label="Toggle navigation"
              aria-expanded={mobile}
              aria-controls="campus-navigation"
              onClick={() => (mobile ? closeMenu() : setMobile(true))}
              onKeyDown={(event) => {
                if (mobile && event.key === "Escape") closeMenu();
              }}
            >
              <Menu size={22} />
            </button>
            <span>Campus</span>
            <ChevronRight size={14} />
            <strong>{pageTitle}</strong>
          </div>
          <div className="topbar-actions">
            <span className="public-badge">
              {(detail ? detail.kind === "timetable" : privateView)
                ? "Private workspace"
                : "Public reading"}
            </span>
            <button
              className="icon-button"
              aria-label="Open your inbox"
              onClick={() =>
                session?.user ? navigate("inbox") : setLoginOpen(true)
              }
            >
              <Bell size={20} />
              {pending.length > 0 && <i />}
            </button>
            {session?.user ? (
              <span className="avatar small-avatar">
                {session.user.name.charAt(0)}
              </span>
            ) : (
              <button
                className="button compact"
                onClick={() => setLoginOpen(true)}
              >
                Sign in
              </button>
            )}
          </div>
        </header>
        <main id="main" ref={main} tabIndex={-1}>
          {offline && (
            <div role="status" className="notice policy-offline-status">
              <span>
                You’re offline. Open a saved copy to check when it was last
                verified.
              </span>
              <a
                href={
                  detail?.kind === "policy"
                    ? `/offline-policies.html?post=${detail.id}`
                    : "/offline-policies.html"
                }
              >
                {detail?.kind === "policy"
                  ? "Open saved copy"
                  : "Saved policies"}
              </a>
            </div>
          )}
          {error && (
            <div role="alert" className="error alert">
              <span>
                {error}
                {!offline && error.startsWith("Could not reach the portal") && (
                  <>
                    {" "}
                    <a href="/offline-policies.html">Saved policies</a>
                  </>
                )}
              </span>
              <button aria-label="Dismiss error" onClick={() => setError("")}>
                <X size={16} />
              </button>
            </div>
          )}
          {loading || (postId && reading?.key !== readingKey) ? (
            <div className="loading">
              <span className="spinner" />
              Opening your campus…
            </div>
          ) : detail ? (
            <PostDetail
              post={detail}
              session={session}
              offline={offline}
              edit={
                !detail.historical &&
                session?.areas.some(
                  (a) =>
                    a.id === detail.area_id &&
                    (detail.kind !== "timetable" || a.batch_id !== null) &&
                    contentAllowed(a, "write", detail.kind),
                )
                  ? () => compose({ type: "revision", post: detail })
                  : undefined
              }
              login={() => setLoginOpen(true)}
              back={() => {
                setError("");
                const url = new URL(window.location.href);
                if (view === "overview") {
                  const section =
                    detail.kind === "exam" ||
                    detail.kind === "policy" ||
                    detail.kind === "subject" ||
                    detail.kind === "timetable"
                      ? detail.kind
                      : "general";
                  url.pathname = portalPaths[section];
                }
                url.searchParams.delete("post");
                url.searchParams.delete("revision");
                url.searchParams.delete("source");
                returnToPortalList(url);
              }}
              history={(revision) => openPost(detail.id, revision)}
              changed={async () => {
                await refresh();
                await readPost(detail.id, revisionId, sourceNotice);
              }}
            />
          ) : privateView && !session?.user ? (
            <div className="sign-in-state panel">
              <span className="large-icon">
                <LogIn />
              </span>
              <h1>
                {view === "timetable"
                  ? "Your class card"
                  : "Make it your campus."}
              </h1>
              <p>
                {view === "timetable"
                  ? "Sign in to see the timetable for your batch."
                  : "Sign in to respond to forms, vote in polls, and keep track of your notifications."}
              </p>
              <button
                className="button primary"
                onClick={() => setLoginOpen(true)}
              >
                Sign in
              </button>
            </div>
          ) : (
            <>
              {view === "overview" ? (
                <>
                  <div className="page-heading">
                    <div>
                      <h1>
                        {session?.user
                          ? `Welcome back, ${session.user.name.split(" ")[0]}.`
                          : "Campus overview"}
                      </h1>
                    </div>
                    <span className="date-chip">
                      <CalendarDays size={16} />
                      {new Date().toLocaleDateString("en-IN", {
                        weekday: "short",
                        day: "numeric",
                        month: "short",
                      })}
                    </span>
                  </div>
                  <div className="quick-grid">
                    <button
                      className="quick-card"
                      onClick={() => navigate("general")}
                    >
                      <span className="quick-icon">
                        <Megaphone aria-hidden="true" />
                      </span>
                      <div>
                        <strong>Announcements</strong>
                        <small>Read the college noticeboard</small>
                      </div>
                      <ChevronRight size={18} aria-hidden="true" />
                    </button>
                    <button
                      className="quick-card"
                      onClick={() => navigate("timetable")}
                    >
                      <span className="quick-icon schedule">
                        <CalendarDays />
                      </span>
                      <div>
                        <strong>Your class card</strong>
                        <small>Find your weekly schedule</small>
                      </div>
                      <ChevronRight size={18} />
                    </button>
                    <button
                      className="quick-card"
                      onClick={() =>
                        navigate(pending.length ? "inbox" : "policy")
                      }
                    >
                      <span className="quick-icon policies">
                        <ShieldCheck />
                      </span>
                      <div>
                        <strong>
                          {pending.length
                            ? `${pending.length} acknowledgement${pending.length > 1 ? "s" : ""} pending`
                            : "College policies"}
                        </strong>
                        <small>
                          {pending.length
                            ? "Open your inbox"
                            : "Browse current policies"}
                        </small>
                      </div>
                      <ChevronRight size={18} />
                    </button>
                    <button
                      className="quick-card"
                      onClick={() => navigate("forms")}
                    >
                      <span className="quick-icon forms">
                        <FileText />
                      </span>
                      <div>
                        <strong>Forms & responses</strong>
                        <small>
                          {session?.user
                            ? `${forms.filter((f) => !f.submitted).length} open requests`
                            : "Sign in to view requests"}
                        </small>
                      </div>
                      <ChevronRight size={18} />
                    </button>
                  </div>
                </>
              ) : ["general", "subject", "exam", "policy", "inbox"].includes(
                  view,
                ) ? (
                <div className="page-heading">
                  <div>
                    <h1>{pageTitle}</h1>
                    <p>
                      {view === "policy"
                        ? "Browse college policies and their publication history."
                        : view === "inbox"
                          ? "Notifications addressed to you, with your acknowledgements."
                          : "Search published updates or filter by audience."}
                    </p>
                  </div>
                  {view === "policy" && <SavePolicyLibrary offline={offline} />}
                </div>
              ) : null}
              {view === "policy" &&
                (policyCategoryId ? (
                  <a
                    className="text-button policy-category-back"
                    href="/policies"
                    onClick={followNavigation}
                  >
                    <ArrowLeft size={17} aria-hidden="true" /> Back to policy
                    categories
                  </a>
                ) : (
                  <PolicyCategories
                    categories={policyCategories}
                    onNavigate={followNavigation}
                  />
                ))}
              {["general", "subject", "exam", "policy", "inbox"].includes(
                view,
              ) && (
                <section aria-labelledby="updates-heading">
                  <div className="section-heading">
                    <div>
                      <h2 id="updates-heading">
                        {view === "inbox"
                          ? "Your notifications"
                          : view === "policy"
                            ? (policyCategory?.label ??
                              (policyCategoryId
                                ? "Category unavailable"
                                : "All policies"))
                            : view === "exam"
                              ? "Exam notices"
                              : "Browse updates"}
                      </h2>
                      {view === "policy" && (
                        <p className="muted small">Current versions</p>
                      )}
                    </div>
                    <span className="count-label">
                      {filtered.length}{" "}
                      {view === "policy"
                        ? filtered.length === 1
                          ? "policy"
                          : "policies"
                        : filtered.length === 1
                          ? "update"
                          : "updates"}
                    </span>
                  </div>
                  {(!policyCategoryId || feedPosts.length > 0) && (
                    <UpdateFilters
                      key={view}
                      posts={feedPosts}
                      tree={readingTree}
                      params={params}
                      kind={view}
                    />
                  )}
                  <div className="feed-list">
                    {filtered.map((post, index) => {
                      const postedDay = dateLabel(
                        post.published_at ?? post.effective_at,
                      );
                      const previous = filtered[index - 1];
                      const newDay =
                        groupByPostedDay &&
                        (!previous ||
                          postedDay !==
                            dateLabel(
                              previous.published_at ?? previous.effective_at,
                            ));
                      const collegeWide =
                        post.audience_keys.includes("college");
                      return (
                        <Fragment key={post.revision_id}>
                          {newDay && (
                            <h3 className="notice-day">{postedDay}</h3>
                          )}
                          {view === "general" ? (
                            <AnnouncementRow
                              post={post}
                              collegeWide={collegeWide}
                              highlighted={post.revision_id === focusNotice}
                              showDate={!groupByPostedDay}
                              open={() =>
                                openPost(
                                  post.id,
                                  post.announcement_notice
                                    ? post.revision_id
                                    : undefined,
                                  post.announcement_notice,
                                )
                              }
                            />
                          ) : (
                            <PostCard
                              post={post}
                              collegeWide={collegeWide}
                              open={() => openPost(post.id)}
                            />
                          )}
                        </Fragment>
                      );
                    })}
                    {filtered.length === 0 &&
                      (view !== "inbox" || inbox.length > 0) && (
                        <div className="empty">
                          <Search size={28} />
                          {policyCategoryId && !feedPosts.length ? (
                            <h3>
                              {policyCategory
                                ? `No policies in ${policyCategory.label} yet`
                                : "This policy category is unavailable"}
                            </h3>
                          ) : (
                            <>
                              <h3>
                                {view === "policy"
                                  ? "No policies found"
                                  : "No updates found"}
                              </h3>
                              <p>
                                Change the search or clear a filter to see more
                                updates.
                              </p>
                            </>
                          )}
                        </div>
                      )}
                    {view === "inbox" && !inbox.length && (
                      <div className="empty">
                        <Inbox />
                        <h3>You’re all caught up</h3>
                        <p>Your next notifications will appear here.</p>
                      </div>
                    )}
                  </div>
                </section>
              )}
              {view === "timetable" &&
                session?.user?.category === "management" && (
                  <StaffClassCards
                    areas={session.areas}
                    navigate={followNavigation}
                    card={(post) => (
                      <PostCard
                        key={post.id}
                        post={post}
                        open={() => void openPost(post.id)}
                      />
                    )}
                  />
                )}
              {view === "timetable" &&
                session?.user?.category === "student" && (
                  <section aria-labelledby="class-card-heading">
                    <div className="page-heading">
                      <div>
                        <h1 id="class-card-heading">Your class card</h1>
                        <p>Published timetables for your current batch.</p>
                      </div>
                    </div>
                    <MySchedule />
                    {classCards.kind === "loading" ? (
                      <p role="status">Loading your class card…</p>
                    ) : classCards.kind === "error" ? (
                      <LoadError
                        message={classCards.message}
                        retry={() => setClassCardRetry((count) => count + 1)}
                      />
                    ) : classCards.posts.length ? (
                      <div className="feed-list">
                        {classCards.posts.map((post) => (
                          <PostCard
                            key={post.id}
                            post={post}
                            open={() => void openPost(post.id)}
                          />
                        ))}
                      </div>
                    ) : (
                      <p className="empty">
                        No class card has been published for your current batch.
                      </p>
                    )}
                  </section>
                )}
              {view === "forms" &&
                (activeForm ? (
                  <>
                    <button
                      className="text-button back"
                      onClick={() => returnToPortalList("/forms")}
                    >
                      Back to forms
                    </button>
                    <ResponseForm
                      key={activeForm.version_id}
                      form={activeForm}
                      done={() => void refresh()}
                    />
                  </>
                ) : (
                  <>
                    {formVersion && (
                      <p className="notice">
                        This form version is no longer available to you.
                      </p>
                    )}
                    <SectionTitle
                      label="FORMS & RESPONSES"
                      title="A simpler way to respond."
                      description="Complete requests from your college and keep your receipts."
                    />
                    {can("form.manage") && (
                      <button
                        className="button primary new-button"
                        onClick={() => navigate("builder")}
                      >
                        <Plus size={17} />
                        Create a form
                      </button>
                    )}
                    <div className="content-grid">
                      {forms.map((f) => (
                        <button
                          className="panel response-card"
                          key={f.version_id}
                          onClick={() =>
                            updatePortalLocation(
                              `/forms?version=${f.version_id}`,
                              false,
                              1,
                            )
                          }
                        >
                          <span className="quick-icon schedule">
                            <FileText />
                          </span>
                          <span
                            className={`badge ${f.submitted ? "green" : "purple"}`}
                          >
                            {f.submitted ? "Responded" : "Open form"}
                          </span>
                          <h3>{f.title}</h3>
                          <p>{f.audience}</p>
                          <div className="card-bottom">
                            <span>Closes {dateLabel(f.deadline)}</span>
                            <ChevronRight size={17} />
                          </div>
                        </button>
                      ))}
                    </div>
                    {!forms.length && (
                      <div className="empty">
                        <FileText />
                        <h3>No forms for you right now</h3>
                      </div>
                    )}
                  </>
                ))}
              {view === "polls" && (
                <>
                  <SectionTitle
                    label="HAVE YOUR SAY"
                    title="Small questions. Useful answers."
                    description="Your college is listening. Each poll tells you how your answer is recorded."
                  />
                  {can("poll.manage") && (
                    <PollCreator
                      session={session}
                      created={() => void refresh()}
                    />
                  )}
                  <div className="poll-grid">
                    {polls.map((p) => (
                      <PollCard
                        key={p.id}
                        poll={p}
                        changed={() => void refresh()}
                      />
                    ))}
                  </div>
                </>
              )}
              {view === "workspace" && session && (
                <Workspace
                  session={session}
                  changed={() => void refresh()}
                  build={(form) =>
                    go(
                      form
                        ? `/form-studio?version=${form.version_id}`
                        : "/form-studio",
                    )
                  }
                />
              )}
              {view === "builder" && session && (
                <RoutedFormStudio
                  key={`${userId}:${formVersion ?? "new"}`}
                  session={session}
                  version={formVersion}
                  back={() => go(workspacePath("forms", "drafts"))}
                  saved={(version) => {
                    go(
                      `${workspacePath("forms", "drafts")}?draft=${version}`,
                      true,
                    );
                    void refresh();
                  }}
                />
              )}
              {view === "access" && session && <RolesManager />}
              {view === "roster" && session && (
                <AcademicAdmin
                  session={session}
                  changed={refresh}
                  compose={compose}
                />
              )}
              {view === "preferences" && session && (
                <Preferences
                  session={session}
                  changePassword={() => setPasswordOpen(true)}
                />
              )}
              {view === "reports" && session && (
                <Reports session={session} changed={refresh} />
              )}
              {view === "meetings" && session && <Meetings session={session} />}
            </>
          )}
        </main>
        <footer className="main-footer">
          <span>Campus · Academic notifications</span>
        </footer>
      </div>
      {loginOpen && (
        <LoginDialog
          googleEnabled={session?.google_signin ?? false}
          forgot={() => {
            setLoginOpen(false);
            setRecovery({ kind: "request" });
          }}
          close={() => setLoginOpen(false)}
          loggedIn={async () => {
            await refresh();
            setLoginOpen(false);
            requestAnimationFrame(() => {
              if (document.activeElement === document.body)
                main.current?.focus();
            });
          }}
        />
      )}
      {recovery && (
        <RecoveryDialog
          key={recovery.kind}
          mode={recovery}
          requestNew={() => setRecovery({ kind: "request" })}
          close={() => setRecovery(null)}
          signIn={async () => {
            await refresh();
            setRecovery(null);
            setLoginOpen(true);
          }}
        />
      )}
      {!recovery && (passwordOpen || mustChangePassword) && (
        <PasswordDialog
          required={mustChangePassword}
          close={() => setPasswordOpen(false)}
          changed={async () => {
            await refresh();
            setPasswordOpen(false);
          }}
          signOut={async () => {
            await api("logout", okSchema, {});
            await refresh();
            setPasswordOpen(false);
            navigate("overview");
          }}
        />
      )}
    </div>
  );
}
function RoutedFormStudio({
  session,
  version,
  back,
  saved,
}: {
  session: Session;
  version: number | null;
  back: () => void;
  saved: (version: number) => void;
}) {
  const [form, setForm] = useState<PortalForm>();
  const [message, setMessage] = useState("");
  const canManage = session.areas.some((area) =>
    area.permissions.includes("form.manage"),
  );

  useEffect(() => {
    if (!version || !canManage) return;
    let active = true;
    void api("workspace", workspaceSchema).then(
      ({ forms }) => {
        if (!active) return;
        const selected = forms.find((item) => item.version_id === version);
        if (selected) setForm(selected);
        else setMessage("This form version is unavailable.");
      },
      () => {
        if (active) setMessage("Could not load this form version.");
      },
    );
    return () => {
      active = false;
    };
  }, [version, canManage]);

  return (
    <>
      <button className="button" onClick={back}>
        Back to Forms workspace
      </button>
      {!canManage || message ? (
        <p className="notice" role="status">
          {message || "You need permission to manage forms."}
        </p>
      ) : version && !form ? (
        <p role="status">Loading form version…</p>
      ) : (
        <FormBuilder initial={form} session={session} saved={saved} />
      )}
    </>
  );
}

function SectionTitle({
  label,
  title,
  description,
}: {
  label: string;
  title: string;
  description: string;
}) {
  return (
    <div className="page-heading">
      <div>
        <div className="eyebrow">{label}</div>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
    </div>
  );
}
function AnnouncementRow({
  post,
  collegeWide,
  highlighted,
  showDate,
  open,
}: {
  post: Post;
  collegeWide?: boolean;
  highlighted: boolean;
  showDate: boolean;
  open: () => void;
}) {
  const posted = post.published_at ?? post.effective_at;
  const source = post.announcement_notice
    ? `&revision=${post.revision_id}&source=notice`
    : "";
  return (
    <article
      id={`notice-${post.revision_id}`}
      className={`post-card announcement-row${highlighted ? " highlighted" : ""}`}
    >
      <div className="post-content announcement-content">
        <div className="announcement-copy">
          {post.mandatory && (
            <p className="announcement-required">Required notification</p>
          )}
          <div className="announcement-row-heading">
            <a
              className="post-title"
              href={`/announcements?post=${post.id}${source}`}
              onClick={(event) => {
                if (
                  event.ctrlKey ||
                  event.metaKey ||
                  event.shiftKey ||
                  event.altKey
                )
                  return;
                event.preventDefault();
                open();
              }}
            >
              {post.title}
            </a>
            {showDate && <time dateTime={posted}>{dateLabel(posted)}</time>}
          </div>
          <div className="post-foot announcement-byline">
            <span>{post.author}</span>
            {!collegeWide && <span>{post.audience}</span>}
            {post.acknowledgement && (
              <span className={post.acknowledged ? "ack-done" : "ack-pending"}>
                {post.acknowledged
                  ? "Acknowledged"
                  : "Acknowledgement requested"}
              </span>
            )}
          </div>
          {(post.announcement_notice ||
            post.reminder_of ||
            post.topics.length > 0) && (
            <div className="announcement-tags">
              {post.announcement_notice && (
                <span className={`badge ${post.kind}`}>
                  {kindLabel[post.kind]}
                </span>
              )}
              {post.reminder_of && <span className="badge">Reminder</span>}
              {post.topics.map((topic) => (
                <span className="badge" key={topic.id}>
                  {topic.label}
                </span>
              ))}
            </div>
          )}
          <p className="announcement-summary">{post.summary}</p>
        </div>
        {(post.deadline || post.announcement_notice) && (
          <div className="announcement-dates">
            {post.announcement_notice && (
              <span>Effective {dateLabel(post.effective_at)}</span>
            )}
            {post.deadline && (
              <span className="announcement-deadline">
                <span>Deadline</span>
                <time dateTime={post.deadline}>
                  {deadlineLabel(post.deadline)}
                </time>
              </span>
            )}
          </div>
        )}
        {(post.action_url || post.reminder_of) && (
          <div className="announcement-actions">
            {post.action_url && (
              <a href={post.action_url}>{post.action_label}</a>
            )}
            {post.reminder_of && (
              <a href={`/announcements?post=${post.reminder_of}`}>
                Original announcement
              </a>
            )}
          </div>
        )}
      </div>
    </article>
  );
}

function deadlineLabel(value: string) {
  return new Intl.DateTimeFormat("en-IN", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function PostCard({
  post,
  collegeWide = false,
  open,
}: {
  post: Post;
  collegeWide?: boolean;
  open: () => void;
}) {
  const announcement = post.kind === "general";
  const Icon =
    post.kind === "policy"
      ? ShieldCheck
      : post.kind === "exam"
        ? GraduationCap
        : post.kind === "subject"
          ? BookOpen
          : CalendarDays;
  const date = (
    <time dateTime={post.effective_at}>{dateLabel(post.effective_at)}</time>
  );
  const title = (
    <a
      className="post-title"
      href={`/?post=${post.id}`}
      onClick={(event) => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)
          return;
        event.preventDefault();
        open();
      }}
    >
      {post.title}
    </a>
  );
  const labels = (
    <>
      {post.topics.map((topic) => (
        <span className="badge" key={topic.id}>
          {topic.label}
        </span>
      ))}
      {post.mandatory && (
        <span className="mandatory-label">Required notification</span>
      )}
    </>
  );
  const showAudience = !announcement || !collegeWide;

  return (
    <article
      className={announcement ? "post-card announcement-row" : "post-card"}
    >
      {!announcement && (
        <div className={`post-symbol ${post.kind}`}>
          <Icon size={21} aria-hidden="true" />
        </div>
      )}
      <div className="post-content">
        {announcement ? (
          <div className="announcement-row-heading">
            {title}
            {date}
          </div>
        ) : (
          <>
            <div className="post-meta">
              <span className={`badge ${post.kind}`}>
                {kindLabel[post.kind]}
              </span>
              {labels}
              {date}
            </div>
            {title}
          </>
        )}
        <p>
          {post.body.slice(0, 150)}
          {post.body.length > 150 ? "…" : ""}
        </p>
        {(showAudience ||
          post.acknowledgement ||
          (announcement && (post.topics.length > 0 || post.mandatory))) && (
          <div className="post-foot">
            {announcement && labels}
            {showAudience && (
              <span>
                {!announcement && <Users size={13} aria-hidden="true" />}
                {post.audience}
              </span>
            )}
            {post.acknowledgement && (
              <span className={post.acknowledged ? "ack-done" : "ack-pending"}>
                {post.acknowledged ? (
                  <Check size={13} aria-hidden="true" />
                ) : (
                  <ShieldCheck size={13} aria-hidden="true" />
                )}
                {post.acknowledged
                  ? "Acknowledged"
                  : "Acknowledgement requested"}
              </span>
            )}
          </div>
        )}
      </div>
      {!announcement && (
        <ChevronRight className="post-open" size={20} aria-hidden="true" />
      )}
    </article>
  );
}
function PostDetail({
  post,
  session,
  offline,
  login,
  back,
  history,
  changed,
  edit,
}: {
  edit?: () => void;
  post: Detail;
  session: Session | null;
  offline: boolean;
  login: () => void;
  back: () => void;
  history: (id: number) => void;
  changed: () => Promise<void>;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  return (
    <div className="detail-container">
      <div className="detail-toolbar">
        <button type="button" className="text-button" onClick={back}>
          <ArrowLeft size={17} aria-hidden="true" />
          Back to updates
        </button>
        <button
          type="button"
          className="text-button detail-history-toggle"
          aria-expanded={showHistory}
          aria-controls="post-version-history"
          onClick={() => setShowHistory((visible) => !visible)}
        >
          <History size={17} aria-hidden="true" />
          {showHistory ? "Hide" : "View"} version history ({post.history.length}
          )
        </button>
      </div>
      <div
        id="post-version-history"
        className="history-list"
        hidden={!showHistory}
      >
        {showHistory &&
          post.history.map((version) => (
            <button
              type="button"
              key={version.id}
              onClick={() => history(version.id)}
            >
              <span className="history-dot" />
              <div>
                <strong>
                  Version {version.number}
                  {version.id === post.current_revision ? " · Current" : ""}
                </strong>
                <p>{version.summary}</p>
                <small>
                  {dateLabel(version.effective_at)} · {version.author}
                </small>
              </div>
              <ChevronRight size={17} aria-hidden="true" />
            </button>
          ))}
      </div>
      {edit && (
        <button type="button" className="button version-edit" onClick={edit}>
          <Plus size={16} />
          Create new version
        </button>
      )}
      {post.upcoming && (
        <div className="historical-warning" role="status">
          <CalendarDays aria-hidden="true" />
          <div>
            <strong>Effective {dateLabel(post.effective_at)}</strong>
            <p>
              This version has been published and takes effect on that date.
            </p>
            {post.current_revision && (
              <a href={`/?post=${post.id}`}>Read the current version</a>
            )}
          </div>
        </div>
      )}
      {post.historical && !post.upcoming && (
        <div className="historical-warning" role="alert">
          <History />
          <div>
            <strong>You’re reading a previous version.</strong>
            <p>
              {post.kind === "timetable"
                ? "This class card has been superseded. Check the current timetable."
                : "Check the current version before acting on these details."}
            </p>
            <a href={`/?post=${post.id}`}>
              {post.kind === "timetable"
                ? "Open the current class card"
                : "Open the current version"}
            </a>
          </div>
        </div>
      )}
      <article className="detail-panel">
        <div className="post-meta">
          <span className={`badge ${post.kind}`}>{kindLabel[post.kind]}</span>
          {post.topics.map((topic) => (
            <span className="badge" key={topic.id}>
              {topic.label}
            </span>
          ))}
          <span>Version {post.number}</span>
          {post.mandatory && (
            <span className="mandatory-label">Required notification</span>
          )}
        </div>
        <h1>{post.title}</h1>
        <p className="detail-byline">
          {post.author} · Effective {dateLabel(post.effective_at)} ·{" "}
          {post.audience}
        </p>
        {post.deadline && (
          <p className="detail-byline">
            Deadline {deadlineLabel(post.deadline)}
          </p>
        )}
        {post.personal.length > 0 && (
          <div className="notice" role="note" aria-label="Just for you">
            {post.personal.map((line) => (
              <p key={line}>{line}</p>
            ))}
          </div>
        )}
        <PostBody text={post.body} />
        {post.action_url && (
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
          >
            <ExternalLink size={17} />
            {link}
          </a>
        ))}
        {!post.upcoming &&
          post.attachments
            .filter(
              (a) =>
                a.scan === "clean" ||
                (post.kind === "general" && a.scan === "bypassed"),
            )
            .map((file) => (
              <div className="attachment-block" key={file.id}>
                {file.scan === "bypassed" && (
                  <p className="mandatory-label">Malware scan skipped</p>
                )}
                {file.mime.startsWith("image/") ? (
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
                >
                  <FileText size={18} />
                  {file.filename}
                  <ExternalLink size={14} />
                </a>
              </div>
            ))}
        {post.acknowledgement && !post.historical && (
          <div
            className={`acknowledgement-box ${post.acknowledged ? "acknowledged" : ""}`}
          >
            <ShieldCheck />
            <div>
              <strong>
                {post.acknowledged
                  ? "Your acknowledgement is recorded."
                  : "Please acknowledge this policy."}
              </strong>
              <p>
                {post.acknowledged
                  ? `Recorded for version ${post.number}.`
                  : "Confirm that you have received and reviewed this version. This does not prove understanding."}
              </p>
              {!post.acknowledged && (
                <button
                  disabled={
                    busy || offline || (!!session?.user && !post.eligible)
                  }
                  className="button primary"
                  onClick={async () => {
                    if (!session?.user) {
                      login();
                      return;
                    }
                    setBusy(true);
                    try {
                      await api(
                        `revisions/${post.revision_id}/acknowledge`,
                        okSchema,
                        {},
                      );
                      await changed();
                    } catch (e) {
                      setError(
                        e instanceof Error
                          ? e.message
                          : "Acknowledgement failed.",
                      );
                    } finally {
                      setBusy(false);
                    }
                  }}
                >
                  {busy
                    ? "Recording…"
                    : offline
                      ? "Reconnect to acknowledge"
                      : !session?.user
                        ? "Sign in to acknowledge"
                        : post.eligible
                          ? "Acknowledge version " + post.number
                          : "Outside this publication’s audience"}
                </button>
              )}
            </div>
          </div>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </article>
    </div>
  );
}
function LoginDialog({
  googleEnabled,
  forgot,
  close,
  loggedIn,
}: {
  googleEnabled: boolean;
  forgot: () => void;
  close: () => void;
  loggedIn: () => Promise<void>;
}) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Dialog
      heading="login-heading"
      onDismiss={busy ? undefined : close}
      dismissOnBackdrop
    >
      <button
        className="modal-close"
        aria-label="Close sign in"
        disabled={busy}
        onClick={close}
      >
        <X size={20} />
      </button>
      <Image
        className="brand-mark"
        src="/newton-school-mark.svg"
        width={32}
        height={42}
        alt="Newton School of Technology"
      />
      <h2 id="login-heading">Welcome to your campus.</h2>
      <p className="muted">
        Students use their college Google account. Management users can use
        Google or their permitted management credentials.
      </p>
      <button
        className="button primary full-width"
        disabled={busy || !googleEnabled}
        onClick={async () => {
          setBusy(true);
          setError("");
          try {
            await loadSession();
            const result = await api(
              "student-google/start",
              z.object({ url: z.url() }),
              {},
            );
            window.location.assign(result.url);
          } catch (err) {
            setError(
              err instanceof Error
                ? err.message
                : "Google sign-in is unavailable.",
            );
            setBusy(false);
          }
        }}
      >
        Sign in with Google
      </button>
      {!googleEnabled && (
        <p className="fine-print">
          Student Google sign-in is unavailable on this installation.
        </p>
      )}
      <form
        aria-label="Management sign-in"
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          try {
            await loadSession();
            await api("login", okSchema, { username, password });
            await loggedIn();
          } catch (e) {
            setError(e instanceof Error ? e.message : "Sign in failed.");
          } finally {
            setBusy(false);
          }
        }}
      >
        <label className="field">
          Management username
          <input
            data-initial-focus=""
            autoComplete="username"
            required
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label className="field">
          Password
          <input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <button disabled={busy} className="button primary full-width">
          {busy ? "Signing in…" : "Sign in as management"}
        </button>
      </form>
      <button className="text-button" onClick={forgot}>
        Forgot password?
      </button>
      <p className="fine-print">
        Accounts are provisioned by your college. Public announcements are
        available without signing in.
      </p>
    </Dialog>
  );
}
function PollCard({ poll, changed }: { poll: Poll; changed: () => void }) {
  const [choice, setChoice] = useState<number | null>(null);
  const [message, setMessage] = useState("");
  const [results, setResults] = useState<{
    total: number;
    suppressed: boolean;
    counts: number[];
  } | null>(null);
  return (
    <article className="panel poll-card">
      <div className="post-meta">
        <span
          className={`badge ${poll.mode === "anonymous" ? "purple" : "green"}`}
        >
          {poll.mode === "anonymous"
            ? "Anonymous answers"
            : "Identified answers"}
        </span>
        <span>{dateLabel(poll.deadline)}</span>
      </div>
      <h3>{poll.title}</h3>
      <p className="muted small">
        {poll.mode === "anonymous"
          ? "Staff can see who participated, but answers are stored separately. Small-group results are withheld."
          : "Your identity and selected answer are recorded."}
      </p>
      {poll.options.map((option, i) => (
        <label
          className={`poll-option ${choice === i ? "chosen" : ""}`}
          key={option}
        >
          <input
            type="radio"
            name={`poll-${poll.id}`}
            checked={choice === i}
            disabled={poll.voted}
            onChange={() => setChoice(i)}
          />
          <span>{option}</span>
          {results && !results.suppressed && <b>{results.counts[i] ?? 0}</b>}
        </label>
      ))}
      <div className="poll-footer">
        <button
          className="button primary"
          disabled={poll.voted || choice === null}
          onClick={async () => {
            try {
              await api(`polls/${poll.id}/vote`, okSchema, { choice });
              setMessage("Your vote is recorded.");
              changed();
            } catch (e) {
              setMessage(e instanceof Error ? e.message : "Vote failed.");
            }
          }}
        >
          {poll.voted ? (
            <>
              <Check size={15} />
              Voted
            </>
          ) : (
            "Submit vote"
          )}
        </button>
        <button
          className="text-button"
          onClick={async () => {
            try {
              setResults(
                await api(
                  `polls/${poll.id}/results`,
                  z.object({
                    total: z.number(),
                    suppressed: z.boolean(),
                    counts: z.array(z.number()),
                  }),
                ),
              );
            } catch (e) {
              setMessage(
                e instanceof Error ? e.message : "Unable to load results.",
              );
            }
          }}
        >
          View results
        </button>
      </div>
      {results && (
        <p className="notice">
          {results.suppressed
            ? `Results withheld until ${poll.threshold} students participate.`
            : `${results.total} votes recorded.`}
        </p>
      )}
      {message && (
        <p role="status" className="notice">
          {message}
        </p>
      )}
    </article>
  );
}
function PollCreator({
  session,
  created,
}: {
  session: Session | null;
  created: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [options, setOptions] = useState("");
  const [mode, setMode] = useState("identified");
  const [audience, setAudience] = useState<string[]>([]);
  const [deadline, setDeadline] = useState("");
  const [message, setMessage] = useState("");
  return (
    <div className="poll-creator">
      <button className="button" onClick={() => setOpen((v) => !v)}>
        <Plus size={17} />
        Create a poll
      </button>
      {open && (
        <form
          className="panel editor"
          onSubmit={async (e) => {
            e.preventDefault();
            try {
              await api("polls", z.object({ id: z.number() }), {
                title,
                options: options.split("\n"),
                mode,
                audience,
                deadline: new Date(deadline).toISOString(),
              });
              setOpen(false);
              created();
            } catch (e) {
              setMessage(e instanceof Error ? e.message : "Create failed.");
            }
          }}
        >
          <label className="field">
            Question
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
            />
          </label>
          <label className="field">
            Options, one per line
            <textarea
              value={options}
              onChange={(e) => setOptions(e.target.value)}
              required
            />
          </label>
          <label className="field">
            Answer privacy
            <select value={mode} onChange={(e) => setMode(e.target.value)}>
              <option value="identified">Identified answers</option>
              <option value="anonymous">
                Anonymous answers, participation tracked
              </option>
            </select>
          </label>
          <AudiencePicker kind="poll" value={audience} onChange={setAudience} />
          <label className="field">
            Closes at
            <input
              type="datetime-local"
              value={deadline}
              onChange={(e) => setDeadline(e.target.value)}
              onInput={(e) => setDeadline(e.currentTarget.value)}
              required
            />
          </label>
          <p className="notice">
            Privacy mode is locked when the poll opens. Students will see the
            chosen mode before voting.
          </p>
          <button className="button primary">Open poll</button>
          {message && (
            <p role="alert" className="error">
              {message}
            </p>
          )}
        </form>
      )}
    </div>
  );
}
