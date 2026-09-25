/**
 * What the evidence view shows, assembled from the committed reports (`sources.ts`).
 *
 * Rules this file keeps:
 *
 * - no figure is written here; every one is read from a report by `read.ts`;
 * - a row a report no longer has is dropped, never filled in from memory;
 * - the gaps are read from the reports too, in the reports' own words, so what we do not know is
 *   as visible as what we do.
 */
import after from '@reports/research/user-values-bind/after.json';
import before from '@reports/research/user-values-bind/before.json';
import { bullets, fact, figure, type Figure, type Statement } from './read';
import { ATTESTATION, BASELINE, ITERATION, SOURCES, VALUES } from './sources';

const keep = (rows: (Figure | null)[]): Figure[] => rows.filter((row): row is Figure => !!row);

// ---------------------------------------------------------------------------------------------
// How it was measured

export const HOW_MEASURED: Figure[] = keep([
  fact(BASELINE, 'Scenarios'),
  fact(BASELINE, 'Sites'),
  fact(BASELINE, 'Modes'),
  fact(BASELINE, 'Split'),
  fact(BASELINE, 'Edits'),
  fact(BASELINE, 'Checks'),
  fact(BASELINE, 'Runs done'),
  fact(BASELINE, 'Run time'),
]);

// ---------------------------------------------------------------------------------------------
// Does a design honour what the person stated?

export const HONOURED: Figure[] = keep([
  figure(ITERATION, 'Hard checks, the design'),
  figure(ITERATION, 'Hard checks, after the edit'),
  figure(ITERATION, 'Hard checks, held out, the design'),
  figure(ITERATION, 'Hard checks, held out, after the edit'),
  figure(ITERATION, 'Scenarios with every design check passing'),
  figure(ITERATION, 'Scenarios whose edit passes every hard check'),
  figure(ITERATION, 'Run errors'),
]);

// ---------------------------------------------------------------------------------------------
// What was broken, and what it does now

export const FIXED: Figure[] = keep([
  figure(ITERATION, 'Stated max height (cap)'),
  figure(ITERATION, 'Stated max height / storeys (tallest reaches it)'),
  figure(ITERATION, 'Stated open space'),
  figure(ITERATION, 'Contradiction surfaced'),
  figure(ITERATION, 'Edit applied'),
  figure(ITERATION, 'Edit: open space'),
  figure(ITERATION, 'Safety: heights present, the design'),
]);

// ---------------------------------------------------------------------------------------------
// The same four failures, on real sites, before and after

/** One design run twice — on the old engine and on this one — from the before/after study. */
export interface LiveCase {
  title: string;
  /** What the brief or the edit asked for. */
  asked: string;
  before: string;
  after: string;
  /** What the engine says holds it back, in its own words; empty when nothing does. */
  note: string;
  source: { path: string; line: string };
}

type Run = {
  fsi_target: number;
  fsi_source: string;
  fsi_achieved: number;
  height_max_target_m: number | null;
  height_max_source: string;
  height_max_m: number;
  block_side_m: number;
  corner_chamfer_m: number | null;
  types: Record<string, number>;
  brief: string;
  edit_summary: string;
  shortfall: string;
};
type Study = { kernel: string; seed: number; tag: string; runs: Record<string, Run> };

const AFTER = after as unknown as Study;
const BEFORE = before as unknown as Study;
const STUDY_PATH = 'docs/research/user-values-bind';

const n2 = (x: number) => x.toFixed(2);
const n0 = (x: number) => `${Math.round(x)}`;

function pair(key: string): { now: Run; then: Run } | null {
  const now = AFTER.runs[key];
  const then = BEFORE.runs[key];
  return now && then ? { now, then } : null;
}

function liveCase(
  key: string,
  title: string,
  read: (runs: { now: Run; then: Run }) => Omit<LiveCase, 'title' | 'source'>,
): LiveCase | null {
  const runs = pair(key);
  if (!runs) return null;
  return {
    title,
    ...read(runs),
    source: { path: `${STUDY_PATH}/{before,after}.json`, line: `runs["${key}"]` },
  };
}

