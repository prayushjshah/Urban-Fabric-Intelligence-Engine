import { createStore, useStore } from 'zustand';
import { api, ApiError, type DesignIntent, type OptionSummary, type OptionsPhase } from '@/api';

/**
 * Design options (US4) per project, kept outside React so a study keeps running while the gallery
 * is closed or the designer leaves the screen ("never block the UI"). Options arrive one by one;
 * the listing is re-read until the study is done, then it is ranked best first.
 */

export const OPTION_COUNTS = [10, 20, 50] as const;
export type OptionCount = (typeof OPTION_COUNTS)[number];

export interface OptionsState {
  jobId: string | null;
  /** The intent the options were made from. */
  intentId: string;
  requested: number;
  status: 'running' | 'done' | 'failed';
  phase: OptionsPhase;
  options: OptionSummary[];
  error: string | null;
}

interface OptionsStore {
  byProject: Record<string, OptionsState>;
}

export const optionsStore = createStore<OptionsStore>()(() => ({ byProject: {} }));

const set = (projectId: string, patch: Partial<OptionsState>) => {
  const current = optionsStore.getState().byProject[projectId];
  if (!current) return;
  optionsStore.setState((s) => ({
    byProject: { ...s.byProject, [projectId]: { ...current, ...patch } },
  }));
};

export const useOptions = (projectId: string) =>
  useStore(optionsStore, (s) => s.byProject[projectId]);

export const getOptionsState = (projectId: string) => optionsStore.getState().byProject[projectId];

const POLL_MS = api.mode === 'mock' ? 250 : 800;
const TERMINAL = new Set(['succeeded', 'failed', 'cancelled']);
const running = new Map<string, number>();

const messageFor = (error: unknown) =>
  error instanceof ApiError
    ? error.problem.message
    : 'Making options stopped unexpectedly. Your design is safe — try again.';

/** Start an options study for the working intent (replaces any earlier set for the project). */
export function startOptions(projectId: string, intent: DesignIntent, count: number): void {
  const token = (running.get(projectId) ?? 0) + 1;
  running.set(projectId, token);
  optionsStore.setState((s) => ({
    byProject: {
      ...s.byProject,
      [projectId]: {
        jobId: null,
        intentId: intent.id,
        requested: count,
        status: 'running',
        phase: 'exploring',
        options: [],
        error: null,
      },
    },
  }));
  const current = () => running.get(projectId) === token;

  const poll = async (jobId: string, failures = 0): Promise<void> => {
    if (!current()) return;
    try {
      const listing = await api.getOptions(jobId);
      if (!current()) return;
      const done = TERMINAL.has(listing.status);
      set(projectId, {
        options: listing.options,
        phase: listing.phase,
        status:
          listing.status === 'succeeded'
            ? 'done'
            : listing.status === 'running' || listing.status === 'queued'
              ? 'running'
              : 'failed',
        error:
          listing.status === 'failed' || listing.status === 'cancelled'
            ? 'Making options stopped partway through. The options so far are kept — try again for a full set.'
            : null,
      });
      if (!done) setTimeout(() => void poll(jobId), POLL_MS);
    } catch (error) {
      if (!current()) return;
      if (failures < 4) {
        setTimeout(() => void poll(jobId, failures + 1), POLL_MS * 2);
        return;
      }
      set(projectId, { status: 'failed', error: messageFor(error) });
    }
  };

  api
    .startGeneration(projectId, {
      intent_id: intent.id,
      n_variants: count,
      strategy: 'options',
    })
    .then(
      (job) => {
        if (!current()) return;
        set(projectId, { jobId: job.id });
        setTimeout(() => void poll(job.id), POLL_MS);
      },
      (error: unknown) => {
        if (current()) set(projectId, { status: 'failed', error: messageFor(error) });
      },
    );
}

/** Forget a project's options (tests). */
export function resetOptions(): void {
  running.clear();
  optionsStore.setState({ byProject: {} });
}
