import type { MouseEvent, ReactNode } from "react";
import { Drawing } from "./drawing";

type Page = { title: string; text: string; art: ReactNode };
const STAFF: Page = {
  title: "This page is for staff",
  text: "Sign in with a staff account to open it.",
  art: (
    <>
      <path
        d="M46 86 72 24l56 8 58-10 10 58-60 30z"
        fill="#bee29c"
        stroke="none"
      />
      <g transform="rotate(-4 108 66)">
        <rect x="56" y="34" width="104" height="68" rx="7" fill="white" />
        <path d="M97 34v-8h22v8" fill="#20232b" />
        <path d="M66 90c2-13 8-18 18-18s16 5 18 18z" fill="#f5faff" />
        <circle cx="84" cy="59" r="9" fill="#a47ae5" />
        <path d="M114 56h34m-34 14h34m-34 14h20" />
      </g>
      <circle cx="170" cy="92" r="18" fill="#81bb51" />
      <path d="m162 92 6 6 10-12" stroke="white" strokeWidth="3" />
      <path d="M36 52h11m-5-5v10m152-13h11m-5-5v10" />
    </>
  ),
};
const timetable = (back: string, mark: string) => (
  <>
    <path d="M40 89 74 18l41 46 39-43 46 68z" fill={back} stroke="none" />
    <g transform="rotate(-6 108 65)">
      <rect x="60" y="28" width="98" height="72" rx="5" fill="white" />
      <path d="M60 48h98M80 22v13m58-13v13" />
      <rect x="69" y="57" width="22" height="13" rx="2" fill="#acd2ff" />
      <rect x="98" y="57" width="22" height="13" rx="2" fill="#ffc895" />
      <rect x="127" y="78" width="22" height="13" rx="2" fill="#acd2ff" />
      <rect x="69" y="78" width="22" height="13" rx="2" fill="#e5d2ff" />
    </g>
    <circle cx="168" cy="84" r="19" fill={mark} />
    <path d="M168 73v12l8 5" stroke="white" strokeWidth="3" />
    <path d="M40 52h11m-5-5v10m150 5h11m-5-5v10" />
  </>
);

