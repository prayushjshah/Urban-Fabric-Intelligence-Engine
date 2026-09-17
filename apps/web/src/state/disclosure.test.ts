import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createDisclosureStore, storageKeyFor } from './disclosure';

describe('disclosure memory', () => {
  beforeEach(() => localStorage.clear());
  afterEach(() => vi.restoreAllMocks());

  it('is collapsed by default', () => {
    const store = createDisclosureStore('u1');
    expect(store.getState().isOpen('review.all-parameters')).toBe(false);
  });

  it('remembers expanded panels per user in localStorage', () => {
    const store = createDisclosureStore('u1');
    store.getState().setOpen('review.all-parameters', true);
    expect(store.getState().isOpen('review.all-parameters')).toBe(true);
    expect(JSON.parse(localStorage.getItem(storageKeyFor('u1'))!)).toEqual({
      'review.all-parameters': true,
    });

    // A fresh store (new session) for the same user restores it.
    expect(createDisclosureStore('u1').getState().isOpen('review.all-parameters')).toBe(true);
    // Another user does not see it.
    expect(createDisclosureStore('u2').getState().isOpen('review.all-parameters')).toBe(false);
  });

  it('forgets a panel when it is collapsed again', () => {
    const store = createDisclosureStore('u1');
    store.getState().setOpen('a', true);
    store.getState().setOpen('b', true);
    store.getState().setOpen('a', false);
    expect(store.getState().expanded).toEqual({ b: true });
  });

  it('switches users with load()', () => {
    createDisclosureStore('u2').getState().setOpen('export.formats', true);
    const store = createDisclosureStore('u1');
    store.getState().load('u2');
    expect(store.getState().userId).toBe('u2');
    expect(store.getState().isOpen('export.formats')).toBe(true);
  });

  it('ignores corrupt stored data', () => {
    localStorage.setItem(storageKeyFor('u1'), '{not json');
    expect(createDisclosureStore('u1').getState().expanded).toEqual({});
    localStorage.setItem(storageKeyFor('u1'), JSON.stringify({ a: 'yes' }));
    expect(createDisclosureStore('u1').getState().expanded).toEqual({});
  });

  it('keeps working in memory when storage throws', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('blocked');
    });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('quota');
    });
    const store = createDisclosureStore('u1');
    expect(() => store.getState().setOpen('x', true)).not.toThrow();
    expect(store.getState().isOpen('x')).toBe(true);
  });
});
