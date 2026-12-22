import type { GuestViews } from "../../lib/reports";

/** Views by people who were not signed in. They are never matched to students. */
export function GuestViewReport({
  data,
  revision,
  canExport,
}: {
  data: GuestViews;
  revision: number;
  canExport: boolean;
}) {
  const max = Math.max(1, ...data.daily.map((d) => d.views));
  return (
    <details className="report-more-details">
      <summary>
        Signed-out views: {data.total.toLocaleString("en-IN")}
        {!data.enabled && " (counting is off)"}
      </summary>
      <p>
        Nobody can be named here. These are page views, not people: reloading
        counts again, and browsers that ask not to be tracked are not counted.
      </p>
      <h4>Last 30 days, in UTC</h4>
      <div
        className="guest-view-chart"
        role="img"
        aria-label={`Signed-out views over the last 30 days: ${data.daily.reduce((sum, d) => sum + d.views, 0)}. Exact daily values are in the table below.`}
      >
        {data.daily.map((d) => (
          <div
            key={d.day}
            title={`${d.day}: ${d.views}`}
            className={d.views ? "has-views" : ""}
            style={{ height: `${Math.max(3, (d.views / max) * 100)}%` }}
          />
        ))}
      </div>
      <details className="guest-view-details">
        <summary>Daily signed-out views</summary>
        <div
          className="table-wrap"
          role="region"
          aria-label="Daily signed-out views"
          tabIndex={0}
        >
          <table>
            <thead>
              <tr>
                <th>Date in UTC</th>
                <th>Views</th>
              </tr>
            </thead>
            <tbody>
              {data.daily.map((d) => (
                <tr key={d.day}>
                  <td>{d.day}</td>
                  <td>{d.views}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      {data.first_day && (
        <p className="fine-print">
          First recorded day for this version: {data.first_day}.
        </p>
      )}
      {canExport && (
        <a className="button" href={`/api/export/views/${revision}`}>
          Download signed-out views
        </a>
      )}
    </details>
  );
}
