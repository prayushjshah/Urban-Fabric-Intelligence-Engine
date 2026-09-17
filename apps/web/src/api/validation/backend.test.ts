import { describe, expect, it } from 'vitest';
import { ApiError } from '../types';
import { createValidationBackend, LEASE_MS, MAX_REVIEWERS, type ValidationUser } from './backend';
import { LAYERS } from './layers';

const NASHIK = 'nashik-gangapur-v1';
const KASBA = 'pune-kasba-12-v1';
const DADAR = 'mumbai-dadar-4-v3';
const KHADIA = 'ahmedabad-khadia-v1';

const person = (id: string, ...capabilities: ValidationUser['capabilities']): ValidationUser => ({
  id,
  name: id.toUpperCase(),
  capabilities,
});
const meera = person('meera', 'validator', 'data_admin');
const rohan = person('rohan', 'validator');
const asha = person('asha');

function memoryStorage() {
  const map = new Map<string, string>();
  return {
    getItem: (k: string) => map.get(k) ?? null,
    setItem: (k: string, v: string) => void map.set(k, v),
  };
}

function setup() {
  let clock = Date.parse('2026-09-17T10:00:00Z');
  const backend = createValidationBackend({ storage: memoryStorage(), now: () => clock });
  return { backend, tick: (ms: number) => (clock += ms) };
}

const code = (fn: () => unknown) => {
  try {
    fn();
  } catch (e) {
    if (e instanceof ApiError) return { code: e.problem.code, message: e.problem.message };
    throw e;
  }
  throw new Error('expected a problem');
};

/** Review every layer of an area as `user`: decide on flags, mark each layer reviewed. */
function reviewAllLayers(
  backend: ReturnType<typeof setup>['backend'],
  user: ValidationUser,
  id: string,
) {
  for (const layer of LAYERS) {
    backend.claim(user, id, layer);
    const { items } = backend.items(user, id, layer);
    const flagged = items.filter((i) => i.flags.length && !i.resolution);
    if (flagged.length) {
      backend.action(user, id, { layer, item_ids: flagged.map((i) => i.id), action: 'accept' });
    }
    backend.complete(user, id, layer);
  }
}

