import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fixtures } from '@/api/fixtures';
import { createMockApi } from '@/api/mock';
import { applyValuePatch } from '@/api/valuePatch';
import type { DesignIntent } from '@/api';
import {
  floorsOf,
  formatFsi,
  formatHeight,
  formatPct,
  parseNumber,
  parsePct,
  placeName,
  provenanceHint,
  readRows,
  typologyLabel,
} from './valueRows';

const row = (intent: DesignIntent, key: string) => {
  const found = readRows(intent).find((r) => r.key === key);
  if (!found) throw new Error(`no ${key} row`);
  return found;
};

const withUses = (intent: DesignIntent): DesignIntent => {
  const prov = { source: 'data' as const };
  intent.uses = {
    shares: {
      residential: { value: 0.8, unit: 'share', provenance: prov },
      commercial: { value: 0.15, unit: 'share', provenance: prov },
      civic: { value: 0.05, unit: 'share', provenance: prov },
    },
  };
  return intent;
};

describe('Review read values: formatting', () => {
  it('shows FSI with one or two decimals', () => {
    expect(formatFsi(7)).toBe('7.0');
    expect(formatFsi(2.3)).toBe('2.3');
    expect(formatFsi(2.345)).toBe('2.35');
  });

  it('shows tallest in metres with floors at about 3.2 m each', () => {
    expect(floorsOf(200)).toBe(63);
    expect(floorsOf(2)).toBe(1);
    expect(formatHeight(24)).toBe('24 m (about 8 floors)');
    expect(formatHeight(3)).toBe('3 m (about 1 floor)');
  });

  it('shows shares as percent', () => {
    expect(formatPct(0.09)).toBe('9%');
    expect(formatPct(0.155)).toBe('16%');
  });

  it('names typologies in plain words, auto when absent', () => {
    expect(typologyLabel('closed_perimeter_block')).toBe('Closed perimeter blocks');
    expect(typologyLabel('mixed')).toBe('Two best-fitting side by side (mixed)');
    expect(typologyLabel(undefined)).toBe('Chosen per block (auto)');
    expect(typologyLabel('informal_organic')).toBe('Fine-grain organic fabric');
  });

  it('says where a value came from', () => {
    const precedents = [{ sample_id: 'b', name: 'Barcelona — Eixample', similarity: 1, weight: 1 }];
    expect(provenanceHint({ source: 'user' })).toBe('from your brief');
    expect(provenanceHint({ source: 'user', user_ref: { user_id: 'u' } })).toBe('set by you');
    expect(
      provenanceHint({
        source: 'user',
        user_ref: { user_id: 'u' },
        note: 'The brief states the target FSI.',
      }),
    ).toBe('from your brief');
    expect(
      provenanceHint(
        {
          source: 'precedent',
          precedent_refs: [
            { sample_id: 'x', weight: 0.2 },
            { sample_id: 'b', weight: 0.8 },
          ],
        },
        precedents,
      ),
    ).toBe('from Eixample, Barcelona');
    expect(provenanceHint({ source: 'precedent', precedent_refs: [] }, precedents)).toBe(
      'from data',
    );
    expect(provenanceHint({ source: 'data' })).toBe('from data');
    expect(provenanceHint({ source: 'code' })).toBe('from the building rules');
    expect(placeName('Siena')).toBe('Siena');
  });

  it('lists the read values of an intent, uses only when present', () => {
    const intent = fixtures.intent.awaitingReview();
    expect(readRows(intent).map((r) => r.key)).toEqual(['fsi', 'height', 'blocks', 'open', 'car']);
    expect(row(intent, 'fsi').value).toBe('2.3');
    expect(row(intent, 'blocks').value).toBe('chosen per block (auto) · 900–4,800 m²');
    expect(row(intent, 'car').value).toBe('limited');
    expect(row(withUses(intent), 'uses').value).toBe('80% homes · 15% commercial · 5% civic');
  });

  it('adds chamfered corners and superblocks to the blocks row when present', () => {
    const intent = fixtures.intent.awaitingReview();
    intent.blocks.size_min.value = 12000;
    intent.blocks.size_max.value = 12000;
    const newer = intent as unknown as {
      blocks: Record<string, unknown>;
      network: Record<string, unknown>;
    };
    newer.blocks.corner_chamfer_m = 20;
    newer.network.superblock = { value: 3 };
    expect(row(intent, 'blocks').value).toBe(
      'chosen per block (auto) · about 12,000 m² · chamfered corners ~20 m · superblocks of 3 × 3',
    );
  });
});

