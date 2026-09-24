import {
  api,
  ApiError,
  type DesignIntent,
  type DesignVariant,
  type Job,
  type ProjectEvent,
} from '@/api';
import { getJourney, sendJourney } from './store';

/**
 * Runs generation jobs outside React so a job keeps going when the user leaves the screen
 * (ui-disclosure.md: "never block the UI — user can leave and return") and survives remounts.
 */

export class CancelledError extends Error {
  constructor() {
    super('cancelled');
    this.name = 'CancelledError';
  }
}

export const messageFor = (error: unknown) =>
  error instanceof ApiError
    ? error.problem.message
    : 'Something stopped unexpectedly. Your brief and settings are safe — try again.';

interface RunOptions {
  projectId: string;
  intent: DesignIntent;
  /** Omit for the design's own repeatable seed; a retry asks for a fresh one. */
  seed?: number;
  onProgress?: (job: Job) => void;
  onJob?: (jobId: string) => void;
  /**
   * The work is still going, but something got in the way and we are trying again (the server
   * restarted). One plain sentence for the person waiting; `null` clears it.
   */
  onNote?: (note: string | null) => void;
}

/** Start a generation job and resolve with the finished variant. */
export function runJob({
  projectId,
  intent,
  seed,
  onProgress,
  onJob,
  onNote,
}: RunOptions): Promise<DesignVariant> {
  return new Promise<DesignVariant>((resolve, reject) => {
    let id: string | null = null;
    const buffered: ProjectEvent[] = [];

    const handle = (event: ProjectEvent) => {
      // A retry may hand the work to a new job id; follow it, and keep the note.
      if (event.type === 'job.retrying') {
        if (event.job.id !== id) return;
        onNote?.(event.note);
        return;
      }
      if (event.job.id !== id) return;
      switch (event.type) {
        case 'job.progress':
          onNote?.(null);
          onProgress?.(event.job);
          break;
        case 'job.succeeded': {
          unsubscribe();
          const variantId = event.job.result_ids?.[0];
          if (!variantId) reject(new Error('Job finished without a result'));
          else api.getVariant(variantId).then(resolve, reject);
          break;
        }
        case 'job.failed':
          unsubscribe();
          reject(new ApiError(event.problem, 500));
          break;
        case 'job.cancelled':
          unsubscribe();
          reject(new CancelledError());
          break;
      }
    };

    // Subscribe before starting so no early progress event is missed.
    const unsubscribe = api.subscribe(projectId, (event) => {
      if (id === null) buffered.push(event);
      else handle(event);
    });

    api
      .startGeneration(projectId, {
        intent_id: intent.id,
        n_variants: 1,
        ...(seed === undefined ? {} : { seed }),
      })
      .then(
        (job) => {
          id = job.id;
          onJob?.(job.id);
          buffered.splice(0).forEach(handle);
        },
        (error: unknown) => {
          unsubscribe();
          reject(error);
        },
      );
  });
}

const activeJobs = new Map<string, string | null>();

/** Start the journey's generation once; a no-op while one is already running for the project. */
export function ensureGeneration(projectId: string, seed?: number): void {
  const state = getJourney(projectId);
  const intent = state?.context.intent;
  if (!state || !intent || state.step !== 'generate') return;
  if (activeJobs.has(projectId) || state.context.generation.status !== 'idle') return;

  activeJobs.set(projectId, null);
  sendJourney(projectId, { type: 'GENERATION_STARTED' });

  runJob({
    projectId,
    intent,
    ...(seed === undefined ? {} : { seed }),
    onJob: (jobId) => {
      if (activeJobs.has(projectId)) activeJobs.set(projectId, jobId);
      else void api.cancelJob(jobId); // cancelled before the job id arrived
    },
    onProgress: (job) => {
      if (job.progress) {
        sendJourney(projectId, { type: 'GENERATION_PROGRESS', stage: job.progress.stage });
      }
    },
    onNote: (note) => sendJourney(projectId, { type: 'GENERATION_NOTE', note }),
  })
    .then((variant) => {
      if (activeJobs.has(projectId)) sendJourney(projectId, { type: 'GENERATION_DONE', variant });
    })
    .catch((error: unknown) => {
      if (error instanceof CancelledError || !activeJobs.has(projectId)) return;
      sendJourney(projectId, { type: 'GENERATION_FAILED', message: messageFor(error) });
    })
    .finally(() => activeJobs.delete(projectId));
}

export function cancelGeneration(projectId: string): void {
  const jobId = activeJobs.get(projectId);
  activeJobs.delete(projectId);
  sendJourney(projectId, { type: 'GENERATION_CANCELLED' });
  if (jobId) void api.cancelJob(jobId);
}

export function retryGeneration(projectId: string): void {
  sendJourney(projectId, { type: 'GENERATION_RETRY' });
  // A fresh seed: the same seed would repeat the same result (Principle IV), including a failure.
  ensureGeneration(projectId, Math.floor(Math.random() * 2 ** 31));
}
