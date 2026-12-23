import type { ReactNode } from "react";
import type { PostIconName } from "../lib/api";
import { Drawing } from "./drawing";

type Colour = { tile: string; back: string; mark: string };
const colour = (tile: string, back: string, mark: string): Colour => ({
  tile,
  back,
  mark,
});
const blue = colour("#d8eaff", "#acd2ff", "#1781eb");
const teal = colour("#d5f4ef", "#9fe0d5", "#2fb3a1");
const peach = colour("#ffe8d1", "#ffc895", "#ff9c54");
const purple = colour("#f0e6ff", "#dcc6ff", "#a47ae5");
const yellow = colour("#fdf1c7", "#f5dc84", "#e0b21c");
const green = colour("#e3f3d3", "#bee29c", "#81bb51");
const red = colour("#ffe3dc", "#ffc3b6", "#e4573d");
const pink = colour("#ffe4ee", "#ffc2d9", "#ea6a9f");
const sky = colour("#dff0f8", "#b5dff0", "#2c9ac7");
const slate = colour("#e4e9f2", "#c5d1e4", "#5b7bb0");

/** Colours that tell subjects apart in a calendar. Yellow is kept for exams, and red for errors. */
export const SUBJECT_TILES = [blue, peach, purple, teal, pink, green, sky].map(
  (c) => c.tile,
);
export const EXAM_TILE = yellow.tile;

const pencil = (
  <>
    <path d="m128 92 36-42 10 9-36 41-13 5z" fill="#ff9c54" />
    <path d="m157 58 10 8" stroke="white" />
  </>
);

/** The drawing and colours of each icon staff can pick, so a post needs no picture of its own. */
const ART: Record<
  PostIconName,
  [colour: Colour, art: (colour: Colour) => ReactNode]
