import type { MouseEvent } from "react";
import { ArrowLeft, Search } from "lucide-react";
import { dateLabel, type Post, type Session } from "../lib/api";
import type { ReadingNode } from "../lib/audiences";
import { portalPaths } from "../lib/content-navigation";
import {
  updatePortalLocation,
  updatePortalParams,
} from "../lib/portal-location";
import {
  Due,
  NeedsResponse,
  nextStep,
  opening,
  plainClick,
} from "./announcements";
import { PageHeading } from "./interaction";
import { SavePolicyLibrary } from "./offline-policies";
import {
  categoryColours,
  inCategory,
  NO_CATEGORY,
  PolicyTiles,
} from "./policy-categories";
import { filterUpdates } from "./update-filters";

/** The first thing this reader still has to do on a policy, if anything. */
function nextRequest(post: Post) {
  if (!post.eligible || post.excused) return undefined;
  return post.requests.find((r) => !r.done && !r.closed);
}

function PolicyList({
  policies,
  openPost,
}: {
  policies: Post[];
  openPost: (id: number) => void;
}) {
  return (
    <ul className="policy-list">
      {policies.map((post) => {
        const next = nextRequest(post);
        return (
          <li key={post.id}>
            <a
              href={`${portalPaths.policy}?post=${post.id}`}
              onClick={(event) => plainClick(event, () => openPost(post.id))}
            >
              <span className="policy-title">{post.title}</span>
              {next ? (
                <span className="policy-due">
                  {next.kind === "confirm"
                    ? "Please confirm"
                    : "Please respond"}
                  {next.due && ` by ${dateLabel(next.due)}`}
                </span>
              ) : (
                <time dateTime={post.effective_at}>
                  {dateLabel(post.effective_at)}
                </time>
              )}
              <span className="policy-about">
                {!post.audience_keys.includes("college") && (
                  <strong>{post.audience}. </strong>
                )}
                {post.description || opening(post.body)}
              </span>
            </a>
          </li>
        );
      })}
    </ul>
  );
}

/** The square and name of a policy's category, as on its heading. */
function PolicyCategory({
  post,
  categories,
}: {
  post: Post;
  categories: Session["announcement_topics"];
}) {
  const category = categories.find(({ id }) => inCategory(post, id));
  return (
    <span className="response-category">
      <span
        className="policy-mark"
        style={{
          background: category
            ? categoryColours(categories)[category.id].mark
            : NO_CATEGORY,
        }}
      />
      {category?.label ?? "Other policies"}
    </span>
  );
}

/** Every policy that still needs this student, behind "See all". */
export function WaitingPolicies({
  policies,
  categories,
  openPost,
}: {
  policies: Post[];
  categories: Session["announcement_topics"];
  openPost: (id: number) => void;
}) {
  if (!policies.length) return null;
  return (
    <ul className="policy-list" aria-label="Needs your response">
      {policies.map((post) => (
        <li key={post.id}>
          <a
            href={`${portalPaths.policy}?post=${post.id}`}
            onClick={(event) => plainClick(event, () => openPost(post.id))}
          >
            <span className="policy-title">{post.title}</span>
            {post.due ? (
              <Due at={post.due} />
            ) : (
              <span className="policy-step">{nextStep(post)}</span>
            )}
            <PolicyCategory post={post} categories={categories} />
          </a>
        </li>
      ))}
    </ul>
  );
}