const topType = (run: Run): string => {
  const [name, count] = Object.entries(run.types).sort((a, b) => b[1] - a[1])[0] ?? ['', 0];
  const total = Object.values(run.types).reduce((sum, c) => sum + c, 0) || 1;
  return `${name.replace(/_/g, ' ')} ${Math.round((100 * count) / total)}%`;
};

export const LIVE_CASES: LiveCase[] = [
  liveCase(
    'mumbai-demo/fsi7-towers/explore',
    'A brief that states FSI 7, Mumbai demo site',
    (r) => ({
      asked: `FSI ${n2(r.now.fsi_target)} (${r.now.fsi_source})`,
      before: `FSI ${n2(r.then.fsi_achieved)} built`,
      after: `FSI ${n2(r.now.fsi_achieved)} built`,
      note: r.now.shortfall,
    }),
  ),
  liveCase('generic/fsi7-towers/explore', 'The same brief on a 25 ha site with no code', (r) => ({
    asked: `FSI ${n2(r.now.fsi_target)} (${r.now.fsi_source})`,
    before: `FSI ${n2(r.then.fsi_achieved)} built`,
    after: `FSI ${n2(r.now.fsi_achieved)} built`,
    note: r.now.shortfall,
  })),
  liveCase('mumbai-demo/h200-fsi5/explore', '"Max height 200 m, FSI 5"', (r) => ({
    asked: `A ${n0(r.now.height_max_target_m ?? 0)} m cap (${r.now.height_max_source}), FSI ${n2(r.now.fsi_target)}`,
    before: `the cap read as ${n0(r.then.height_max_target_m ?? 0)} m; tallest ${n0(r.then.height_max_m)} m, FSI ${n2(r.then.fsi_achieved)}`,
    after: `tallest ${n0(r.now.height_max_m)} m, FSI ${n2(r.now.fsi_achieved)}`,
    note: r.now.shortfall,
  })),
  liveCase('mumbai-demo/barcelona/explore', '"Like Barcelona"', (r) => ({
    asked: 'The block form of the place, not just its density',
    before: `blocks ${n0(r.then.block_side_m)} m across, ${topType(r.then)}, no cut corners`,
    after: `blocks ${n0(r.now.block_side_m)} m across, ${topType(r.now)}, corners cut ${r.now.corner_chamfer_m ?? 0} m`,
    note: '',
  })),
  liveCase(
    'mumbai-demo/edit-fsi7-medieval/explore',
    'A chat edit on a finished design: "make it FSI 7"',
    (r) => ({
      asked: `FSI ${n2(r.now.fsi_target)} (${r.now.fsi_source}), asked after the design was made`,
      before: `FSI ${n2(r.then.fsi_achieved)} built (the edit did not reach the design)`,
      after: `FSI ${n2(r.now.fsi_achieved)} built`,
      note: r.now.shortfall,
    }),
  ),
].filter((row): row is LiveCase => !!row);

export const STUDY_STAMP = {
  kernel: AFTER.kernel,
  seed: AFTER.seed,
  runs: Object.keys(AFTER.runs).length,
  path: STUDY_PATH,
};

// ---------------------------------------------------------------------------------------------
// What we do not know

/** How well the engine matches an expectation no one stated — measured, and not good. */
export const ORACLE: Figure[] = keep([
  figure(ITERATION, 'Oracle checks, the design'),
  figure(ITERATION, 'Oracle checks, the edit'),
  figure(ITERATION, 'Edit: direction (more green, denser, ...)'),
]);

/** The gaps the before/after study found, in its own words. */
export const DESIGN_GAPS: Statement[] = bullets(VALUES, '## Gaps found');

/** What the attestation says it does not cover (measured vs modelled, and the missing layers). */
export const DATA_LIMITS: Statement[] = bullets(
  ATTESTATION,
  '## What this attestation is, and is not',
);

/** Where the datasets stand, from the attestation itself. */
export const DATA_STANDING: Statement[] = bullets(ATTESTATION, '## Where it applies');

export const SOURCE_LIST = SOURCES.map((source) => ({ path: source.path, what: source.what }));
