import { useState, type CSSProperties, type MouseEvent } from "react";
import type { Post, Session } from "../lib/api";
import { portalPaths } from "../lib/content-navigation";
import { plural } from "../lib/reports";
import { Drawing } from "./drawing";

export function CategoryArt({ id, mark }: { id: string; mark: string }) {
  return (
    <Drawing viewBox="30 8 178 106">
      {id === "attendance" ? (
        <>
          <path
            d="M40 89 74 18l41 46 39-43 46 68z"
            fill="#acd2ff"
            stroke="none"
          />
          <g transform="rotate(-8 105 65)">
            <rect x="62" y="28" width="94" height="69" rx="5" fill="white" />
            <path d="M62 48h94M81 22v13m53-13v13M77 63h14m13 0h14m13 0h10M77 78h14m13 0h14" />
          </g>
          <circle cx="153" cy="82" r="20" fill="#1781eb" />
          <path d="m145 82 5 5 10-11" stroke="white" strokeWidth="3" />
          <path d="M42 55h11m-5-5v10m133 8h11m-5-5v10" />
        </>
      ) : id === "academic-integrity" ? (
        <>
          <path
            d="M51 79 107 18l53 14 31 48-66 31z"
            fill="#bee29c"
            stroke="none"
          />
          <path d="m79 25 70 11-12 63-70-11z" fill="white" />
          <path d="m93 43 41 7m-44 7 34 6m-37 9 22 4" />
          <path d="m113 88 47-50 9 9-48 49-12 4z" fill="#20232b" />
          <path d="m152 46 8 8" stroke="white" />
          <path d="m168 34 6-6 9 9-6 6-9-9z" fill="#81bb51" />
          <path d="M52 42h13m-6-6v12m119 35h11m-6-6v12" />
        </>
      ) : id === "exams-assessment" ? (
        <>
          <path
            d="m47 68 41-44 51 4 58 63-57 16z"
            fill="#ffc895"
            stroke="none"
          />
          <path d="m79 20 64 10-10 72-64-9z" fill="white" />
          <path d="m94 38 33 5m-39 12 7 1m9 2 20 3m-39 10 7 2m9 0 14 3" />
          <circle cx="153" cy="77" r="25" fill="#ff9c54" />
          <path d="M153 60v17l12 7" strokeWidth="3" />
          <path d="M56 55h9m-4-4v8m125-5h11m-5-6v11" />
        </>
      ) : id === "clubs" ? (
        <>
          <path
            d="m49 49 69-29 64 34-24 47-78 4z"
            fill="#e5d2ff"
            stroke="none"
          />
          <path
            d="M71 75c3-17 12-23 26-23s22 6 26 23zm46 9c4-17 13-23 26-23 14 0 22 6 25 23z"
            fill="white"
          />
          <circle cx="97" cy="43" r="12" fill="#a47ae5" />
          <circle cx="144" cy="50" r="12" fill="#20232b" />
          <path d="m61 39 4 6m116 15 5-5m-3 27 7 2M112 25l3-6" />
        </>
      ) : (
        <>
          <path d="m49 82 32-51 49-11 61 49-56 37z" fill={mark} stroke="none" />
          <path d="m76 47 48-12 24 46-48 13z" fill="white" />
          <path d="m107 35 54 9-7 56-53-10z" fill="#f5faff" />
          <path d="m117 55 31 5m-34 8 31 5m-33 8 18 3" />
          <path d="M62 58h10m-5-5v10m108 15h11m-6-6v12" />
        </>
      )}
    </Drawing>
  );
}

type Categories = Session["announcement_topics"];
type Colour = { tile: string; mark: string };

