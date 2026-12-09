"use client";
import { useCallback, useEffect, useState, useRef } from "react";
import Image from "next/image";
import { z } from "zod";
import {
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
  SlidersHorizontal,
  Users,
  Vote,
  X,
  ExternalLink,
  BarChart3,
  History,
  Inbox,
} from "lucide-react";
import { Dialog, LoadError } from "../components/interaction";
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
  areaLabel,
  contentAllowed,
  loadSession,
  sessionSchema,
  postSchema,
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
import { Workspace, AccessManager, Preferences } from "../components/manage";

import { RecoveryDialog } from "../components/recovery";
import type { RecoveryMode } from "../lib/onboarding";
import { Reports } from "../components/reporting";
import { AcademicAdmin } from "../components/academic";
import { PasswordDialog } from "../components/password";
import type { WorkspaceStart } from "../lib/academic";
import { publicSection, publicSections } from "../lib/content-navigation";

type View =
  | "overview"
  | "general"
  | "subject"
  | "exam"
  | "policy"
  | "timetable"
  | "forms"
  | "polls"
  | "inbox"
  | "workspace"
  | "builder"
  | "access"
  | "roster"
  | "preferences"
  | "reports"
  | "meetings";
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
  if (mode) window.history.replaceState({}, "", window.location.pathname);
  return mode;
}