export function Policies({
  posts,
  waiting,
  categories,
  params,
  tree,
  offline,
  openPost,
  navigate,
}: {
  /** Every published post; the page keeps the policies. */
  posts: Post[];
  /** What this student still has to answer, soonest deadline first. */
  waiting: Post[];
  categories: Session["announcement_topics"];
  params: URLSearchParams;
  tree: ReadingNode[];
  offline: boolean;
  openPost: (id: number) => void;
  navigate: (event: MouseEvent<HTMLAnchorElement>) => void;
}) {
  const query = params.get("q") ?? "";
  const chosen = params.get("category");
  const category = categories.find(({ id }) => id === chosen);
  // Newest first, after whatever still needs this reader.
  const find = (words: string) =>
    filterUpdates(
      posts.filter((post) => post.kind === "policy"),
      new URLSearchParams({ q: words }),
      "policy",
      tree,
    ).sort((a, b) => Number(!!nextRequest(b)) - Number(!!nextRequest(a)));
  const policies = find("");
  const results = query.trim() ? find(query) : null;
  /** The next list may be far shorter, so it starts from the top. */
  const openList = (event: MouseEvent<HTMLAnchorElement>) => {
    navigate(event);
    if (event.defaultPrevented) window.scrollTo(0, 0);
  };
  const list = (rows: Post[]) => (
    <PolicyList policies={rows} openPost={openPost} />
  );

  const groups = categories.map(({ id, label }) => ({
    id,
    label,
    rows: policies.filter((post) => inCategory(post, id)),
  }));
  const other = policies.filter(
    (post) => !categories.some(({ id }) => inCategory(post, id)),
  );
  if (other.length)
    groups.push({ id: "", label: "Other policies", rows: other });

  const colours = categoryColours(categories);
  // Each category shows its newest few. One that is only slightly longer shows them all.
  const shown = groups.filter(({ rows }) => rows.length);
  const first = shown.length > 6 ? 3 : 5;

  return (
    <div className="policies">
      <PageHeading
        title="Policies"
        actions={
          <label className="search-box policy-search">
            <Search size={18} aria-hidden="true" />
            <input
              type="search"
              aria-label="Search policies"
              placeholder="Search policies"
              value={query}
              onChange={(event) =>
                updatePortalParams({ q: event.target.value }, true)
              }
            />
          </label>
        }
      />
      {results ? (
        <section aria-labelledby="policy-results">
          <div className="policy-heading">
            <h2 id="policy-results">Results</h2>
            <span className="count-label" role="status">
              {results.length} {results.length === 1 ? "policy" : "policies"}
            </span>
          </div>
          {results.length ? (
            list(results)
          ) : (
            <p className="muted">No policy matches “{query.trim()}”.</p>
          )}
        </section>
      ) : (
        <>
          <NeedsResponse
            posts={waiting}
            categoryOf={(post) => (
              <PolicyCategory post={post} categories={categories} />
            )}
            open={(post) => openPost(post.id)}
          />
          <PolicyTiles
            categories={categories}
            policies={policies}
            selected={category?.id}
            onNavigate={(event) => {
              const { href } = event.currentTarget;
              plainClick(event, () => updatePortalLocation(href));
            }}
          />
          {chosen ? (
            <section aria-labelledby="policy-category">
              <div className="policy-heading">
                <h2 id="policy-category">
                  {category && (
                    <span
                      className="policy-mark"
                      style={{ background: colours[category.id].mark }}
                    />
                  )}
                  {category?.label ?? "Category unavailable"}
                </h2>
                <a
                  className="text-button"
                  href={portalPaths.policy}
                  onClick={openList}
                >
                  <ArrowLeft size={17} aria-hidden="true" /> Show all policies
                </a>
              </div>
              {category &&
                (policies.some((post) => inCategory(post, category.id)) ? (
                  list(policies.filter((post) => inCategory(post, category.id)))
                ) : (
                  <p className="muted">No policies in {category.label} yet.</p>
                ))}
            </section>
          ) : policies.length ? (
            <div className="policy-groups">
              {shown.map(({ id, label, rows }) => {
                // Policies without a category have no page of their own, so they all show here.
                const cut = !!id && rows.length > first + 1;
                return (
                  <section key={id} aria-labelledby={`policies-${id}`}>
                    <div className="policy-heading">
                      <h2 id={`policies-${id}`}>
                        <span
                          className="policy-mark"
                          style={{
                            background: colours[id]?.mark ?? NO_CATEGORY,
                          }}
                        />
                        {label}
                      </h2>
                    </div>
                    {list(cut ? rows.slice(0, first) : rows)}
                    {cut && (
                      <a
                        className="text-button policy-more"
                        href={`${portalPaths.policy}?category=${encodeURIComponent(id)}`}
                        aria-label={`See all ${rows.length} in ${label}`}
                        onClick={openList}
                      >
                        See all {rows.length}
                      </a>
                    )}
                  </section>
                );
              })}
            </div>
          ) : (
            <p className="muted">No policies yet.</p>
          )}
        </>
      )}
      <SavePolicyLibrary offline={offline} />
    </div>
  );
}
