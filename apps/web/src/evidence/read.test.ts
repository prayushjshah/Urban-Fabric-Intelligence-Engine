import { describe, expect, it } from 'vitest';
import {
  DATA_LIMITS,
  DESIGN_GAPS,
  FIXED,
  HONOURED,
  HOW_MEASURED,
  LIVE_CASES,
  ORACLE,
  STUDY_STAMP,
} from './evidence';
import { bullets, figure, plain, tableRow } from './read';
import { ITERATION, SOURCES } from './sources';

/**
 * These tests are the guarantee behind the evidence view: every number on it is read out of a
 * committed report. If a report is edited so a row disappears, the figure disappears too — and
 * this suite fails, so it cannot pass unnoticed.
 */

describe('reading a report', () => {
  it('strips markdown without changing the words', () => {
    expect(plain('| Hard checks, **held out**, the design |')).toBe(
      '| Hard checks, held out, the design |',
    );
    expect(plain('see [the spec](conformance-spec.md#checks)')).toBe('see the spec');
  });

  it('finds a table row by its first cell, and nothing else', () => {
    expect(tableRow(ITERATION.text, 'Run errors')).toEqual(['Run errors', '1', '0']);
    expect(tableRow(ITERATION.text, 'Rows we never wrote')).toBeNull();
  });

  it('gives nothing rather than a guess when the row is gone', () => {
    expect(figure(ITERATION, 'A row that is not in the report')).toBeNull();
    expect(figure({ ...ITERATION, text: '' }, 'Run errors')).toBeNull();
  });

  it('carries the line it read as provenance', () => {
    const row = figure(ITERATION, 'Hard checks, the design');
    expect(row?.source.path).toBe('docs/rnd/conformance-iteration-2026-09-23.md');
    expect(row?.source.line).toContain(row?.value ?? 'x');
    expect(ITERATION.text).toContain(row?.value ?? 'x');
  });

  it('reads the bullets under a heading in the report order', () => {
    const found = bullets(ITERATION, '### What is left, in full');
    expect(found.length).toBeGreaterThanOrEqual(3);
    expect(found[0]?.headline).toContain('54 direction checks');
    expect(bullets(ITERATION, '## A heading the report does not have')).toEqual([]);
  });
});

describe('what the evidence view shows', () => {
  it('reads the honoured-values figures from the run report', () => {
    const byLabel = new Map(HONOURED.map((row) => [row.label, row]));
    expect(byLabel.get('Hard checks, the design')?.value).toBe('99.9% (2,273/2,276)');
    expect(byLabel.get('Hard checks, the design')?.before).toBe('97.5% (2,213/2,270)');
    expect(byLabel.get('Hard checks, after the edit')?.value).toBe('97.2% (2,829/2,909)');
    expect(byLabel.get('Hard checks, held out, the design')?.value).toBe('100.0% (454/454)');
    expect(byLabel.get('Run errors')?.value).toBe('0');
    expect(HONOURED).toHaveLength(7);
  });

  it('reads the before/after on what was broken', () => {
    const byLabel = new Map(FIXED.map((row) => [row.label, row]));
    expect(byLabel.get('Stated max height (cap)')).toMatchObject({
      before: '76.3% (45/59)',
      value: '100% (59/59)',
    });
    expect(byLabel.get('Edit applied')).toMatchObject({
      before: '65.1% (325/499)',
      value: '95.8% (479/500)',
    });
    expect(byLabel.get('Stated open space')).toMatchObject({
      before: '67.1% (47/70)',
      value: '97.1% (68/70)',
    });
    expect(FIXED).toHaveLength(7);
  });

  it('reads how the run was set up', () => {
    const byLabel = new Map(HOW_MEASURED.map((row) => [row.label, row]));
    expect(byLabel.get('Scenarios')?.value).toContain('500');
    expect(byLabel.get('Run time')?.value).toContain('CPU-hours');
    expect(HOW_MEASURED).toHaveLength(8);
  });

  it('reads the four live cases from the before/after study, not from prose', () => {
    expect(STUDY_STAMP).toMatchObject({ kernel: '0.9.0', seed: 1 });
    const titles = LIVE_CASES.map((c) => c.title);
    expect(titles).toContain('A brief that states FSI 7, Mumbai demo site');
    const fsi7 = LIVE_CASES.find((c) => c.title.startsWith('A brief that states FSI 7'));
    expect(fsi7?.before).toBe('FSI 1.87 built');
    expect(fsi7?.after).toBe('FSI 6.81 built');
    expect(fsi7?.note).toContain('You stated FSI 7');

    const h200 = LIVE_CASES.find((c) => c.title.includes('200 m'));
    expect(h200?.asked).toContain('200 m cap (user)');
    expect(h200?.before).toContain('33 m');

    const barcelona = LIVE_CASES.find((c) => c.title.includes('Barcelona'));
    expect(barcelona?.before).toContain('closed perimeter');
    expect(barcelona?.after).toContain('corners cut 19.7 m');

    const edit = LIVE_CASES.find((c) => c.title.includes('chat edit'));
    expect(edit?.before).toBe('FSI 2.18 built (the edit did not reach the design)');
    expect(edit?.after).toBe('FSI 6.99 built');
  });

  it('shows what we do not know, from the reports', () => {
    expect(ORACLE.map((row) => row.label)).toContain('Oracle checks, the design');
    expect(ORACLE.find((r) => r.label === 'Oracle checks, the design')?.value).toContain('50.7%');
    expect(DESIGN_GAPS.length).toBeGreaterThanOrEqual(6);
    expect(DESIGN_GAPS.map((s) => s.headline).join(' ')).toContain('plates, not slender towers');
    expect(DATA_LIMITS.length).toBeGreaterThanOrEqual(3);
    const limits = DATA_LIMITS.map((s) => `${s.headline} ${s.detail}`).join(' ');
    expect(limits).toContain('26,738 buildings');
    expect(limits).toContain('about 1% are measured');
    expect(limits).toContain('population, sale rates, climate, terrain, sun and wind');
  });

  it('never shows a figure that is not in one of the listed sources', () => {
    const paths = new Set(SOURCES.map((s) => s.path));
    for (const row of [...HONOURED, ...FIXED, ...HOW_MEASURED, ...ORACLE]) {
      expect(paths.has(row.source.path)).toBe(true);
      // the value appears verbatim in the file it claims to come from
      const source = SOURCES.find((s) => s.path === row.source.path);
      expect(plain(source?.text ?? '')).toContain(row.value);
    }
  });
});