describe('Review read values: parsing and patches', () => {
  it('parses typed numbers and percents, clamped to the range', () => {
    expect(parseNumber('7', 0.1, 10)).toBe(7);
    expect(parseNumber('1,200 m²', 200, 40000)).toBe(1200);
    expect(parseNumber('12', 0.1, 10)).toBe(10);
    expect(parseNumber('', 0, 1)).toBeNull();
    expect(parseNumber('abc', 0, 1)).toBeNull();
    expect(parsePct('9%', 0, 0.9)).toBe(0.09);
    expect(parsePct('95', 0, 0.9)).toBe(0.9);
  });

  it('builds the replace ops for each row, nothing when unchanged', () => {
    const intent = withUses(fixtures.intent.awaitingReview());
    expect(row(intent, 'fsi').toPatch({ fsi: '7' })).toEqual([
      { op: 'replace', path: '/massing/fsi_target/value', value: 7 },
    ]);
    expect(row(intent, 'fsi').toPatch({ fsi: '2.3' })).toBeNull();
    expect(row(intent, 'height').toPatch({ height: '200' })).toEqual([
      { op: 'replace', path: '/massing/height_max/value', value: 200 },
    ]);
    expect(
      row(intent, 'blocks').toPatch({ typology: 'closed_perimeter_block', size: '12000' }),
    ).toEqual([
      { op: 'replace', path: '/blocks/typology/value', value: 'closed_perimeter_block' },
      { op: 'replace', path: '/blocks/size_max/value', value: 12000 },
      { op: 'replace', path: '/blocks/size_min/value', value: 12000 },
    ]);
    expect(row(intent, 'open').toPatch({ open: '9' })).toEqual([
      { op: 'replace', path: '/open_space/ratio/value', value: 0.09 },
    ]);
    expect(row(intent, 'car').toPatch({ car: 'full' })).toEqual([
      { op: 'replace', path: '/mobility/car_access_level/value', value: 'full' },
    ]);
    expect(row(intent, 'uses').toPatch({ commercial: '30', civic: '5' })).toEqual([
      { op: 'replace', path: '/uses/shares/commercial/value', value: 0.3 },
    ]);
  });

  it('applies value patches with user provenance; residential takes the rest', () => {
    const intent = withUses(fixtures.intent.awaitingReview());
    const prov = { source: 'user' as const, user_ref: { user_id: 'u' } };
    const changed = applyValuePatch(
      intent,
      [
        { op: 'replace', path: '/blocks/typology/value', value: 'slab' },
        { op: 'replace', path: '/uses/shares/commercial/value', value: 0.3 },
      ],
      prov,
    );
    expect(changed).toHaveLength(2);
    expect(intent.blocks.typology).toEqual({ value: 'slab', provenance: prov });
    expect(intent.uses?.shares.residential.value).toBe(0.65);
    expect(row(intent, 'blocks').hint).toBe('set by you');
  });
});

describe('mock API: Review value patches', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('sets the value with user provenance in the child intent', async () => {
    const api = createMockApi();
    const seeded = api.seedJourney('p', { confirmed: false, withVariant: false });
    const pending = api.editIntent(seeded.intent.id, {
      patch: [{ op: 'replace', path: '/massing/fsi_target/value', value: 7 }],
    });
    await vi.runAllTimersAsync();
    const child = (await pending) as DesignIntent;
    expect(child.parent_intent_id).toBe(seeded.intent.id);
    expect(child.massing.fsi_target.value).toBe(7);
    expect(child.massing.fsi_target.provenance).toMatchObject({
      source: 'user',
      note: 'Changed on Review.',
    });
    expect(child.massing.fsi_target.provenance.user_ref?.user_id).toBeTruthy();
    expect(child.change_summary).toMatch(/FSI\) set to 7/);
  });
});
