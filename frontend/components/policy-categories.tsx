import type { MouseEvent } from "react";
import type { Session } from "../lib/api";
import { ChevronRight } from "lucide-react";

function CategoryArt({ id }: { id: string }) {
  return (
    <svg
      viewBox="0 0 240 124"
      fill="none"
      aria-hidden="true"
      focusable="false"
      stroke="#20232b"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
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
          <path
            d="m49 82 32-51 49-11 61 49-56 37z"
            fill="#bddaf7"
            stroke="none"
          />
          <path d="m76 47 48-12 24 46-48 13z" fill="white" />
          <path d="m107 35 54 9-7 56-53-10z" fill="#f5faff" />
          <path d="m117 55 31 5m-34 8 31 5m-33 8 18 3" />
          <path d="M62 58h10m-5-5v10m108 15h11m-6-6v12" />
        </>
      )}
    </svg>
  );
}

export function PolicyCategories({
  categories,
  onNavigate,
}: {
  categories: Session["announcement_topics"];
  onNavigate: (event: MouseEvent<HTMLAnchorElement>) => void;
}) {
  if (!categories.length) return null;
  return (
    <section
      className="policy-categories"
      aria-labelledby="policy-categories-title"
    >
      <h2 id="policy-categories-title">Browse by category</h2>
      <div className="policy-category-grid">
        {categories.map((category) => (
          <a
            className="policy-category-card"
            key={category.id}
            href={`/policies?category=${encodeURIComponent(category.id)}`}
            onClick={onNavigate}
          >
            <CategoryArt id={category.id} />
            <span>
              {category.label}
              <ChevronRight size={17} aria-hidden="true" />
            </span>
          </a>
        ))}
      </div>
    </section>
  );
}
