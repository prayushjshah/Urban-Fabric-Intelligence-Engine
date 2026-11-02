import type { PingalaApi } from './client';
import { createLiveApi } from './live';
import { createMockApi, type MockApi } from './mock';

export type ApiMode = 'mock' | 'live';

export function resolveApiMode(value: string | undefined): ApiMode {
  return value === 'live' ? 'live' : 'mock';
}

const mode = resolveApiMode(import.meta.env.VITE_API_MODE);

const mockApi: MockApi | null = mode === 'mock' ? createMockApi() : null;

/** The app's API client, chosen by `VITE_API_MODE` (default `mock`). */
export const api: PingalaApi = mockApi ?? createLiveApi(import.meta.env.VITE_API_BASE_URL ?? '/v1');

/** True when the app runs on recorded results instead of the engine (the demo build). */
export const isDemoBuild = mode === 'mock';

/** Mock-only helpers (deep-link seeding). `null` in live mode. */
export const mock = mockApi;

export type { PingalaApi } from './client';
export * from './types';
export { GENERATION_STAGES, STAGE_COUNT, stageLabel } from './stages';
