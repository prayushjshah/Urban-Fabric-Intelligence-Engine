import { createStore, useStore } from 'zustand';
import { readJson, writeJson } from './storage';

export type ThemePreference = 'system' | 'light' | 'dark';
export type Units = 'metric' | 'imperial';

interface Preferences {
  theme: ThemePreference;
  units: Units;
}

interface PreferencesState extends Preferences {
  setTheme: (theme: ThemePreference) => void;
  setUnits: (units: Units) => void;
}

const KEY = 'pingala.preferences';

const isPreferences = (v: unknown): v is Preferences =>
  typeof v === 'object' &&
  v !== null &&
  ['system', 'light', 'dark'].includes((v as Preferences).theme) &&
  ['metric', 'imperial'].includes((v as Preferences).units);

export function applyTheme(theme: ThemePreference): void {
  if (typeof document === 'undefined') return;
  if (theme === 'system') delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
}

const initial: Preferences = readJson(KEY, isPreferences) ?? { theme: 'system', units: 'metric' };

export const preferencesStore = createStore<PreferencesState>()((set, get) => ({
  ...initial,
  setTheme: (theme) => {
    set({ theme });
    applyTheme(theme);
    writeJson(KEY, { theme, units: get().units });
  },
  setUnits: (units) => {
    set({ units });
    writeJson(KEY, { theme: get().theme, units });
  },
}));

export const usePreferences = <T>(selector: (s: PreferencesState) => T) =>
  useStore(preferencesStore, selector);