const PAGES: Record<string, Page | undefined> = {
  timetable: {
    title: "See your class card",
    text: "Your classes, rooms and exam seat, week by week.",
    art: timetable("#bee29c", "#81bb51"),
  },
  forms: {
    title: "See your forms",
    text: "Fill in the forms sent to you and check when they are due.",
    art: (
      <>
        <path d="m47 68 41-46 51 4 60 63-57 18z" fill="#ffc895" stroke="none" />
        <g transform="rotate(5 108 64)">
          <rect x="70" y="22" width="76" height="84" rx="6" fill="white" />
          <rect x="93" y="15" width="30" height="14" rx="4" fill="#20232b" />
          <rect x="81" y="42" width="10" height="10" rx="2" fill="#ff9c54" />
          <rect x="81" y="61" width="10" height="10" rx="2" fill="#ff9c54" />
          <rect x="81" y="80" width="10" height="10" rx="2" />
          <path d="M99 47h34m-34 19h26m-26 19h16" />
        </g>
        <path d="m139 98 32-40 10 8-32 40-13 5z" fill="#1781eb" />
        <path d="m165 65 10 8" stroke="white" />
        <path d="M48 50h11m-5-5v10m138 24h11m-5-5v10" />
      </>
    ),
  },
  polls: {
    title: "Vote in polls",
    text: "See the polls open to you and cast your vote.",
    art: (
      <>
        <path d="m49 49 69-31 66 34-20 54-86 2z" fill="#e5d2ff" stroke="none" />
        <path d="m96 18 38 6-6 40-38-6z" fill="white" />
        <path d="m103 38 8 9 14-16" stroke="#a47ae5" strokeWidth="4" />
        <path d="M62 58h100l8 48H54z" fill="white" />
        <path d="M88 58h48" strokeWidth="7" />
        <path d="M54 106 62 58h100l8 48z" />
        <path d="M96 84h32" />
        <path d="M42 60h11m-5-5v10m133-23h11m-5-5v10" />
      </>
    ),
  },
  meetings: {
    title: "See your meetings",
    text: "Dates, times and the Google Meet link for each one.",
    art: (
      <>
        <path
          d="M44 84 70 24l58 10 62-12 10 56-58 34z"
          fill="#acd2ff"
          stroke="none"
        />
        <g transform="rotate(-4 108 64)">
          <rect x="54" y="26" width="108" height="74" rx="7" fill="white" />
          <path d="M54 42h108" />
          <path d="M61 34h.1m6.900 0h.1m6.900 0h.1" strokeWidth="4" />
          <path
            d="M66 90c2-14 9-19 20-19s18 5 20 19zm44 0c2-14 9-19 20-19s18 5 20 19z"
            fill="#f5faff"
          />
          <circle cx="86" cy="60" r="9" fill="#ff9c54" />
          <circle cx="130" cy="60" r="9" fill="#20232b" />
        </g>
        <circle cx="172" cy="90" r="19" fill="#1781eb" />
        <path
          d="M163 84h11v12h-11zm11 4 7-4v12l-7-4z"
          fill="white"
          stroke="white"
        />
        <path d="M38 50h11m-5-5v10m156-15h11m-5-5v10" />
      </>
    ),
  },
  inbox: {
    title: "See your inbox",
    text: "Everything sent to you, starting with what you still have to do.",
    art: (
      <>
        <path
          d="m49 84 32-55 49-11 65 51-58 37z"
          fill="#ffc895"
          stroke="none"
        />
        <path d="m74 30 74-8 6 50-74 8z" fill="white" />
        <path d="m88 42 40-4m-39 14 46-5m-45 15 28-3" />
        <path
          d="M58 66h28l8 14h36l8-14h28v36a5 5 0 0 1-5 5H63a5 5 0 0 1-5-5z"
          fill="#f5faff"
        />
        <circle cx="164" cy="62" r="15" fill="#1781eb" />
        <path d="m158 62 4 5 8-9" stroke="white" strokeWidth="3" />
        <path d="M42 46h11m-5-5v10m138 42h11m-5-5v10" />
      </>
    ),
  },
  preferences: {
    title: "Choose what reaches you",
    text: "Pick how you hear about each kind of update.",
    art: (
      <>
        <path d="m49 82 32-55 49-9 65 49-58 39z" fill="#bddaf7" stroke="none" />
        <g transform="rotate(-4 108 64)">
          <rect x="58" y="26" width="100" height="76" rx="7" fill="white" />
          <path d="M70 45h30m-30 20h24m-24 20h34" />
          <rect x="120" y="38" width="26" height="14" rx="7" fill="#1781eb" />
          <circle cx="139" cy="45" r="4" fill="white" stroke="none" />
          <rect x="120" y="58" width="26" height="14" rx="7" fill="#1781eb" />
          <circle cx="139" cy="65" r="4" fill="white" stroke="none" />
          <rect x="120" y="78" width="26" height="14" rx="7" fill="white" />
          <circle cx="127" cy="85" r="4" fill="#20232b" stroke="none" />
        </g>
        <path
          d="M170 100c5-3 5-9 5-15 0-8 4-13 11-13s11 5 11 13c0 6 0 12 5 15zm11 5c2 4 8 4 10 0"
          fill="#ff9c54"
        />
        <path d="M40 54h11m-5-5v10m140-17h11m-5-5v10" />
      </>
    ),
  },
};

/** The timetable in blue, for the next class. */
export const ClassArt = () => (
  <Drawing viewBox="28 8 184 108">{timetable("#acd2ff", "#1781eb")}</Drawing>
);

/** The drawing that stands for one page. */
export function PageDrawing({ view }: { view: string }) {
  return <Drawing viewBox="28 8 184 108">{(PAGES[view] ?? STAFF).art}</Drawing>;
}

/** What a page that needs an account shows to someone who is not signed in. */
export function SignedOut({
  view,
  signIn,
  onNavigate,
}: {
  view: string;
  signIn: () => void;
  onNavigate: (event: MouseEvent<HTMLAnchorElement>) => void;
}) {
  const { title, text } = PAGES[view] ?? STAFF;
  return (
    <section className="signed-out" aria-labelledby="signed-out-title">
      <PageDrawing view={view} />
      <h2 id="signed-out-title">{title}</h2>
      <p>{text}</p>
      <button className="button primary" onClick={signIn}>
        Sign in
      </button>
      <p className="signed-out-reading">
        Just looking?{" "}
        <a href="/announcements" onClick={onNavigate}>
          Read announcements
        </a>
      </p>
    </section>
  );
}
