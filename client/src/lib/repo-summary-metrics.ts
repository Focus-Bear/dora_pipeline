// Display helpers for the repo summary page. The figures themselves come from
// repo_summary.py / qa_metrics.py; these put them into plain words, so a reader
// does not need to know the formula behind a tile.

export const NOT_AVAILABLE = "–";

// "158 fewer than 7 days ago", "12 more than 7 days ago" or "same as 7 days ago".
export function changeSince(current: number | null, earlier: number | null, daysAgo: number): string {
  if (current === null || earlier === null) return `no comparison with ${daysAgo} days ago`;
  const delta = current - earlier;
  if (delta === 0) return `same as ${daysAgo} days ago`;
  return `${Math.abs(delta)} ${delta < 0 ? "fewer" : "more"} than ${daysAgo} days ago`;
}

export function percent(part: number | null, whole: number | null): number | null {
  if (part === null || !whole) return null;
  return Math.round((100 * part) / whole);
}

// "out of 40 tested (13%) · prev 1 out of 30", under the count of fixes that failed QA.
export function failureDetail(
  failed: number | null,
  tested: number | null,
  failedPrev: number | null,
  testedPrev: number | null,
): string {
  const share = percent(failed, tested);
  const shareText = share === null ? "" : ` (${share}%)`;
  const previous = `prev ${failedPrev ?? NOT_AVAILABLE} out of ${testedPrev ?? NOT_AVAILABLE}`;
  return `out of ${tested ?? NOT_AVAILABLE} tested${shareText} · ${previous}`;
}

export type BacklogDirection = "shrank" | "grew" | "unchanged";

export interface BacklogChange {
  direction: BacklogDirection;
  headline: string;
}

// The product backlog's net change over the window, in words: "Backlog shrank by 158".
// `joined` issues entered the backlog and `left` issues were started or closed, so the
// backlog is smaller by however many more left than joined.
export function backlogChange(joined: number, left: number): BacklogChange {
  const net = joined - left;
  if (net < 0) return { direction: "shrank", headline: `Backlog shrank by ${-net}` };
  if (net > 0) return { direction: "grew", headline: `Backlog grew by ${net}` };
  return { direction: "unchanged", headline: "Backlog did not change" };
}

export function sumKnown(values: Array<number | null>): number | null {
  const known = values.filter((value): value is number => value !== null);
  return known.length === 0 ? null : known.reduce((total, value) => total + value, 0);
}