export default function Portal() {
  const offline = useOfflinePolicies();
  const [session, setSession] = useState<Session | null>(null);
  const [posts, setPosts] = useState<Post[]>([]);
  const [inbox, setInbox] = useState<Post[]>([]);
  const [forms, setForms] = useState<PortalForm[]>([]);
  const [polls, setPolls] = useState<Poll[]>([]);
  const [view, setView] = useState<View>("overview");
  const [query, setQuery] = useState("");
  const [areaId, setAreaId] = useState("");
  const [topicIds, setTopicIds] = useState<string[]>([]);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [activeForm, setActiveForm] = useState<PortalForm | null>(null);
  const [editForm, setEditForm] = useState<PortalForm | undefined>();
  const [loginOpen, setLoginOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [recovery, setRecovery] = useState<RecoveryMode | null>(null);
  const [workspaceStart, setWorkspaceStart] = useState<WorkspaceStart>({
    type: "new",
  });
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
      sidebar.current?.querySelector<HTMLButtonElement>("nav button")?.focus();
  }, [mobile]);
  function closeMenu() {
    setMobile(false);
    menuButton.current?.focus();
  }
  const refresh = useCallback(async () => {
    const current = await loadSession();
    setSession(current);
    setPosts(await api("public/posts", z.array(postSchema)));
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
      !session?.user ||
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
  const openPost = useCallback(
    async (id: number, revision?: number, updateLocation = true) => {
      const requestId = ++postRequest.current;
      try {
        const post = await api(
          `public/posts/${id}${revision ? `?revision=${revision}` : ""}`,
          detailSchema,
        );
        if (requestId !== postRequest.current) return;
        setDetail(post);
        if (
          post.kind === "policy" &&
          !revision &&
          !post.historical &&
          supportsOfflinePolicies()
        ) {
          void offlinePolicies({ type: "save-policy", id }).catch(() => {});
        }
        if (updateLocation) {
          const current = new URL(window.location.href);
          const url = new URL(
            publicSection(current.pathname) ? current.href : "/",
            current,
          );
          url.searchParams.set("post", String(id));
          if (revision) url.searchParams.set("revision", String(revision));
          else url.searchParams.delete("revision");
          if (url.href !== current.href)
            window.history.pushState(window.history.state, "", url);
        }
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
        setError(
          e instanceof Error ? e.message : "Could not open announcement.",
        );
      }
    },
    [],
  );
  useEffect(() => {
    function readLocation() {
      const path = window.location.pathname;
      const params = new URLSearchParams(window.location.search);
      const next =
        publicSection(path) ??
        (path.startsWith("/workspace")
          ? "workspace"
          : params.has("meet")
            ? "meetings"
            : (window.history.state?.portalView ?? "overview"));
      postRequest.current++;
      setView(next);
      setTopicIds(params.getAll("topic"));
      setQuery(publicSection(path) ? (params.get("q") ?? "") : "");
      setAreaId(publicSection(path) ? (params.get("area") ?? "") : "");
      setDetail(null);
      setActiveForm(null);
      if (params.get("post")) {
        void openPost(
          Number(params.get("post")),
          params.has("revision") ? Number(params.get("revision")) : undefined,
          false,
        );
      }
    }
    window.addEventListener("popstate", readLocation);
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
        if (p.has("google-signin")) window.history.replaceState({}, "", "/");
        const recoveryToken = new URLSearchParams(
          window.location.hash.slice(1),
        ).get("student_recovery");
        if (recoveryToken) {
          window.history.replaceState({}, "", "/");
          const result = await api(
            "student-google/redeem",
            z.object({ url: z.url() }),
            { token: recoveryToken },
          );
          window.location.assign(result.url);
        }
        readLocation();
      } catch (e) {
        setError(e instanceof Error ? e.message : "Unable to connect.");
      } finally {
        setLoading(false);
      }
    })();
    return () => window.removeEventListener("popstate", readLocation);
  }, [refresh, openPost]);
  const currentPolicyId =
    detail?.kind === "policy" && !detail.historical ? detail.id : null;
  useEffect(() => {
    if (currentPolicyId === null) return;
    const reconnect = () => window.location.reload();
    window.addEventListener("online", reconnect);
    return () => window.removeEventListener("online", reconnect);
  }, [currentPolicyId]);
  function navigate(next: View) {
    postRequest.current++;
    setView(next);
    setError("");
    setDetail(null);
    setActiveForm(null);
    setMobile(false);
    setQuery("");
    setAreaId("");
    setTopicIds([]);
    const section =
      next in publicSections
        ? publicSections[next as keyof typeof publicSections]
        : null;
    window.history.pushState(
      { portalView: next },
      "",
      section ?? (next === "workspace" ? "/workspace" : "/"),
    );
    main.current?.focus();
  }

  const activeTopics = (session?.announcement_topics ?? []).filter((topic) =>
    topicIds.includes(topic.id),
  );

  function filterTopics(topics: string[]) {
    setTopicIds(topics);
    const url = new URL(window.location.href);
    url.searchParams.delete("topic");
    for (const topic of topics) url.searchParams.append("topic", topic);
    if (url.href !== window.location.href)
      window.history.pushState(window.history.state, "", url);
  }
  function updateListFilter(key: "q" | "area", value: string) {
    if (key === "q") setQuery(value);
    else setAreaId(value);
    const url = new URL(window.location.href);
    if (!publicSection(url.pathname)) return;
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
    window.history.replaceState(window.history.state, "", url);
  }

  const latest = posts.find((p) => p.kind !== "timetable");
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
    ) || can("form.manage");
  const filtered = posts.filter(
    (p) =>
      (view === "overview" || view === "inbox" || p.kind === view) &&
      (!areaId || String(p.area_id) === areaId) &&
      (view !== "general" ||
        !activeTopics.length ||
        p.topics.some((topic) =>
          activeTopics.some((active) => active.id === topic.id),
        )) &&
      (!query ||
        (p.title + " " + p.body).toLowerCase().includes(query.toLowerCase())),
  );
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
            <button
              key={n.id}
              aria-current={view === n.id && !detail ? "page" : undefined}
              className={`nav-item ${view === n.id && !detail ? "active" : ""}`}
              onClick={() => navigate(n.id)}
            >
              <n.icon size={19} />
              <span>{n.label}</span>
              {n.id === "policy" && pending.length > 0 && (
                <span className="nav-count">{pending.length}</span>
              )}
            </button>
          ))}
        </nav>
        {session?.user && (
          <>
            <div className="nav-label">PERSONAL</div>
            <button
              aria-current={view === "inbox" && !detail ? "page" : undefined}
              className={`nav-item ${view === "inbox" ? "active" : ""}`}
              onClick={() => navigate("inbox")}
            >
              <Inbox size={19} />
              <span>Your inbox</span>
              {pending.length > 0 && (
                <span className="nav-count">{pending.length}</span>
              )}
            </button>
            <button
              className="nav-item"
              aria-current={
                view === "preferences" && !detail ? "page" : undefined
              }
              onClick={() => navigate("preferences")}
            >
              <Settings2 size={19} />
              Preferences
            </button>
          </>
        )}
        {(canManagePublishing ||
          canReport ||
          can("roles.manage") ||
          can("academic.manage") ||
          can("accounts.provision") ||
          can("accounts.recover") ||
          can("roster.manage")) && (
          <>
            <div className="nav-label">MANAGE</div>
            {canManagePublishing && (
              <>
                <button
                  aria-current={
                    view === "workspace" && !detail ? "page" : undefined
                  }
                  className={`nav-item ${view === "workspace" ? "active" : ""}`}
                  onClick={() => {
                    setWorkspaceStart({ type: "new" });
                    navigate("workspace");
                  }}
                >
                  <FileText size={19} />
                  Workspace
                </button>
              </>
            )}
            {canReport && (
              <button
                className="nav-item"
                aria-current={
                  view === "reports" && !detail ? "page" : undefined
                }
                onClick={() => navigate("reports")}
              >
                <BarChart3 size={19} />
                Reports & controls
              </button>
            )}
            {can("roles.manage") && (
              <button
                className="nav-item"
                aria-current={view === "access" && !detail ? "page" : undefined}
                onClick={() => navigate("access")}
              >
                <ShieldCheck size={19} />
                Permissions
              </button>
            )}
            {(can("roster.manage") ||
              can("academic.manage") ||
              can("accounts.provision") ||
              can("accounts.recover")) && (
              <button
                className="nav-item"
                aria-current={view === "roster" && !detail ? "page" : undefined}
                onClick={() => navigate("roster")}
              >
                <Users size={19} />
                Academic administration
              </button>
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
          {loading ? (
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
                  ? () => {
                      setWorkspaceStart({ type: "revision", post: detail });
                      navigate("workspace");
                    }
                  : undefined
              }
              login={() => setLoginOpen(true)}
              back={() => {
                postRequest.current++;
                setDetail(null);
                const url = new URL(window.location.href);
                url.searchParams.delete("post");
                url.searchParams.delete("revision");
                window.history.pushState(window.history.state, "", url);
              }}
              history={(revision) => void openPost(detail.id, revision)}
              changed={async () => {
                await refresh();
                await openPost(detail.id);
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
                  <section className="hero">
                    <div className="hero-copy">
                      <p className="hero-label">Latest update</p>
                      <h2>{latest?.title ?? "No published updates yet"}</h2>
                      <p>
                        {latest?.body.slice(0, 160) ??
                          "Published academic updates will appear here."}
                      </p>
                      {latest && (
                        <button
                          className="button primary hero-button"
                          onClick={() => void openPost(latest.id)}
                        >
                          <FileText size={17} />
                          Read the latest update
                        </button>
                      )}
                    </div>
                  </section>
                  <div className="quick-grid">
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
              {[
                "overview",
                "general",
                "subject",
                "exam",
                "policy",
                "inbox",
              ].includes(view) && (
                <section aria-labelledby="updates-heading">
                  <div className="section-heading">
                    <div>
                      <h2 id="updates-heading">
                        {view === "overview"
                          ? "Latest updates"
                          : view === "inbox"
                            ? "Your notifications"
                            : view === "policy"
                              ? "Policy library"
                              : view === "exam"
                                ? "Exam notices"
                                : "Browse updates"}
                      </h2>
                      {view === "policy" && (
                        <p className="muted small">Current versions</p>
                      )}
                    </div>
                    <span className="count-label">
                      {view === "inbox" ? inbox.length : filtered.length}{" "}
                      {(view === "inbox" ? inbox.length : filtered.length) === 1
                        ? "update"
                        : "updates"}
                    </span>
                  </div>
                  <div className="filter-bar">
                    <label className="search-box">
                      <Search size={18} />
                      <input
                        aria-label="Search updates"
                        placeholder="Search updates…"
                        value={query}
                        onChange={(e) => updateListFilter("q", e.target.value)}
                      />
                    </label>
                    <label className="filter-select">
                      <SlidersHorizontal size={16} />
                      <select
                        aria-label="Filter by audience"
                        value={areaId}
                        onChange={(e) =>
                          updateListFilter("area", e.target.value)
                        }
                      >
                        <option value="">All areas</option>
                        {session?.areas.map((a) => (
                          <option key={a.id} value={a.id}>
                            {areaLabel(a)}
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>
                  {view === "general" &&
                    !!session?.announcement_topics.length && (
                      <div
                        className="topic-filters"
                        role="group"
                        aria-label="Announcement topics"
                      >
                        <button
                          type="button"
                          className="topic-chip"
                          aria-pressed={!activeTopics.length}
                          onClick={() => filterTopics([])}
                        >
                          All topics
                        </button>
                        {session.announcement_topics.map((topic) => {
                          const selected = activeTopics.some(
                            (active) => active.id === topic.id,
                          );
                          return (
                            <button
                              key={topic.id}
                              type="button"
                              className="topic-chip"
                              aria-pressed={selected}
                              onClick={() =>
                                filterTopics(
                                  selected
                                    ? activeTopics
                                        .filter((item) => item.id !== topic.id)
                                        .map((item) => item.id)
                                    : [
                                        ...activeTopics.map((item) => item.id),
                                        topic.id,
                                      ],
                                )
                              }
                            >
                              {topic.label}
                            </button>
                          );
                        })}
                      </div>
                    )}
                  <div className="feed-list">
                    {(view === "inbox"
                      ? inbox.filter(
                          (p) =>
                            !query ||
                            (p.title + " " + p.body)
                              .toLowerCase()
                              .includes(query.toLowerCase()),
                        )
                      : filtered
                    ).map((p) => (
                      <PostCard
                        key={p.revision_id}
                        post={p}
                        open={() => void openPost(p.id)}
                      />
                    ))}
                    {filtered.length === 0 && view !== "inbox" && (
                      <div className="panel empty">
                        <Search size={28} />
                        <h3>No updates found</h3>
                        <p>
                          {view === "general"
                            ? "Try a different search, audience, or topic."
                            : "Try a different search or audience."}
                        </p>
                      </div>
                    )}
                    {view === "inbox" && !inbox.length && (
                      <div className="panel empty">
                        <Inbox />
                        <h3>You’re all caught up</h3>
                        <p>Your next notifications will appear here.</p>
                      </div>
                    )}
                  </div>
                </section>
              )}
              {view === "timetable" && (
                <section aria-labelledby="class-card-heading">
                  <div className="page-heading">
                    <div>
                      <h1 id="class-card-heading">Your class card</h1>
                      <p>Published timetables for your current batch.</p>
                    </div>
                  </div>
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
                    <p className="panel empty">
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
                      onClick={() => setActiveForm(null)}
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
                    <SectionTitle
                      label="FORMS & RESPONSES"
                      title="A simpler way to respond."
                      description="Complete requests from your college and keep your receipts."
                    />
                    {can("form.manage") && (
                      <button
                        className="button primary new-button"
                        onClick={() => {
                          setEditForm(undefined);
                          navigate("builder");
                        }}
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
                          onClick={() => setActiveForm(f)}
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
                      <div className="panel empty">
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
                  initial={workspaceStart}
                  changed={() => void refresh()}
                  build={(form) => {
                    setEditForm(form);
                    navigate("builder");
                  }}
                />
              )}
              {view === "builder" && session && (
                <>
                  <button
                    className="button"
                    onClick={() => {
                      setWorkspaceStart({ type: "forms" });
                      navigate("workspace");
                    }}
                  >
                    Back to Forms workspace
                  </button>
                  <FormBuilder
                    key={editForm?.version_id ?? "new"}
                    initial={editForm}
                    session={session}
                    saved={() => void refresh()}
                  />
                </>
              )}
              {view === "access" && session && <AccessManager />}
              {view === "roster" && session && (
                <AcademicAdmin
                  session={session}
                  changed={refresh}
                  compose={(start) => {
                    setWorkspaceStart(start);
                    navigate("workspace");
                  }}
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
            if (detail)
              await openPost(
                detail.id,
                detail.historical ? detail.revision_id : undefined,
              );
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
function PostCard({ post, open }: { post: Post; open: () => void }) {
  const Icon =
    post.kind === "policy"
      ? ShieldCheck
      : post.kind === "exam"
        ? GraduationCap
        : post.kind === "subject"
          ? BookOpen
          : post.kind === "timetable"
            ? CalendarDays
            : Megaphone;
  return (
    <article className="post-card">
      <div className={`post-symbol ${post.kind}`}>
        <Icon size={21} />
      </div>
      <div className="post-content">
        <div className="post-meta">
          <span className={`badge ${post.kind}`}>{kindLabel[post.kind]}</span>
          {post.topics.map((topic) => (
            <span className="badge" key={topic.id}>
              {topic.label}
            </span>
          ))}
          {post.mandatory && (
            <span className="mandatory-label">Required notification</span>
          )}
          <time dateTime={post.effective_at}>
            {dateLabel(post.effective_at)}
          </time>
        </div>
        <a
          className="post-title"
          href={`/?post=${post.id}`}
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
        <p>
          {post.body.slice(0, 150)}
          {post.body.length > 150 ? "…" : ""}
        </p>
        <div className="post-foot">
          <span>
            <Users size={13} />
            {post.audience}
          </span>
          {post.acknowledgement && (
            <span className={post.acknowledged ? "ack-done" : "ack-pending"}>
              {post.acknowledged ? (
                <Check size={13} />
              ) : (
                <ShieldCheck size={13} />
              )}{" "}
              {post.acknowledged ? "Acknowledged" : "Acknowledgement requested"}
            </span>
          )}
        </div>
      </div>
      <ChevronRight className="post-open" size={20} aria-hidden="true" />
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
      <button className="text-button back" onClick={back}>
        Back to updates
      </button>
      {edit && (
        <button className="button version-edit" onClick={edit}>
          <Plus size={16} />
          Create new version
        </button>
      )}
      {post.historical && (
        <div className="historical-warning" role="alert">
          <History />
          <div>
            <strong>You’re reading a previous version.</strong>
            <p>
              {post.kind === "timetable"
                ? "This class card has been superseded. Check the current timetable."
                : "This policy has been superseded. Check the current version before acting."}
            </p>
            <a href={`/?post=${post.id}`}>
              {post.kind === "timetable"
                ? "Open the current class card"
                : "Open the current policy"}
            </a>
          </div>
        </div>
      )}
      <article className="panel detail-panel">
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
        <div className="prose">
          {post.body.split("\n").map((paragraph, i) => (
            <p key={i}>{paragraph || "\u00a0"}</p>
          ))}
        </div>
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
        {post.attachments
          .filter((a) => a.scan === "clean")
          .map((file) => (
            <div className="attachment-block" key={file.id}>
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
        <div className="history-section">
          <button
            className="text-button"
            onClick={() => setShowHistory((v) => !v)}
          >
            <History size={17} />
            {showHistory ? "Hide" : "View"} version history (
            {post.history.length})
          </button>
          {showHistory && (
            <div className="history-list">
              {post.history.map((h) => (
                <button key={h.id} onClick={() => history(h.id)}>
                  <span className="history-dot" />
                  <div>
                    <strong>
                      Version {h.number}
                      {h.id === post.current_revision ? " · Current" : ""}
                    </strong>
                    <p>{h.summary}</p>
                    <small>
                      {dateLabel(h.effective_at)} · {h.author}
                    </small>
                  </div>
                  <ChevronRight size={17} />
                </button>
              ))}
            </div>
          )}
        </div>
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
  const [area, setArea] = useState(
    session?.areas.find((a) => a.permissions.includes("poll.manage"))?.id ?? 0,
  );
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
                area_id: area,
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
          <label className="field">
            Audience
            <select
              value={area}
              onChange={(e) => setArea(Number(e.target.value))}
            >
              {session?.areas
                .filter((a) => a.permissions.includes("poll.manage"))
                .map((a) => (
                  <option key={a.id} value={a.id}>
                    {areaLabel(a)}
                  </option>
                ))}
            </select>
          </label>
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
