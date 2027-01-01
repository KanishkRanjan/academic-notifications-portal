"use client";
import "../lib/strict";
import {
  Fragment,
  useCallback,
  useEffect,
  useMemo,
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
  ChevronRight,
  FileText,
  GraduationCap,
  LayoutDashboard,
  LogIn,
  LogOut,
  Megaphone,
  Menu,
  Plus,
  Settings2,
  ShieldCheck,
  Users,
  Vote,
  X,
  BarChart3,
  Inbox,
} from "lucide-react";
import { Dialog, LoadError, PageHeading } from "../components/interaction";
import {
  filterUpdates,
  listsByDay,
  UpdateFilters,
} from "../components/update-filters";
import { Examinations } from "../components/examinations";
import { SubjectFilter, subjectFeed } from "../components/subject-updates";
import { readingNodeSchema, type ReadingNode } from "../lib/audiences";
import {
  AnnouncementKinds,
  AnnouncementRow,
  DayList,
  NeedsResponse,
} from "../components/announcements";
import { PostPage } from "../components/post-page";
import { InboxPage } from "../components/inbox";
import { Policies, WaitingPolicies } from "../components/policies";
import { NoConnection } from "../components/connection";
import {
  InstallItem,
  useIconCount,
  useOfflinePages,
} from "../components/install";
import { isOffline, keepReady, onReturn, useConnection } from "../lib/saved";
import { onNotification, phoneState, signOut } from "../lib/phone";
import { addDays, collegeToday, mondayOf } from "../lib/documents";
import { postedAt } from "../lib/post-text";
import {
  api,
  contentAllowed,
  loadSession,
  SIGNED_OUT,
  onOtherTab,
  UNREACHABLE,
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
} from "../lib/api";
import { Meetings } from "../components/meetings";
import { FormBuilder } from "../components/forms";
import { FormsPage, waitingForms } from "../components/form-list";
import { FormPage } from "../components/form-page";
import { Polls } from "../components/polls";
import { Workspace, Preferences } from "../components/manage";
import { SignedOut } from "../components/signed-out";
import { RolesManager } from "../components/roles";

import { RecoveryDialog } from "../components/recovery";
import type { RecoveryMode } from "../lib/onboarding";
import { Reports } from "../components/reporting";
import { AcademicAdmin } from "../components/academic";
import { StaffClassCards } from "../components/class-cards";
import { MySchedule } from "../components/my-schedule";
import { Overview } from "../components/overview";
import { PasswordDialog } from "../components/password";
import {
  inboxHref,
  portalPaths,
  portalView,
  workspacePath,
  workspaceTypes,
  type View,
} from "../lib/content-navigation";
import {
  openedFromList,
  routeId,
  returnToPortalList,
  agreesToLeave,
  guard,
  updatePortalLocation,
  updatePortalParams,
  usePortalLocation,
} from "../lib/portal-location";
import { readMissed, reread, wasRead } from "../lib/reread";
import { plural } from "../lib/reports";
import { MissedNotice } from "../components/missed-notice";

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
const FEED_HELP: Partial<Record<View, string>> = {
  general: "News and notices from your college.",
  subject: "Notices about your college's subjects.",
};
/** The pages at the bottom of a phone. The others are behind More. */
const MAIN_PAGES = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "timetable", label: "Class card", icon: CalendarDays },
  { id: "exam", label: "Exams", icon: GraduationCap },
  { id: "inbox", label: "Inbox", icon: Inbox },
] satisfies { id: View; label: string; icon: typeof Bell }[];
const isMainPage = (view: View) => MAIN_PAGES.some(({ id }) => id === view);