> = {
  announcement: [
    blue,
    ({ back, mark }) => (
      <>
        <path d="m42 76 38-54 58 0 56 56-58 28z" fill={back} stroke="none" />
        <g transform="rotate(-8 108 62)">
          <path d="M78 74h15l6 28H86z" fill="#20232b" />
          <path d="M82 46 144 24v72L82 76z" fill="white" />
          <path
            d="M82 46v30H71a13 13 0 0 1-13-13v-4a13 13 0 0 1 13-13z"
            fill={mark}
          />
          <ellipse cx="144" cy="60" rx="8" ry="36" fill={mark} />
          <path d="M144 51a9 9 0 0 1 0 18" fill="white" />
          <path d="m163 42 13-8m-10 26h16m-19 18 13 8" />
        </g>
        <path d="M44 42h11m-5.5-5.5v11" />
      </>
    ),
  ],
  lab: [
    teal,
    ({ back, mark }) => (
      <>
        <path d="m45 82 35-60 52 6 62 50-50 28z" fill={back} stroke="none" />
        <path
          d="M95 22v28L69 94a6 6 0 0 0 5 10h62a6 6 0 0 0 5-10l-26-44V22z"
          fill="white"
        />
        <path
          d="M81 75c9-6 16 5 26 1s14-4 22 0l12 19a6 6 0 0 1-5 9H74a6 6 0 0 1-5-9z"
          fill={mark}
        />
        <path d="M90 22h30" />
        <circle cx="95" cy="90" r="4" fill="white" />
        <circle cx="114" cy="87" r="3" fill="white" />
        <circle cx="106" cy="62" r="3" fill="white" />
        <g transform="rotate(14 164 70)">
          <path d="M156 42h18v44a9 9 0 0 1-18 0z" fill="white" />
          <path d="M156 66h18v20a9 9 0 0 1-18 0z" fill="#ff9c54" />
          <path d="M152 42h26" />
        </g>
        <path d="M48 46h11m-5.5-5.5v11" />
      </>
    ),
  ],
  exam: [
    peach,
    ({ back }) => (
      <>
        <path d="m47 68 41-44 51 4 58 63-57 16z" fill={back} stroke="none" />
        <g transform="rotate(-6 106 62)">
          <rect x="70" y="18" width="70" height="88" rx="5" fill="white" />
          <path
            d="m81 48 9-24 9 24m-15-8h12m10-10h12m-6-6v12"
            strokeWidth="3"
          />
          <path d="M81 62h46M81 74h34M81 86h24" />
        </g>
        {pencil}
        <path d="M48 48h11m-5.5-5.5v11m126-8h11m-5.5-5.5v11" />
      </>
    ),
  ],
  policy: [
    slate,
    ({ back, mark }) => (
      <>
        <path d="m42 76 38-54h58l56 56-58 28z" fill={back} stroke="none" />
        <path d="M108 36v62" />
        <path d="M88 98h40v7H88z" fill="#20232b" />
        <path d="m68 44 80-14" />
        <path d="m68 44-15 30h30zM148 30l-15 30h30z" fill="white" />
        <path
          d="M49 74h38a19 15 0 0 1-38 0zM129 60h38a19 15 0 0 1-38 0z"
          fill={mark}
        />
        <circle cx="108" cy="37" r="5" fill="#20232b" />
        <path d="M42 38h11m-5.5-5.5v11M174 84h11m-5.5-5.5v11" />
      </>
    ),
  ],
  library: [
    red,
    ({ back, mark }) => (
      <>
        <path d="m47 68 41-44 51 4 58 63-57 16z" fill={back} stroke="none" />
        <rect x="62" y="84" width="88" height="19" rx="3" fill={mark} />
        <path d="M74 84v19M138 84v19" />
        <rect x="70" y="65" width="78" height="19" rx="3" fill="white" />
        <path d="M82 65v19m8-10h42" />
        <g transform="rotate(-9 108 50)">
          <rect x="66" y="44" width="82" height="19" rx="3" fill="#20232b" />
          <path d="M78 44v19m56-19v19" stroke="white" />
        </g>
        <path d="M44 48h11m-5.5-5.5v11M176 40h11m-5.5-5.5v11" />
      </>
    ),
  ],
  subject: [
    purple,
    ({ back, mark }) => (
      <>
        <path d="m47 68 41-44 51 4 58 63-57 16z" fill={back} stroke="none" />
        <g transform="rotate(-6 106 62)">
          <rect x="66" y="20" width="76" height="84" rx="6" fill="white" />
          <path d="M84 20v84H72a6 6 0 0 1-6-6V26a6 6 0 0 1 6-6z" fill={mark} />
          <path d="M60 36h12m-12 17h12M60 70h12M60 87h12M95 40h34M95 54h34M95 68h22" />
        </g>
        {pencil}
        <path d="M40 42h11m-5.5-5.5v11M176 38h11m-5.5-5.5v11" />
      </>
    ),
  ],
  calendar: [
    yellow,
    ({ back, mark }) => (
      <>
        <path d="M40 89 74 18l41 46 39-43 46 68z" fill={back} stroke="none" />
        <g transform="rotate(-6 105 65)">
          <rect x="60" y="26" width="98" height="74" rx="5" fill="white" />
          <path d="M60 31a5 5 0 0 1 5-5h88a5 5 0 0 1 5 5v15H60z" fill={mark} />
          <path d="M82 19v14m54-14v14" />
          <path d="M74 59h12m12 0h12m12 0h12M74 74h12m36 0h12M74 88h12m12 0h12" />
          <rect x="95" y="67" width="18" height="14" rx="3" fill="#20232b" />
        </g>
        <circle cx="162" cy="84" r="18" fill="white" />
        <path d="M162 73v12l8 4" strokeWidth="3" />
        <path d="M38 52h11m-5.5-5.5v11m134-10h11m-5.5-5.5v11" />
      </>
    ),
  ],
  holiday: [
    sky,
    ({ back }) => (
      <>
        <path d="m42 76 38-54h58l56 56-58 28z" fill={back} stroke="none" />
        <circle cx="160" cy="34" r="14" fill="#ffcf5c" />
        <path d="M60 102c14-15 84-15 98 0z" fill="#ffe9b0" />
        <path d="M99 93c-1-20 2-34 10-46l7 3c-7 13-9 26-7 43z" fill="#ff9c54" />
        <path
          d="M112 48C99 31 80 34 70 47c15-3 27-3 42 1zM112 48c-19-3-32 8-33 25 9-13 19-20 33-25zM112 48c1-17 14-26 29-23-10 6-18 12-29 23zM112 48c17-6 32 2 35 18-11-10-21-15-35-18z"
          fill="#81bb51"
        />
        <path d="M158 96c5-4 9-4 14 0" />
        <path d="M44 52h11m-5.5-5.5v11M174 76h11m-5.5-5.5v11" />
      </>
    ),
  ],
  sport: [
    green,
    ({ back }) => (
      <>
        <path d="m45 74 40-52 56 2 54 52-54 30z" fill={back} stroke="none" />
        <circle cx="104" cy="62" r="39" fill="white" />
        <path d="m104 45 17 12-7 20H94l-7-20z" fill="#20232b" />
        <path d="M104 45V24m17 33 20-7m-27 27 12 17M94 77 82 94m5-37-20-7M104 24l-13 1m13-1 13 1M67 50l-1 13m75-13 1 13" />
        <path d="m150 100 11-30h5l11 30z" fill="#ff9c54" />
        <path d="M154 89h19M144 100h39" />
        <path d="M44 46h11m-5.5-5.5v11m122-9h11m-5.5-5.5v11" />
      </>
    ),
  ],
  award: [
    yellow,
    ({ back, mark }) => (
      <>
        <path d="m45 82 35-60 52 6 62 50-50 28z" fill={back} stroke="none" />
        <path d="M86 32H69v7a17 17 0 0 0 17 17M130 32h17v7a17 17 0 0 1-17 17" />
        <path d="M84 22h48v28a24 24 0 0 1-48 0z" fill={mark} />
        <path d="M103 73h10v14h-10z" fill="white" />
        <path d="M88 87h40v14H88z" fill="#20232b" />
        <path
          d="m108 32 4 8 9 1-6.5 6 1.6 9-8.1-4.3-8.1 4.3 1.6-9-6.5-6 9-1z"
          fill="white"
        />
        <path d="M46 66h11m-5.5-5.5v11M166 54h11m-5.5-5.5v11" />
      </>
    ),
  ],
  transport: [
    blue,
    ({ back, mark }) => (
      <>
        <path d="m42 76 38-54h58l56 56-58 28z" fill={back} stroke="none" />
        <path
          d="M64 32h82a10 10 0 0 1 9 6l8 22v28H56V40a8 8 0 0 1 8-8z"
          fill="white"
        />
        <path d="M56 64h107v16H56z" fill={mark} />
        <path
          d="M66 42h20v14H66zM94 42h20v14H94zM122 42h22l5 14h-27z"
          fill="#d8eaff"
        />
        <circle cx="80" cy="90" r="11" fill="#20232b" />
        <circle cx="138" cy="90" r="11" fill="#20232b" />
        <circle cx="80" cy="90" r="3" fill="white" />
        <circle cx="138" cy="90" r="3" fill="white" />
        <path d="M40 26h11m-5.5-5.5v11M174 38h11m-5.5-5.5v11" />
      </>
    ),
  ],
  food: [
    peach,
    ({ back, mark }) => (
      <>
        <path d="m42 76 38-54h58l56 56-58 28z" fill={back} stroke="none" />
        <circle cx="108" cy="63" r="35" fill="white" />
        <circle cx="108" cy="63" r="23" fill={mark} />
        <path
          d="M97 59c4-6 9-6 12 0s8 5 12-1M98 71c5-5 9-4 12 0s6 3 9 0"
          stroke="white"
        />
        <path d="M50 32v15a8 8 0 0 0 16 0V32m-8 0v66" />
        <path d="M160 98V32c9 7 12 22 12 38h-12" fill="white" />
        <path d="M34 54h11m-5.5-5.5v11M182 48h11m-5.5-5.5v11" />
      </>
    ),
  ],
  hostel: [
    purple,
    ({ back, mark }) => (
      <>
        <path d="m42 76 38-54h58l56 56-58 28z" fill={back} stroke="none" />
        <path d="M150 24a14 14 0 1 0 14 19 12 12 0 0 1-14-19z" fill="#ffcf5c" />
        <path d="M56 40v62M160 72v30" />
        <rect x="56" y="78" width="104" height="14" fill="white" />
        <rect x="62" y="62" width="32" height="16" rx="7" fill="white" />
        <path d="M92 78V67a7 7 0 0 1 7-7h52a9 9 0 0 1 9 9v9z" fill={mark} />
        <path d="M116 60v18" stroke="white" />
        <path d="M68 30h11m-5.5-5.5v11M174 60h11m-5.5-5.5v11" />
      </>
    ),
  ],
  fees: [
    green,
    ({ back, mark }) => (
      <>
        <path d="m47 68 41-44 51 4 58 63-57 16z" fill={back} stroke="none" />
        <g transform="rotate(-9 104 44)">
          <rect x="72" y="24" width="66" height="40" rx="3" fill="white" />
          <circle cx="105" cy="38" r="7" />
        </g>
        <rect x="60" y="46" width="92" height="56" rx="8" fill={mark} />
        <path d="M60 58h92" stroke="white" />
        <path d="M130 66h26v18h-26a9 9 0 0 1 0-18z" fill="white" />
        <circle cx="133" cy="75" r="2" fill="#20232b" />
        <circle cx="160" cy="40" r="13" fill="#ffcf5c" />
        <path d="M160 34v12" />
        <path d="M40 42h11m-5.5-5.5v11M172 78h11m-5.5-5.5v11" />
      </>
    ),
  ],
  computer: [
    slate,
    ({ back, mark }) => (
      <>
        <path d="m47 68 41-44 51 4 58 63-57 16z" fill={back} stroke="none" />
        <rect x="68" y="24" width="82" height="58" rx="6" fill="white" />
        <path
          d="M89 48a28 28 0 0 1 40 0M97 57a17 17 0 0 1 24 0"
          stroke={mark}
          strokeWidth="4"
        />
        <circle cx="109" cy="67" r="3" fill={mark} stroke={mark} />
        <path d="M58 82h102l7 13a4 4 0 0 1-4 6H55a4 4 0 0 1-4-6z" fill={mark} />
        <path d="M98 90h22" stroke="white" />
        <path d="M44 44h11m-5.5-5.5v11M170 48h11m-5.5-5.5v11" />
      </>
    ),
  ],
  health: [
    pink,
    ({ back, mark }) => (
      <>
        <path d="m45 82 35-60 52 6 62 50-50 28z" fill={back} stroke="none" />
        <path d="M90 40v-8a7 7 0 0 1 7-7h22a7 7 0 0 1 7 7v8" />
        <rect x="60" y="40" width="96" height="62" rx="8" fill="white" />
        <circle cx="108" cy="71" r="21" fill={mark} />
        <path d="M108 60v22M97 71h22" stroke="white" strokeWidth="5" />
        <path d="M38 44h11m-5.5-5.5v11M168 50h11m-5.5-5.5v11" />
      </>
    ),
  ],
  event: [
    pink,
    ({ back, mark }) => (
      <>
        <path d="m42 76 38-54h58l56 56-58 28z" fill={back} stroke="none" />
        <path d="m64 103 22-52 32 32z" fill={mark} />
        <path d="m79 68 20 23M72 85l10 11" stroke="white" />
        <ellipse
          cx="102"
          cy="67"
          rx="23"
          ry="8"
          transform="rotate(45 102 67)"
          fill="white"
        />
        <path d="M108 52c9-5 5-15 14-20M124 70c8-7 14 2 23-5" />
        <circle cx="142" cy="42" r="6" fill="#ff9c54" />
        <circle cx="104" cy="30" r="4" fill="#81bb51" />
        <circle cx="160" cy="58" r="4" fill="#1781eb" />
        <path d="m140 82 8-3 3 8-8 3zM126 22l7 4-4 7-7-4z" fill="#ffcf5c" />
        <path d="M48 44h11m-5.5-5.5v11M168 82h11m-5.5-5.5v11" />
      </>
    ),
  ],
  placement: [
    sky,
    ({ back, mark }) => (
      <>
        <path d="m47 68 41-44 51 4 58 63-57 16z" fill={back} stroke="none" />
        <path d="M91 40v-8a7 7 0 0 1 7-7h24a7 7 0 0 1 7 7v8" />
        <rect x="60" y="40" width="100" height="62" rx="8" fill={mark} />
        <path
          d="M60 64c30 13 70 13 100 0V48a8 8 0 0 0-8-8H68a8 8 0 0 0-8 8z"
          fill="white"
        />
        <rect x="102" y="66" width="16" height="14" rx="3" fill="#ffcf5c" />
        <path d="M40 42h11m-5.5-5.5v11M170 38h11m-5.5-5.5v11" />
      </>
    ),
  ],
  important: [
    red,
    ({ back, mark }) => (
      <>
        <path d="m45 82 35-60 52 6 62 50-50 28z" fill={back} stroke="none" />
        <path
          d="M99 27a10 10 0 0 1 18 0l40 63a9 9 0 0 1-8 13H67a9 9 0 0 1-8-13z"
          fill={mark}
        />
        <path d="M108 48v24" stroke="white" strokeWidth="7" />
        <circle cx="108" cy="87" r="4.5" fill="white" stroke="none" />
        <path d="m150 30 9-9m-3 23 13-2m-28-24 1-9" />
        <path d="M50 44h11m-5.5-5.5v11" />
      </>
    ),
  ],
  form: [
    purple,
    ({ back, mark }) => (
      <>
        <path d="m47 68 41-46 51 4 60 63-57 18z" fill={back} stroke="none" />
        <g transform="rotate(5 108 64)">
          <rect x="70" y="22" width="76" height="84" rx="6" fill="white" />
          <rect x="93" y="15" width="30" height="14" rx="4" fill="#20232b" />
          <rect x="81" y="42" width="10" height="10" rx="2" fill={mark} />
          <rect x="81" y="61" width="10" height="10" rx="2" fill={mark} />
          <rect x="81" y="80" width="10" height="10" rx="2" />
          <path d="M99 47h34m-34 19h26m-26 19h16" />
        </g>
        {pencil}
        <path d="M46 48h11m-5.5-5.5v11m128 22h11m-5.5-5.5v11" />
      </>
    ),
  ],
};

/** The flat colour a post's drawing stands on. */
export const postTile = (name: PostIconName) => ART[name][0].tile;

/** The exam paper in the yellow that exams have in the calendar. */
export const ExamArt = () => (
  <Drawing viewBox="30 8 178 106">{ART.exam[1](yellow)}</Drawing>
);

export function PostArt({ name }: { name: PostIconName }) {
  const [colours, art] = ART[name];
  return <Drawing viewBox="30 8 178 106">{art(colours)}</Drawing>;
}
