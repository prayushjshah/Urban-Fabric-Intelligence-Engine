import { useCallback } from 'react';
import { createStore, useStore } from 'zustand';
import { readJson, writeJson } from './storage';

/**
 * Disclosure memory (T043, FR-008): which one-click panels a user has expanded.
 * Persisted per user in localStorage today; mirrors `User.preferences.disclosure_state`, which the
 * gateway will persist server-side later.
 */

export type DisclosureMap = Record<string, boolean>;

export interface DisclosureState {
  userId: string;
  expanded: DisclosureMap;
  /** Switch user; loads that user's remembered state. */
  load: (userId: string) => void;
  setOpen: (key: string, open: boolean) => void;
  isOpen: (key: string) => boolean;
  reset: () => void;
}

export const DISCLOSURE_STORAGE_PREFIX = 'pingala.disclosure.';
export const storageKeyFor = (userId: string) => `${DISCLOSURE_STORAGE_PREFIX}${userId}`;

const isDisclosureMap = (value: unknown): value is DisclosureMap =>
  typeof value === 'object' &&
  value !== null &&
  !Array.isArray(value) &&
  Object.values(value).every((v) => typeof v === 'boolean');

export function createDisclosureStore(initialUserId = 'anonymous') {
  return createStore<DisclosureState>()((set, get) => ({
    userId: initialUserId,
    expanded: readJson(storageKeyFor(initialUserId), isDisclosureMap) ?? {},
    load: (userId) =>
      set({ userId, expanded: readJson(storageKeyFor(userId), isDisclosureMap) ?? {} }),
    setOpen: (key, open) => {
      const { userId, expanded } = get();
      // Only expanded panels are remembered; collapsed is the default.
      const next = Object.fromEntries(Object.entries(expanded).filter(([k]) => k !== key));
      if (open) next[key] = true;
      set({ expanded: next });
      writeJson(storageKeyFor(userId), next);
    },
    isOpen: (key) => get().expanded[key] === true,
    reset: () => {
      set({ expanded: {} });
      writeJson(storageKeyFor(get().userId), {});
    },
  }));
}

export const disclosureStore = createDisclosureStore();

/** `[open, setOpen]` for a remembered disclosure panel. */
export function useDisclosure(key: string): [boolean, (open: boolean) => void] {
  const open = useStore(disclosureStore, (s) => s.expanded[key] === true);
  const setOpen = useCallback(
    (next: boolean) => disclosureStore.getState().setOpen(key, next),
    [key],
  );
  return [open, setOpen];
}