/** What a post's page shows when only its row in a list is on this device. */
const textOnly = (post: Post): Detail => ({
  ...post,
  personal: [],
  links: [],
  current_revision: post.revision_id,
  historical: false,
  upcoming: false,
  history: [],
  attachments: [],
});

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
  const { offline } = useConnection();
  useOfflinePages();
  const [session, setSession] = useState<Session | null>(null);
  const [posts, setPosts] = useState<Post[]>([]);
  const [notices, setNotices] = useState<Post[]>([]);
  // Announcements, with the notices about other posts among them, newest first.
  const announcements = useMemo(() => {
    const general = posts.filter((post) => post.kind === "general");
    const listed = new Set(general.map((post) => post.revision_id));
    return [
      ...general,
      ...notices.filter((post) => !listed.has(post.revision_id)),
    ].sort((a, b) => Date.parse(postedAt(b)) - Date.parse(postedAt(a)));
  }, [posts, notices]);
  const [readingTree, setReadingTree] = useState<ReadingNode[]>([]);
  const [inbox, setInbox] = useState<Post[]>([]);
  const [forms, setForms] = useState<PortalForm[]>([]);
  const [polls, setPolls] = useState<Poll[]>([]);
  // The signed-in person's inbox, forms and polls: not asked for yet, loaded, or failed.
  const [personal, setPersonal] = useState<"none" | "ready" | "failed">("none");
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
    partial?: boolean;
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
  // Whether there is anything to show: from the portal, or kept on this device.
  const [loaded, setLoaded] = useState(false);
  // Goes up when the portal can be reached again, so that the page reads its own part again.
  const [visit, setVisit] = useState(0);
  const [mobile, setMobile] = useState(false);
  const sidebar = useRef<HTMLElement>(null);
  const menuButton = useRef<HTMLButtonElement>(null);
  const moreButton = useRef<HTMLButtonElement>(null);
  const main = useRef<HTMLElement>(null);
  useEffect(() => {
    if (mobile)
      Array.from(
        sidebar.current?.querySelectorAll<HTMLAnchorElement>("nav a") ?? [],
      )
        .find((link) => link.getClientRects().length > 0)
        ?.focus({ preventScroll: true });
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
    // Only one of the two is on the screen, and focusing the other does nothing.
    menuButton.current?.focus();
    moreButton.current?.focus();
  }
  // Only the newest reading counts. A late one could show what the person before had.
  const asked = useRef(0);
  const readFor = useRef<number>(undefined);
  const refresh = useCallback(async () => {
    const turn = ++asked.current;
    const late = () => turn !== asked.current;
    const current = await loadSession();
    if (late()) return;
    setSession(current);
    if (readFor.current !== current.user?.id) {
      // What the person before had goes at once, also when the rest does not load.
      readFor.current = current.user?.id;
      setInbox([]);
      setForms([]);
      setPolls([]);
      setPersonal("none");
      wasRead();
    }
    const signedIn = current.user && !current.user.must_change_password;
    const mine = signedIn
      ? Promise.all([
          api("inbox", z.array(postSchema)),
          api("forms", z.array(formSchema)),
          api("polls", z.array(pollSchema)),
        ])
      : null;
    const missing = () =>
      setPersonal((state) => (state === "ready" ? state : "failed"));
    // Read below. Until then a failure here must not count as one that nobody handles.
    mine?.catch(() => {});
    const [currentPosts, currentNotices, audienceTree] = await Promise.all([
      api("public/posts", z.array(postSchema)),
      api("public/announcements", z.array(postSchema)),
      // Only the audience filter needs this, so updates still load without it.
      api("public/audiences", z.array(readingNodeSchema)).catch(() => []),
    ]).catch((e: unknown) => {
      if (mine && !late()) missing();
      throw e;
    });
    if (late()) return;
    setPosts(currentPosts);
    setReadingTree(audienceTree);
    setNotices(currentNotices);
    setLoaded(true);
    if (mine) {
      const [i, f, p] = await mine.catch((e: unknown) => {
        if (!late()) missing();
        throw e;
      });
      if (late()) return;
      setInbox(i);
      setForms(f);
      setPolls(p);
      setPersonal("ready");
      if (current.user?.category === "student")
        void keepReady([
          "overview",
          "my-schedule",
          `my-schedule?week=${mondayOf(collegeToday())}`,
          `my-schedule?week=${addDays(mondayOf(collegeToday()), 7)}`,
          "meetings",
          "google/status",
          "preferences",
        ]);
    } else {
      setInbox([]);
      setForms([]);
      setPolls([]);
      setPersonal("none");
    }
    wasRead(refresh);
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
    const onSignedOut = () => void refresh().catch(() => {});
    window.addEventListener(SIGNED_OUT, onSignedOut);
    const stop = onOtherTab(onSignedOut);
    return () => {
      window.removeEventListener(SIGNED_OUT, onSignedOut);
      stop();
    };
  }, [refresh]);
  // Every post that some list holds, for reading one without a connection.
  const known = useRef<Post[]>([]);
  useEffect(() => {
    known.current = [...inbox, ...posts, ...announcements];
  }, [inbox, posts, announcements]);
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
        if (post.upcoming || isOffline()) return;
        const s = await loadSession();
        if (s.user && !s.user.must_change_password) {
          await api(`revisions/${post.revision_id}/open`, okSchema, {});
          if (!post.historical)
            setInbox((rows) =>
              rows.map((row) =>
                row.id === post.id ? { ...row, unread: false } : row,
              ),
            );
        }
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
        const unreachable = e instanceof Error && e.message === UNREACHABLE;
        const row = unreachable
          ? known.current.find((post) =>
              revision ? post.revision_id === revision : post.id === id,
            )
          : undefined;
        setReading((current) =>
          current?.key === key && current.post
            ? current
            : row
              ? { key, post: textOnly(row), partial: true }
              : { key, post: null },
        );
        // Without a connection the page itself says what is missing.
        if (unreachable) return;
        setError(
          e instanceof Error ? e.message : "Could not open announcement.",
        );
      }
    },
    [],
  );

  async function markRead(rows: Post[]) {
    setError("");
    const revisions = rows.map((row) => row.revision_id);
    try {
      await api("inbox/read", okSchema, { revisions });
      setInbox((all) =>
        all.map((row) =>
          revisions.includes(row.revision_id) ? { ...row, unread: false } : row,
        ),
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not mark them as read.");
    }
  }

  // A meeting that is open has been read about, also when an email or a phone opened it.
  const meetingId = view === "meetings" ? routeId(params, "meeting") : null;
  const news = inbox.filter(
    (row) => row.unread && row.meeting_id === meetingId,
  );
  const unreadNews = meetingId && !offline ? news[0]?.revision_id : undefined;
  useEffect(() => {
    if (unreadNews) void markRead(news);
  }, [unreadNews]);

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
  /** Reads the inbox again. Returns what makes a late answer count for nothing. */
  const readInbox = useCallback(() => {
    let wanted = true;
    void api("inbox", z.array(postSchema))
      .then((rows) => wanted && setInbox(rows))
      .catch(() => {});
    return () => {
      wanted = false;
    };
  }, []);
  const opened = useRef(false);
  useEffect(() => {
    if (loading) return;
    // The portal read the inbox a moment ago, when it opened.
    if (!opened.current) {
      opened.current = true;
      return;
    }
    if (["inbox", "overview"].includes(view) && userId && !postId)
      return readInbox();
  }, [view, userId, postId, loading, readInbox]);
  // Every page shows how much is unread, so coming back to the portal counts again. After a while
  // the lists and the post that is open are read again too: a phone keeps the portal open for days.
  const left = useRef(0);
  useEffect(() => {
    if (loading) return;
    let stop = () => {};
    const back = () => {
      stop();
      stop = () => {};
      if (document.visibilityState !== "visible") left.current = Date.now();
      else if (Date.now() - left.current > 60_000) {
        void refresh().catch(() => {});
        if (postId) void readPost(postId, revisionId, sourceNotice);
      } else if (userId) stop = readInbox();
    };
    document.addEventListener("visibilitychange", back);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", back);
    };
  }, [
    userId,
    loading,
    readInbox,
    refresh,
    readPost,
    postId,
    revisionId,
    sourceNotice,
  ]);
  // Staff may have published, replaced or closed one since the portal opened.
  const pollId = view === "polls" ? routeId(params, "poll") : null;
  const answering =
    userId && !loading && (view === "forms" || view === "polls")
      ? `${userId}/${view}/${formVersion ?? pollId ?? ""}`
      : "";
  // What the list said about it when that page was opened.
  const [looked, setLooked] = useState({ key: "", gone: false });
  const search =
    looked.key !== answering ? "looking" : looked.gone ? "gone" : "failed";
  const justRead = useRef(true);
  useEffect(() => {
    if (loading) return;
    const first = justRead.current;
    justRead.current = false;
    if (!answering) return;
    let active = true;
    const done = (gone: boolean) =>
      active && setLooked({ key: answering, gone });
    if (first) {
      // The portal read both a moment ago, when it opened, or took the copies on this device.
      done(!isOffline());
      return;
    }
    (view === "forms"
      ? api("forms", z.array(formSchema)).then((f) => active && setForms(f))
      : api("polls", z.array(pollSchema)).then((p) => active && setPolls(p))
    ).then(
      // A copy on this device may be older than what is looked for.
      () => done(!isOffline()),
      () => done(false),
    );
    return () => {
      active = false;
    };
  }, [answering, view, loading]);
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
  useEffect(
    () =>
      onReturn((own) => {
        setError("");
        setPersonal((state) => (state === "failed" ? "none" : state));
        void refresh()
          .then(() => setLooked((last) => ({ ...last, gone: !isOffline() })))
          .catch(() => {})
          .then(readMissed);
        if (own) setVisit((count) => count + 1);
        if (postId) void readPost(postId, revisionId, sourceNotice);
      }),
    [refresh, readPost, postId, revisionId, sourceNotice],
  );
  /** The pages of the person who signed out never stay on the screen. */
  async function afterSignOut() {
    try {
      await refresh();
    } catch {
      window.location.assign("/");
      return;
    }
    setPasswordOpen(false);
    navigate("overview");
  }
  function go(destination: string, replace = false) {
    if (!updatePortalLocation(destination, replace)) return false;
    setError("");
    setMobile(false);
    main.current?.focus();
    return true;
  }

  // A device that somebody else signs in on stops showing the notifications of the person before.
  const reader = session?.user?.id;
  const phoneKey = session?.integrations.phone ?? "";
  useEffect(() => {
    if (reader && !isOffline()) phoneState(phoneKey).catch(() => {});
  }, [reader, phoneKey]);
  useEffect(() =>
    onNotification((address) => {
      if (!go(address)) return;
      // The page may be open already, with what it read before this was sent.
      setVisit((count) => count + 1);
      const id = routeId(new URL(address, location.href).searchParams, "post");
      void refresh()
        .catch(() => {})
        .then(() => {
          // The post may be open already, as it was before this was sent. Reading it last also
          // marks it as read in the inbox that was just read.
          const shown = new URLSearchParams(window.location.search);
          if (id && routeId(shown, "post") === id && !shown.has("revision"))
            void readPost(id, null);
        });
    }),
  );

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

  function revise(post: Detail) {
    const category =
      workspaceTypes.find((item) => item.id === post.kind)?.id ?? "general";
    go(`${workspacePath(category, "published")}?edit=${post.id}`);
  }

  const unread = inbox.filter((p) => p.unread).length;
  useIconCount(unread);
  const pendingPolicies = inbox.filter(
    (p) => p.todo && p.kind === "policy",
  ).length;
  const can = (permission: string) =>
    session?.areas.some(
      (a) =>
        a.permissions.includes(permission) ||
        (permission.startsWith("content.") &&
          contentAllowed(a, permission.split(".")[1])),
    ) ?? false;
  const canAccess = ["roles.manage", "roles.assign", "audit.read"].some(can);
  const canAdminister = [
    "roster.manage",
    "academic.manage",
    "accounts.provision",
    "accounts.recover",
    "accounts.domains",
    "documents.import",
    "calendar.manage",
  ].some(can);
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
  // The inbox knows what this student still has to do, and by when.
  const received = useMemo(
    () => new Map(inbox.map((post) => [post.revision_id, post])),
    [inbox],
  );
  const withTodo = (post: Post) => {
    const mine = received.get(post.revision_id);
    return mine ? { ...post, todo: mine.todo, due: mine.due } : post;
  };
  const byDay = view !== "forms" && listsByDay(view);
  const subjects = view === "subject" ? subjectFeed(posts, params) : null;
  const feedPosts =
    view === "general"
      ? announcements.map(withTodo)
      : subjects
        ? subjects.posts.map(withTodo)
        : [];
  const filtered = filterUpdates(feedPosts, params, view, readingTree);
  const announcementType = view === "general" ? (params.get("type") ?? "") : "";
  // "See all" shows everything that needs a response, without the rest of the page.
  const waiting =
    (byDay || view === "policy") && !!userId && params.get("type") === "todo";
  const candidates =
    view === "policy"
      ? posts.filter((post) => post.kind === "policy").map(withTodo)
      : feedPosts;
  // The cards repeat rows of the full list, so a search or filter shows only the list.
  const toAnswer =
    waiting ||
    view === "policy" ||
    (byDay && !params.get("q") && filtered.length === feedPosts.length)
      ? candidates
          .filter((post) => post.todo)
          .sort((a, b) => (a.due ?? "9999").localeCompare(b.due ?? "9999"))
      : [];
  const groupByPostedDay =
    byDay && !["oldest", "title"].includes(params.get("sort") ?? "");
  const extraTitles: Partial<Record<View, string>> = {
    workspace: "Workspace",
    builder: "Form studio",
    access: "Permissions",
    roster: "Academic administration",
    preferences: "Preferences",
    reports: "Reports & controls",
    inbox: "Your inbox",
  };
  const personalFailed = personal === "failed" && (
    <LoadError
      message={offline ? UNREACHABLE : "This could not be loaded."}
      retry={() => {
        setError("");
        void refresh().catch((e) =>
          setError(e instanceof Error ? e.message : "Could not load."),
        );
      }}
    />
  );
  const canReport =
    session?.areas.some((a) =>
      a.permissions.some(
        (p) =>
          p === "content.reports" ||
          /^content\.\w+\.reports$/.test(p) ||
          [
            "form.responses",
            "poll.participation",
            "notification.retry",
            "notification.rules.manage",
            "overwrites.manage",
          ].includes(p),
      ),
    ) ?? false;
  // A post opened by its bare address belongs to the page that lists its kind.
  const section: View =
    detail && view === "overview" && !openedFromList()
      ? (navigation.find((n) => n.id === detail.kind)?.id ?? "general")
      : view;
  const pageTitle =
    navigation.find((n) => n.id === section)?.label ??
    extraTitles[section] ??
    "Campus";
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
            event.relatedTarget !== menuButton.current &&
            event.relatedTarget !== moreButton.current
          )
            setMobile(false);
        }}
        className={`sidebar ${mobile ? "mobile-open" : ""}`}
      >
        <div className="menu-heading">
          <h2>More</h2>
          <button
            type="button"
            className="icon-button"
            aria-label="Close"
            onClick={closeMenu}
          >
            <X size={22} />
          </button>
        </div>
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
        <div className="nav-label own">YOUR CAMPUS</div>
        <nav>
          {navigation.map((n) => (
            <a
              key={n.id}
              aria-current={view === n.id && !detail ? "page" : undefined}
              className={`nav-item ${view === n.id && !detail ? "active" : ""}${isMainPage(n.id) ? " main-page" : ""}`}
              href={portalPaths[n.id]}
              onClick={followNavigation}
            >
              <n.icon size={19} />
              <span>{n.label}</span>
              {n.id === "policy" && pendingPolicies > 0 && (
                <span className="nav-count">{pendingPolicies}</span>
              )}
            </a>
          ))}
        </nav>
        {session?.user && (
          <>
            <div className="nav-label own">PERSONAL</div>
            <a
              aria-current={view === "inbox" && !detail ? "page" : undefined}
              className={`nav-item main-page ${view === "inbox" ? "active" : ""}`}
              href={portalPaths.inbox}
              onClick={followNavigation}
            >
              <Inbox size={19} />
              <span>Your inbox</span>
              {unread > 0 && <span className="nav-count">{unread}</span>}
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
        {(canManagePublishing || canReport || canAccess || canAdminister) && (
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
            {canAccess && (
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
            {canAdminister && (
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
        <InstallItem />
        <div className="sidebar-bottom">
          {session?.user ? (
            <div className="account">
              <span className="avatar">{session.user.name.charAt(0)}</span>
              <div>
                <strong>{session.user.name}</strong>
                <small>
                  {session.user.registration || session.user.username}
                </small>
              </div>
              <button
                className="icon-button"
                title={offline ? "Reconnect to sign out" : "Sign out"}
                aria-label="Sign out"
                disabled={offline}
                onClick={async () => {
                  if (!agreesToLeave()) return;
                  try {
                    await signOut();
                    guard(null);
                    await afterSignOut();
                  } catch {
                    setError(
                      "You may still be signed in. Check your connection and sign out again.",
                    );
                  }
                }}
              >
                <LogOut size={17} aria-hidden="true" />
                <span>Sign out</span>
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
      {mobile && <div className="menu-backdrop" onClick={closeMenu} />}
      <div className="main-shell">
        <header className="topbar">
          <a className="phone-brand" href="/" onClick={followNavigation}>
            <Image
              src="/newton-school-mark.svg"
              width={25}
              height={32}
              alt=""
            />
            Campus
          </a>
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
              {mobile ? <X size={22} /> : <Menu size={22} />}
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
              aria-label={
                unread > 0
                  ? `Open your inbox, ${unread} unread`
                  : "Open your inbox"
              }
              onClick={() =>
                session?.user ? navigate("inbox") : setLoginOpen(true)
              }
            >
              <Bell size={20} />
              {unread > 0 && <i />}
            </button>
          </div>
        </header>
        <NoConnection />
        <main id="main" ref={main} tabIndex={-1}>
          {error && loaded && !(offline && error === UNREACHABLE) && (
            <div role="alert" className="error alert">
              <span>{error}</span>
              <button
                className="icon-button"
                aria-label="Dismiss error"
                onClick={() => setError("")}
              >
                <X size={16} />
              </button>
            </div>
          )}
          <MissedNotice />
          {loading || (postId && reading?.key !== readingKey) ? (
            <div className="loading">
              <span className="spinner" />
              Opening your campus…
            </div>
          ) : !loaded ? (
            <>
              <PageHeading title={pageTitle} />
              <LoadError
                message={error || UNREACHABLE}
                retry={() => {
                  setError("");
                  void refresh().catch((e) =>
                    setError(
                      e instanceof Error ? e.message : "Could not load.",
                    ),
                  );
                }}
              />
            </>
          ) : postId && !detail && offline ? (
            <LoadError
              message={UNREACHABLE}
              retry={() => void readPost(postId, revisionId, sourceNotice)}
            />
          ) : detail ? (
            <PostPage
              key={detail.revision_id}
              post={detail}
              session={session}
              offline={offline}
              partial={!!reading?.partial}
              edit={
                !detail.historical &&
                session?.areas.some(
                  (a) =>
                    a.id === detail.area_id &&
                    detail.kind !== "timetable" &&
                    contentAllowed(a, "write", detail.kind),
                )
                  ? () => revise(detail)
                  : undefined
              }
              login={() => setLoginOpen(true)}
              back={() => {
                setError("");
                const url = new URL(window.location.href);
                if (view === "overview") url.pathname = portalPaths[section];
                url.searchParams.delete("post");
                url.searchParams.delete("revision");
                url.searchParams.delete("source");
                returnToPortalList(url);
              }}
              backLabel={pageTitle}
              categories={policyCategories}
              read={(revision) => openPost(detail.id, revision)}
              changed={async () => {
                await refresh();
                await readPost(detail.id, revisionId, sourceNotice);
              }}
            />
          ) : privateView && !session?.user ? (
            <>
              <PageHeading title={pageTitle} />
              <SignedOut
                view={view}
                signIn={() => setLoginOpen(true)}
                onNavigate={followNavigation}
              />
            </>
          ) : (
            <Fragment key={visit}>
              {view === "overview" ? (
                <Overview
                  key={userId ?? "guest"}
                  user={session?.user ?? null}
                  posts={posts}
                  inbox={personal === "ready" ? inbox : null}
                  categories={policyCategories}
                  navigate={followNavigation}
                  go={go}
                  openPost={openPost}
                  signIn={() => setLoginOpen(true)}
                />
              ) : waiting ? (
                <>
                  <a
                    className="text-button back-to-list"
                    href={portalPaths[view]}
                    onClick={followNavigation}
                  >
                    <ArrowLeft size={16} aria-hidden="true" /> All{" "}
                    {pageTitle.toLowerCase()}
                  </a>
                  <PageHeading
                    title="Needs your response"
                    help={
                      toAnswer.length > 0
                        ? `${view === "policy" ? plural(toAnswer.length, "policy", "policies") : plural(toAnswer.length, view === "subject" ? "update" : "announcement")}, soonest deadline first`
                        : personal === "ready" &&
                          "You have answered everything here."
                    }
                  />
                  {personalFailed}
                </>
              ) : view === "exam" ? (
                <>
                  <PageHeading
                    title={pageTitle}
                    help={
                      session?.user?.category === "student"
                        ? "Your exams, your seats and exam notices."
                        : "Exam notices from your college."
                    }
                  />
                  <Examinations
                    key={userId ?? "guest"}
                    notices={posts
                      .filter((post) => post.kind === "exam")
                      .map(withTodo)}
                    reader={
                      !session?.user
                        ? "guest"
                        : session.user.category === "student"
                          ? "student"
                          : "staff"
                    }
                    signIn={() => setLoginOpen(true)}
                    open={(post) => openPost(post.id)}
                  />
                </>
              ) : byDay ? (
                <PageHeading
                  title={pageTitle}
                  help={
                    subjects?.student
                      ? "Notices from the subjects you study."
                      : FEED_HELP[view]
                  }
                  actions={
                    feedPosts.length > 0 ? (
                      <UpdateFilters
                        posts={feedPosts}
                        tree={readingTree}
                        params={params}
                        kind={view}
                      />
                    ) : null
                  }
                />
              ) : null}
              {byDay && (
                <NeedsResponse
                  posts={toAnswer}
                  all={waiting}
                  open={(post) =>
                    openPost(
                      post.id,
                      post.announcement_notice ? post.revision_id : undefined,
                      post.announcement_notice,
                    )
                  }
                />
              )}
              {view === "policy" && waiting && (
                <WaitingPolicies
                  policies={toAnswer}
                  categories={policyCategories}
                  openPost={(id) => openPost(id)}
                />
              )}
              {view === "policy" && !waiting && (
                <Policies
                  posts={posts}
                  waiting={toAnswer}
                  categories={policyCategories}
                  params={params}
                  tree={readingTree}
                  openPost={(id) => openPost(id)}
                />
              )}
              {view === "inbox" &&
                (personalFailed ||
                  (personal === "ready" && (
                    <InboxPage
                      posts={inbox}
                      open={(post) =>
                        post.meeting_id
                          ? go(inboxHref(post))
                          : openPost(post.id)
                      }
                      markRead={markRead}
                    />
                  )))}
              {!waiting && byDay && (
                <section aria-labelledby="updates-heading">
                  <div className="section-heading announcement-heading">
                    <h2 id="updates-heading">All {pageTitle.toLowerCase()}</h2>
                    {subjects ? (
                      <SubjectFilter {...subjects} />
                    ) : (
                      <AnnouncementKinds
                        posts={feedPosts}
                        selected={announcementType}
                      />
                    )}
                  </div>
                  {filtered.length > 0 &&
                    filtered.length < feedPosts.length && (
                      <p role="status" className="count-label">
                        {filtered.length} of {feedPosts.length} updates
                      </p>
                    )}
                  <DayList
                    className={subjects ? " subject-list" : ""}
                    items={filtered}
                    byDay={groupByPostedDay}
                    posted={postedAt}
                    nothing="updates"
                    linked={(post) => post.revision_id === focusNotice}
                    row={(post) => (
                      <AnnouncementRow
                        post={post}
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
                    )}
                  />
                </section>
              )}
              {view === "timetable" &&
                session?.user?.category === "management" && (
                  <StaffClassCards navigate={followNavigation} />
                )}
              {view === "timetable" &&
                session?.user?.category === "student" && <MySchedule />}
              {view === "forms" &&
                (activeForm ? (
                  <FormPage
                    key={activeForm.version_id}
                    form={activeForm}
                    person={userId ?? 0}
                    next={waitingForms(forms).filter(
                      (form) => form !== activeForm,
                    )}
                    changed={refresh}
                  />
                ) : formVersion && search === "looking" ? (
                  <p role="status">Loading form…</p>
                ) : (
                  <>
                    {formVersion && personal === "ready" && (
                      <p className="notice">
                        {search === "gone"
                          ? "You can no longer open this version of the form. If there is a newer one, it is in the list."
                          : "This form could not be loaded. Load the page again."}
                      </p>
                    )}
                    <FormsPage
                      forms={forms}
                      ready={personal === "ready"}
                      failed={personalFailed}
                      params={params}
                      tree={readingTree}
                      create={
                        can("form.manage")
                          ? () => navigate("builder")
                          : undefined
                      }
                    />
                  </>
                ))}
              {view === "polls" && (
                <Polls
                  polls={polls}
                  chosen={pollId}
                  ready={personal === "ready"}
                  search={search}
                  failed={personalFailed}
                  offline={offline}
                  manage={can("poll.manage")}
                  changed={refresh}
                />
              )}
              {view === "workspace" && session && (
                <Workspace
                  session={session}
                  changed={() => void reread(refresh)}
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
                    void reread(refresh);
                  }}
                />
              )}
              {view === "access" && session && <RolesManager />}
              {view === "roster" && session && (
                <AcademicAdmin session={session} changed={refresh} />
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
              {view === "meetings" && session && (
                <Meetings
                  session={session}
                  chosen={routeId(params, "meeting")}
                />
              )}
            </Fragment>
          )}
        </main>
        <footer className="main-footer">
          <span>Campus · Academic notifications</span>
        </footer>
      </div>
      <nav className="tab-bar" aria-label="Main pages">
        {MAIN_PAGES.map(({ id, label, icon: Icon }) => (
          <a
            key={id}
            href={portalPaths[id]}
            aria-current={!mobile && section === id ? "page" : undefined}
            aria-label={
              id === "inbox" && unread > 0
                ? `${label}, ${unread} unread`
                : undefined
            }
            onClick={followNavigation}
          >
            <Icon size={24} aria-hidden="true" />
            {label}
            {id === "inbox" && unread > 0 && (
              <b aria-hidden="true">{unread > 99 ? "99+" : unread}</b>
            )}
          </a>
        ))}
        <button
          type="button"
          ref={moreButton}
          className={mobile || !isMainPage(section) ? "current" : undefined}
          aria-expanded={mobile}
          aria-controls="campus-navigation"
          onClick={() => (mobile ? closeMenu() : setMobile(true))}
        >
          <Menu size={24} aria-hidden="true" />
          More
        </button>
      </nav>
      {loginOpen && (
        <LoginDialog
          googleEnabled={session?.google_signin ?? false}
          forgot={() => {
            setLoginOpen(false);
            setRecovery({ kind: "request" });
          }}
          close={() => setLoginOpen(false)}
          loggedIn={async () => {
            await reread(refresh);
            setLoginOpen(false);
            setMobile(false);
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
            await reread(refresh);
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
            await signOut();
            await afterSignOut();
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
      <button className="text-button back" onClick={back}>
        <ArrowLeft size={16} aria-hidden="true" /> Back to workspace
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
  useEffect(() => {
    // Back from Google shows this window again as it was left, still waiting.
    const back = (event: PageTransitionEvent) =>
      event.persisted && setBusy(false);
    window.addEventListener("pageshow", back);
    return () => window.removeEventListener("pageshow", back);
  }, []);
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
      <h2 id="login-heading">Sign in</h2>
      <p className="muted">
        Students use their college Google account. Staff can use Google or a
        username and password.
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
        <p className="fine-print">Google sign-in has not been set up yet.</p>
      )}
      <form
        aria-label="Staff sign-in"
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
          Staff username
          <input
            data-initial-focus=""
            autoComplete="username"
            autoCapitalize="none"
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
          {busy ? "Signing in…" : "Sign in as staff"}
        </button>
      </form>
      <button className="text-button" onClick={forgot}>
        Forgot password?
      </button>
      <p className="fine-print">
        Your college creates your account. Anyone can read announcements without
        signing in.
      </p>
    </Dialog>
  );
}