describe('mock validation backend', () => {
  it('hides everything from people without the validator capability', () => {
    const { backend } = setup();
    expect(code(() => backend.queue(asha)).code).toBe('NOT_FOUND');
    expect(code(() => backend.area(asha, NASHIK)).code).toBe('NOT_FOUND');
    expect(code(() => backend.settings(rohan)).code).toBe('NOT_FOUND');
  });

  it('orders the queue by projects waiting, then age, with flag counts', () => {
    const { backend } = setup();
    const { areas } = backend.queue(meera);
    expect(areas.map((a) => a.area_version_id)).toEqual([NASHIK, KASBA, KHADIA, DADAR]);
    const nashik = areas[0]!;
    expect(nashik.flags_by_layer).toEqual({ streets: 3, buildings: 4, land_use: 1, code: 1 });
    expect(nashik).toMatchObject({ projects_waiting: 2, reviews_done: 0, reviews_required: 2 });
    expect(areas.find((a) => a.area_version_id === DADAR)).toMatchObject({
      reviewers: MAX_REVIEWERS,
      can_review: false,
    });
  });

  it('lists flagged items first with plain messages and estimated values', () => {
    const { backend } = setup();
    const { items } = backend.items(meera, NASHIK, 'buildings');
    const firstPlain = items.findIndex((i) => i.flags.length === 0);
    expect(items.slice(0, firstPlain).every((i) => i.flags.length > 0)).toBe(true);
    expect(items.slice(firstPlain).every((i) => i.flags.length === 0)).toBe(true);
    expect(items.some((i) => i.value.estimated && i.value.unit === 'floors')).toBe(true);
    const streets = backend.items(meera, NASHIK, 'streets').items;
    expect(streets[0]!.flags[0]!.message).toBe(
      'Width tag 6 m conflicts with sidewalks 14 m apart.',
    );
  });

  it('needs the layer lease to act, and shows who holds it', () => {
    const { backend, tick } = setup();
    expect(
      code(() =>
        backend.action(meera, NASHIK, { layer: 'streets', item_ids: ['s-n3'], action: 'accept' }),
      ).code,
    ).toBe('CONFLICT');
    backend.claim(meera, NASHIK, 'streets');
    const taken = code(() => backend.claim(rohan, NASHIK, 'streets'));
    expect(taken.message).toMatch(/MEERA is reviewing Streets until/);
    // Seeded: another validator holds Buildings in Khadia.
    expect(code(() => backend.claim(meera, KHADIA, 'buildings')).message).toMatch(/Anil Joshi/);
    tick(LEASE_MS + 1);
    expect(backend.claim(rohan, NASHIK, 'streets').holder.id).toBe('rohan');
  });

  it('records corrections with before and after values in the history', () => {
    const { backend } = setup();
    backend.claim(meera, NASHIK, 'streets');
    backend.action(meera, NASHIK, {
      layer: 'streets',
      item_ids: ['s-n3'],
      action: 'correct',
      after: { width_m: 12 },
      reason: 'Measured between sidewalks',
    });
    const item = backend.items(meera, NASHIK, 'streets').items.find((i) => i.id === 's-n3')!;
    expect(item.value.value).toBe(12);
    expect(item.resolution).toMatchObject({ action: 'correct', value: 12 });
    const [latest] = backend.history(meera, NASHIK);
    expect(latest).toMatchObject({
      before: '6 m',
      after: '12 m',
      reason: 'Measured between sidewalks',
    });
    expect(
      code(() =>
        backend.action(meera, NASHIK, {
          layer: 'streets',
          item_ids: ['s-n1'],
          action: 'correct',
          after: { width_m: 900 },
        }),
      ).code,
    ).toBe('VALIDATION_FAILED');
  });

  it('will not mark a layer reviewed or approve while flags or layers are open', () => {
    const { backend } = setup();
    backend.claim(meera, NASHIK, 'streets');
    expect(code(() => backend.complete(meera, NASHIK, 'streets')).message).toMatch(
      /3 flagged items still need a decision/,
    );
    expect(code(() => backend.review(meera, NASHIK, { outcome: 'approved' })).message).toMatch(
      /Mark every layer reviewed/,
    );
  });

  it('merges only after approvals from distinct validators reach the required reviews', () => {
    const { backend } = setup();
    reviewAllLayers(backend, meera, NASHIK);
    const first = backend.review(meera, NASHIK, { outcome: 'approved' });
    expect(first).toMatchObject({ merged: false, status: 'awaiting_reviews' });
    // The same validator never counts twice.
    expect(code(() => backend.review(meera, NASHIK, { outcome: 'approved' })).message).toMatch(
      /different validator/,
    );
    expect(backend.area(rohan, NASHIK).my_role).toBe('later_review');
    const second = backend.review(rohan, NASHIK, { outcome: 'approved' });
    expect(second).toMatchObject({ merged: true, status: 'merged' });
    expect(backend.designerStatus('nashik-gangapur').status).toBe('verified');
    expect(backend.queue(meera).areas.map((a) => a.area_version_id)).not.toContain(NASHIK);
  });

  it('respects a higher required review count set by a data admin', () => {
    const { backend } = setup();
    expect(code(() => backend.updateSettings(meera, { required_reviews: 6 })).code).toBe(
      'VALIDATION_FAILED',
    );
    expect(backend.updateSettings(meera, { required_reviews: 3 }).required_reviews).toBe(3);
    const kasba = backend.review(rohan, KASBA, { outcome: 'approved' });
    expect(kasba).toMatchObject({ merged: false });
    const third = person('third', 'validator');
    expect(backend.review(third, KASBA, { outcome: 'approved' })).toMatchObject({ merged: true });
  });

  it('refuses a sixth reviewer: the review panel is full', () => {
    const { backend } = setup();
    expect(backend.area(meera, DADAR).my_role).toBe('panel_full');
    expect(code(() => backend.claim(meera, DADAR, 'streets')).message).toMatch(
      /panel for this area is full/,
    );
    expect(code(() => backend.review(meera, DADAR, { outcome: 'approved' })).message).toMatch(
      /panel for this area is full/,
    );
  });

  it('returns an area to review when anyone flags a problem, keeping item decisions', () => {
    const { backend } = setup();
    backend.claim(rohan, KASBA, 'streets');
    expect(code(() => backend.review(rohan, KASBA, { outcome: 'flagged' })).code).toBe(
      'VALIDATION_FAILED',
    );
    const flagged = backend.review(rohan, KASBA, {
      outcome: 'flagged',
      notes: 'Garden reservation boundary is wrong',
    });
    expect(flagged).toMatchObject({ merged: false, status: 'returned' });
    const area = backend.area(meera, KASBA);
    expect(area).toMatchObject({
      status: 'returned',
      number: 2,
      reviews: [],
      my_role: 'first_review',
    });
    expect(
      backend.items(meera, KASBA, 'land_use').items.find((i) => i.id === 'lu-3')?.resolution,
    ).not.toBeNull();
    expect(backend.history(meera, KASBA)[0]).toMatchObject({
      reason: 'Garden reservation boundary is wrong',
    });
    expect(backend.designerStatus('pune-kasba-12').status).toBe('returned_to_review');
  });
});