/** The tile and heading colours that go with each drawing. */
const DRAWN: Record<string, Colour> = {
  attendance: { tile: "#d8eaff", mark: "#8fc1ff" },
  "academic-integrity": { tile: "#e3f3d3", mark: "#a5d67a" },
  "exams-assessment": { tile: "#ffe8d1", mark: "#ffb070" },
  clubs: { tile: "#f0e6ff", mark: "#c9a6ff" },
};
/** Categories that staff add share one drawing, so they take turns with these. */
const ADDED: Colour[] = [
  { tile: "#ffe4ee", mark: "#ffaaca" },
  { tile: "#d5f4ef", mark: "#7fd6c8" },
  { tile: "#fdf1c7", mark: "#f0cf5c" },
  { tile: "#e4e9f2", mark: "#a9bad6" },
  { tile: "#ffe3dc", mark: "#ffab98" },
  { tile: "#dff0f8", mark: "#8dcbe8" },
];
export const NO_CATEGORY = "#a9bad6";

export function categoryColours(categories: Categories) {
  const added = categories.filter(({ id }) => !DRAWN[id]);
  return Object.fromEntries(
    categories.map((category) => [
      category.id,
      DRAWN[category.id] ?? ADDED[added.indexOf(category) % ADDED.length],
    ]),
  );
}

export const inCategory = (post: Post, id: string) =>
  post.topics.some((topic) => topic.id === id);

/** The first of the page's categories that a policy is in. */
export const categoryOf = (post: Post, categories: Categories) =>
  categories.find(({ id }) => inCategory(post, id));

export const categoryName = (post: Post, categories: Categories) =>
  categoryOf(post, categories)?.label ?? "Other policies";

export function policyColours(post: Post, categories: Categories): Colour {
  const category = categoryOf(post, categories);
  return category
    ? categoryColours(categories)[category.id]
    : { tile: "#e4e9f2", mark: NO_CATEGORY };
}

/** The drawing on the tile of a policy's category. */
export function PolicyArt({
  post,
  categories,
}: {
  post: Post;
  categories: Categories;
}) {
  return (
    <CategoryArt
      id={categoryOf(post, categories)?.id ?? ""}
      mark={policyColours(post, categories).mark}
    />
  );
}

/** A phone shows this many categories before it offers the rest. */
const ON_PHONES = 6;

/** Rows come out as even as they can: four tiles are never three and one. */
const columns = (count: number) => ({
  "--wide": count < 4 ? 3 : [5, 6, 9].includes(count) ? 3 : 4,
  "--middle": [1, 2, 4].includes(count) ? 2 : 3,
});

/** One coloured tile per category. The chosen tile leads back to every policy. */
export function PolicyTiles({
  categories,
  policies,
  selected,
  onNavigate,
}: {
  categories: Categories;
  policies: Post[];
  selected?: string;
  onNavigate: (event: MouseEvent<HTMLAnchorElement>) => void;
}) {
  const [opened, setOpened] = useState(false);
  if (!categories.length) return null;
  const colours = categoryColours(categories);
  const all =
    opened ||
    categories.length <= ON_PHONES ||
    categories.findIndex(({ id }) => id === selected) >= ON_PHONES;
  return (
    <div className="policy-tiles">
      <ul
        className={all ? undefined : "some"}
        style={columns(categories.length) as CSSProperties}
      >
        {categories.map(({ id, label }) => {
          const count = policies.filter((post) => inCategory(post, id)).length;
          return (
            <li key={id}>
              <a
                className="policy-tile"
                style={{ background: colours[id].tile }}
                href={
                  id === selected
                    ? portalPaths.policy
                    : `${portalPaths.policy}?category=${encodeURIComponent(id)}`
                }
                aria-current={id === selected ? "true" : undefined}
                onClick={onNavigate}
              >
                <CategoryArt id={id} mark={colours[id].mark} />
                <span>
                  <strong>{label}</strong>
                  <small>
                    {count
                      ? plural(count, "policy", "policies")
                      : "No policies yet"}
                  </small>
                </span>
              </a>
            </li>
          );
        })}
      </ul>
      {!all && (
        <button
          type="button"
          className="text-button"
          onClick={() => setOpened(true)}
        >
          Show all {categories.length} categories
        </button>
      )}
    </div>
  );
}
