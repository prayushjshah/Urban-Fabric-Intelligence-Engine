/**
 * Reading numbers out of the committed reports.
 *
 * The evidence view must never contain a typed-in figure. Every number on it is read, at build
 * time, out of a report file that is committed to this repository — the same file a reader can
 * open. If a report changes, the number on the page changes with it; if a row the page asks for is
 * no longer in the report, nothing is shown for it (and `read.test.ts` fails, so it cannot pass
 * unnoticed).
 *
 * Nothing here interprets or rounds: a figure keeps the report's own wording, and carries the
 * exact line it came from as its provenance.
 */

/** A committed report, as text, with the repository path it lives at. */
export interface RawSource {
  /** Path in this repository, e.g. `docs/rnd/conformance-iteration-2026-09-23.md`. */
  path: string;
  text: string;
  /** What the file is, in one phrase, for the list of sources. */
  what: string;
}

/** Where a figure came from: the file, and the line of it that was read. */
export interface SourceRef {
  path: string;
  /** The line (or the key) the value was read from, unchanged apart from markdown emphasis. */
  line: string;
}

/** One number, as the report words it. */
export interface Figure {
  label: string;
  value: string;
  /** The same measurement before the work, when the report gives both; otherwise null. */
  before: string | null;
  source: SourceRef;
}

/** Markdown emphasis, code ticks and link syntax removed; whitespace collapsed. */
export function plain(text: string): string {
  return text
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/\*\*/g, '')
    .replace(/`/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

/** The cells of the first markdown table row whose first cell reads exactly `label`. */
export function tableRow(text: string, label: string): string[] | null {
  const wanted = plain(label).toLowerCase();
  for (const raw of text.split('\n')) {
    const line = raw.trim();
    if (!line.startsWith('|')) continue;
    const cells = line
      .replace(/^\|/, '')
      .replace(/\|$/, '')
      .split('|')
      .map((cell) => plain(cell));
    if ((cells[0] ?? '').toLowerCase() === wanted) return cells;
  }
  return null;
}

/**
 * One figure from a markdown table row. `value` and `before` are column numbers (0 is the label).
 * `null` when the report has no such row — the page then says nothing rather than guessing.
 */
export function figure(
  source: RawSource,
  label: string,
  { value = 2, before = 1 }: { value?: number; before?: number | null } = {},
): Figure | null {
  const cells = tableRow(source.text, label);
  const read = cells?.[value];
  if (!cells || !read) return null;
  const earlier = before === null ? null : (cells[before] ?? null);
  return {
    label: plain(label),
    value: read,
    before: earlier || null,
    source: { path: source.path, line: cells.map((c) => c).join(' | ') },
  };
}

/** One figure from a two-column table (`| Scenarios | 500 ... |`). */
export function fact(source: RawSource, label: string): Figure | null {
  return figure(source, label, { value: 1, before: null });
}

/** A statement read out of a report: a bulleted point, with its own wording kept. */
export interface Statement {
  /** The bullet's leading sentence (its bold lead where it has one). */
  headline: string;
  /** The rest of the bullet, as one paragraph. Empty when the bullet is a single sentence. */
  detail: string;
  source: SourceRef;
}

/**
 * The top-level bullets under a `## heading`, in order. A bullet may run over several lines, and
 * nested bullets are folded into their parent's detail, which is how these reports are written.
 */
export function bullets(source: RawSource, heading: string): Statement[] {
  const lines = source.text.split('\n');
  const start = lines.findIndex(
    (line) => plain(line).toLowerCase() === plain(heading).toLowerCase(),
  );
  if (start < 0) return [];
  const out: Statement[] = [];
  let current: string[] | null = null;
  const flush = () => {
    if (!current) return;
    const text = plain(current.join(' '));
    const [headline, detail] = splitHeadline(text);
    if (headline) out.push({ headline, detail, source: { path: source.path, line: text } });
    current = null;
  };
  for (const raw of lines.slice(start + 1)) {
    if (/^#{1,3} /.test(raw)) break; // the next heading ends the list
    if (/^- /.test(raw)) {
      flush();
      current = [raw.replace(/^- /, '')];
    } else if (current && raw.trim()) {
      current.push(raw.trim().replace(/^- /, ''));
    } else if (current && !raw.trim()) {
      // a blank line inside a bullet: keep reading, the reports wrap freely
    }
  }
  flush();
  return out;
}

/** "**Lead.** The rest." → ["Lead.", "The rest."]; a plain sentence → [sentence, ""]. */
function splitHeadline(text: string): [string, string] {
  const stop = text.search(/(?<=[.:])\s/);
  if (stop < 0) return [text, ''];
  return [text.slice(0, stop + 1).trim(), text.slice(stop + 1).trim()];
}
