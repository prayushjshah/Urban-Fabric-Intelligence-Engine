import { currentUser } from '@/app/identity';
import type { PingalaApi } from './client';
import {
  ApiError,
  isEditReply,
  isReadingFallback,
  type EditedIntent,
  type EditReply,
  type Capability,
  type GeocodeResult,
  type Job,
  type Problem,
  type ProjectEvent,
  type ReadIntent,
  type SiteOptions,
} from './types';

/**
 * Fetch client for the real gateway (contracts/public-api.openapi.yaml).
 *
 * Sign-in: the local preview (`uv run pingala preview`) enables the development sign-in
 * (`POST /dev/token`). The token lives in memory and, when available, sessionStorage.
 * Job progress: the gateway's event stream needs an `Authorization` header, which `EventSource`
 * cannot send, so jobs started from this client are polled and turned into project events.
 *
 * Surviving a server restart (`pingala watchdog`): a request that cannot reach the server is not
 * an error straight away. We keep trying for RECONNECT_WINDOW_MS while the supervisor starts the
 * server again, and a watched job the restarted server has forgotten is started again **once with
 * the same request**, so the same seed gives the same design. Both cases send a `job.retrying`
 * event, so the screen says we are still working instead of showing a dead end.
 */

/** One development token per persona, so tabs signed in as different people don't collide. */
const TOKEN_KEY = `pingala.devToken:${currentUser.id}`;
const POLL_MS = 500;
/** How long a request waits for a restarting server before it gives up. */
const RECONNECT_WINDOW_MS = 90_000;
/** How long between attempts while the server is away. */
const RECONNECT_STEP_MS = 1_000;

export const RECONNECTING_NOTE =
  "The server stopped answering for a moment. We're waiting for it and carrying on — nothing is lost.";
export const RECONNECTED_NOTE = 'Back in touch with the server. Still working.';
export const REDOING_NOTE =
  'The server restarted, so we are building this design again from the same seed. The result will be the same one.';
export const GAVE_UP_MESSAGE =
  "We couldn't reach the Pingala server, even after waiting for it. Your brief and settings are safe. Check that the server is running, then try again.";

export const NOT_RUNNING_MESSAGE =
  "We couldn't reach the Pingala server. Start the preview server with `uv run pingala preview`, then try again.";

function readToken(): string | null {
  try {
    return globalThis.sessionStorage?.getItem(TOKEN_KEY) ?? null;
  } catch {
    return null;
  }
}

function writeToken(token: string | null): void {
  try {
    if (token) globalThis.sessionStorage?.setItem(TOKEN_KEY, token);
    else globalThis.sessionStorage?.removeItem(TOKEN_KEY);
  } catch {
    // storage unavailable: keep the token in memory only
  }
}

const unreachable = () =>
  new ApiError({ code: 'UPSTREAM_UNAVAILABLE', message: NOT_RUNNING_MESSAGE, retryable: true }, 0);

const TERMINAL = new Set(['succeeded', 'failed', 'cancelled']);

const CAPABILITY_NAMES: readonly Capability[] = ['validator', 'senior_validator', 'data_admin'];

/** `VITE_DEV_CAPABILITIES=validator,data_admin` grants capabilities on the development sign-in. */
function devCapabilities(): Capability[] {
  const raw = String(import.meta.env.VITE_DEV_CAPABILITIES ?? '');
  return raw
    .split(',')
    .map((c) => c.trim())
    .filter((c): c is Capability => (CAPABILITY_NAMES as readonly string[]).includes(c));
}

const enc = encodeURIComponent;

export function createLiveApi(baseUrl: string): PingalaApi {
  const base = baseUrl.replace(/\/$/, '');
  let token: string | null = readToken();
  let signingIn: Promise<string> | null = null;
  /** Set while the server is away, so listeners are told once rather than once per request. */
  let awaySince: number | null = null;

  const sleep = (ms: number) => new Promise<void>((done) => setTimeout(done, ms));

  /**
   * `fetch`, except that a server which is not answering is waited for rather than reported. The
   * wait is bounded: after RECONNECT_WINDOW_MS a plain "we couldn't reach the server" error is
   * raised, so nothing hangs for ever.
   */
  async function fetchThroughRestart(url: string, init: RequestInit): Promise<Response> {
    const deadline = Date.now() + RECONNECT_WINDOW_MS;
    for (;;) {
      try {
        const response = await fetch(url, init);
        if (awaySince !== null) {
          awaySince = null;
          announce(RECONNECTED_NOTE);
        }
        return response;
      } catch {
        if (Date.now() >= deadline) {
          awaySince = null;
          throw new ApiError(
            { code: 'UPSTREAM_UNAVAILABLE', message: GAVE_UP_MESSAGE, retryable: true },
            0,
          );
        }
        if (awaySince === null) {
          awaySince = Date.now();
          announce(RECONNECTING_NOTE);
        }
        await sleep(RECONNECT_STEP_MS);
      }
    }
  }

  async function signIn(): Promise<string> {
    const response = await fetchThroughRestart(`${base}/dev/token`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({
        email: currentUser.email,
        name: currentUser.name,
        org: currentUser.organisation,
        // Development sign-in only: capabilities for the local preview's validation window.
        ...(devCapabilities().length ? { capabilities: devCapabilities() } : {}),
      }),
    });
    if (!response.ok) {
      throw new ApiError(
        {
          code: 'UNAUTHENTICATED',
          message:
            "This server doesn't offer the development sign-in. Start the local preview with `uv run pingala preview`.",
          retryable: false,
        },
        response.status,
      );
    }
    const body = (await response.json()) as { access_token: string };
    token = body.access_token;
    writeToken(token);
    return token;
  }

  function ensureToken(): Promise<string> {
    if (token) return Promise.resolve(token);
    signingIn ??= signIn().finally(() => {
      signingIn = null;
    });
    return signingIn;
  }

  async function send(path: string, init: RequestInit, retried = false): Promise<Response> {
    const bearer = await ensureToken();
    const response = await fetchThroughRestart(`${base}${path}`, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...(init.body && !(init.body instanceof FormData)
          ? { 'Content-Type': 'application/json' }
          : {}),
        ...init.headers,
        Authorization: `Bearer ${bearer}`,
      },
    });
    if (response.status === 401 && !retried) {
      // Expired or from an earlier server run: sign in again once.
      token = null;
      writeToken(null);
      return send(path, init, true);
    }
    if (!response.ok) {
      let problem: Problem = {
        code: 'INTERNAL',
        message: 'Something went wrong on our side. Try again in a moment.',
        retryable: true,
      };
      try {
        const body = (await response.json()) as Partial<Problem>;
        if (body.code && body.message) problem = { retryable: false, ...body } as Problem;
      } catch {
        // non-JSON error body
      }
      throw new ApiError(problem, response.status);
    }
    return response;
  }

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    const response = await send(path, init);
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  const post = <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: 'POST',
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });

  const patch = <T>(path: string, body: unknown) =>
    request<T>(path, { method: 'PATCH', body: JSON.stringify(body) });

  // ------------------------------------------------------------------------------------------
  // Job progress as project events (polling).

  const listeners = new Map<string, Set<(event: ProjectEvent) => void>>();
  interface Watch {
    projectId: string;
    stop: boolean;
    /** The job id the caller knows. It never changes, even when the server's own job does. */
    id: string;
    /** The job id on the server right now (a redo after a restart makes a new one). */
    serverId: string;
    /** The last job we saw, as the caller sees it, so a note can name the job it belongs to. */
    job: Job;
    /** Start the same work again, once, if the server forgets this job. */
    resubmit?: () => Promise<Job>;
    redone?: boolean;
  }
  const watched = new Map<string, Watch>();

  const emit = (projectId: string, event: ProjectEvent) => {
    listeners.get(projectId)?.forEach((listener) => listener(event));
  };

  /** Tell whoever is waiting that the work goes on. Nothing to say if nothing is being watched. */
  function announce(note: string): void {
    for (const watch of watched.values()) {
      if (!watch.stop) emit(watch.projectId, { type: 'job.retrying', job: watch.job, note });
    }
  }

  function watchJob(projectId: string, job: Job, resubmit?: () => Promise<Job>): void {
    const watch: Watch = {
      projectId,
      stop: false,
      id: job.id,
      serverId: job.id,
      job,
      ...(resubmit ? { resubmit } : {}),
    };
    watched.set(job.id, watch);
    let lastStage = -1;
    let failures = 0;

    /** What the caller sees: the server's job under the id the caller was given. */
    const asCaller = (current: Job): Job => ({ ...current, id: watch.id });

    const fail = (problem: Problem) => {
      watched.delete(watch.id);
      emit(projectId, { type: 'job.failed', job: { ...watch.job, status: 'failed' }, problem });
    };

    const tick = async () => {
      if (watch.stop) return;
      let current: Job;
      try {
        current = await request<Job>(`/jobs/${watch.serverId}`);
        failures = 0;
      } catch (error) {
        // A restarted server has no memory of a job it was running: start the same work again,
        // once, with the same request — so the same seed gives the same design. The caller keeps
        // the job id it already has.
        const forgotten = error instanceof ApiError && error.status === 404;
        if (forgotten && watch.resubmit && !watch.redone) {
          watch.redone = true;
          emit(projectId, { type: 'job.retrying', job: watch.job, note: REDOING_NOTE });
          try {
            const fresh = await watch.resubmit();
            watch.serverId = fresh.id;
            watch.job = asCaller(fresh);
            lastStage = -1;
            failures = 0;
            setTimeout(tick, POLL_MS);
            return;
          } catch (again: unknown) {
            fail(again instanceof ApiError ? again.problem : unreachable().problem);
            return;
          }
        }
        failures += 1;
        if (failures >= 5) {
          fail(error instanceof ApiError ? error.problem : unreachable().problem);
          return;
        }
        setTimeout(tick, POLL_MS * 2);
        return;
      }
      current = asCaller(current);
      if (watch.stop) return;
      watch.job = current;
      const stage = current.progress?.stage ?? 0;
      if (current.status === 'running' && stage !== lastStage && stage > 0) {
        lastStage = stage;
        emit(projectId, { type: 'job.progress', job: current });
      }
      if (!TERMINAL.has(current.status)) {
        setTimeout(tick, POLL_MS);
        return;
      }
      watched.delete(watch.id);
      if (current.status === 'succeeded') {
        if (current.progress && current.progress.stage !== lastStage && current.kind !== 'export') {
          emit(projectId, { type: 'job.progress', job: current });
        }
        emit(projectId, { type: 'job.succeeded', job: current });
      } else if (current.status === 'failed') {
        emit(projectId, {
          type: 'job.failed',
          job: current,
          problem: {
            code: current.kind === 'export' ? 'INTERNAL' : 'GENERATION_FAILED',
            message:
              current.progress?.label ||
              'This stopped partway through. Your brief and settings are safe — try again.',
            retryable: true,
          },
        });
      } else {
        emit(projectId, { type: 'job.cancelled', job: current });
      }
    };
    setTimeout(tick, POLL_MS / 2);
  }

  function siteForm(file: File, options?: SiteOptions): FormData {
    const form = new FormData();
    form.append('file', file);
    if (options?.adjacent_roads?.length) {
      form.append('adjacent_roads', JSON.stringify(options.adjacent_roads));
    }
    if (options?.crs) form.append('crs', options.crs);
    if (options?.units) form.append('units', options.units);
    return form;
  }

  return {
    mode: 'live',
    listProjects: () => request('/projects'),
    createProject: (input) => post('/projects', input),
    updateProject: (projectId, input) => patch(`/projects/${enc(projectId)}`, input),
    getProjectState: (projectId) => request(`/projects/${enc(projectId)}/state`),
    saveProjectState: async (projectId, input) => {
      await request(`/projects/${enc(projectId)}/state`, {
        method: 'PUT',
        body: JSON.stringify(input),
      });
    },
    submitBrief: (projectId, input) => post(`/projects/${projectId}/briefs`, input),
    uploadSite: (projectId, file, options) =>
      request(`/projects/${projectId}/sites`, { method: 'POST', body: siteForm(file, options) }),
    drawSite: (projectId, geometry, options) =>
      post(`/projects/${projectId}/sites`, { geometry, ...options }),
    confirmSite: (siteId) => post(`/sites/${siteId}/confirm`),
    siteSuggestions: (siteId) => request(`/sites/${siteId}/suggestions`),
    geocode: async (query) => {
      const params = new URLSearchParams({ q: query });
      const body = await request<{ results: GeocodeResult[] }>(`/geocode?${params.toString()}`);
      return body.results;
    },
    // requestGuidelines: intentionally absent (dummy button; see PingalaApi.requestGuidelines).
    codeCheck: (siteId, query = {}) => {
      const params = new URLSearchParams();
      if (query.code_pack) params.set('code_pack', query.code_pack);
      if (query.zone) params.set('zone', query.zone);
      const qs = params.toString();
      return request(`/sites/${siteId}/code-check${qs ? `?${qs}` : ''}`);
    },
    applyConstraints: async (siteId, input) => {
      const response = await send(`/sites/${siteId}/constraints`, {
        method: 'POST',
        body: JSON.stringify(input),
      });
      const header = response.headers.get('X-Pingala-Missing-Inputs') ?? '';
      return {
        site: await response.json(),
        missing_inputs: header.split(',').filter(Boolean),
      };
    },
    listCodePacks: () => request('/codepacks'),
    interpretIntent: async (input) => {
      const response = await send('/intents', { method: 'POST', body: JSON.stringify(input) });
      const intent = (await response.json()) as ReadIntent;
      const fallback = response.headers.get('X-Pingala-Reading-Fallback');
      return isReadingFallback(fallback) ? { ...intent, reading_fallback: fallback } : intent;
    },
    editIntent: async (intentId, edit) => {
      const response = await send(`/intents/${enc(intentId)}/edits`, {
        method: 'POST',
        body: JSON.stringify(edit),
      });
      const body = (await response.json()) as EditedIntent | EditReply;
      const turn = response.headers.get('X-Pingala-Edit-Turn');
      if (isEditReply(body) || !turn) return body;
      const interpreted = response.headers.get('X-Pingala-Edit-Interpreted') === 'true';
      return { ...body, edit_turn: { id: turn, interpreted } };
    },
    editFeedback: (turnId, input) => post(`/edit-turns/${enc(turnId)}/feedback`, input),
    confirmIntent: (intentId) => post(`/intents/${intentId}/confirm`),
    startGeneration: async (projectId, input) => {
      const job = await post<Job>('/generations', input);
      // The same request again: with no seed the server derives the design's own repeatable seed
      // from the intent, so a redo after a restart gives the same design, not a different one.
      watchJob(projectId, job, () => post<Job>('/generations', input));
      return job;
    },
    cancelJob: async (jobId) => {
      // The gateway has no cancel route yet: stop following the job and tell listeners.
      const watch = watched.get(jobId);
      if (!watch) return;
      watch.stop = true;
      watched.delete(jobId);
      emit(watch.projectId, {
        type: 'job.cancelled',
        job: { id: jobId, kind: 'generation', status: 'cancelled' },
      });
    },
    getJob: (jobId) => request(`/jobs/${jobId}`),
    getVariant: (variantId) => request(`/variants/${variantId}`),
    getOptions: (jobId) => request(`/generations/${enc(jobId)}/options`),
    promoteVariant: (variantId, intentId) =>
      post(`/variants/${enc(variantId)}/promote`, intentId ? { intent_id: intentId } : {}),
    explain: (variantId, query) => {
      const params = new URLSearchParams();
      if (query.element) params.set('element', query.element);
      if (query.path) params.set('path', query.path);
      return request(`/variants/${variantId}/explain?${params.toString()}`);
    },
    briefGap: (variantId) => request(`/variants/${enc(variantId)}/brief-gap`),
    createExport: async (projectId, variantId, input) => {
      const job = await post<Job>(`/variants/${variantId}/exports`, input);
      watchJob(projectId, job, () => post<Job>(`/variants/${variantId}/exports`, input));
      return job;
    },
    getExport: (exportId) => request(`/exports/${exportId}`),
    downloadExportFile: async (exportId, format) => {
      const response = await send(`/exports/${exportId}/files/${format}`, {
        headers: { Accept: '*/*' },
      });
      return response.blob();
    },
    createShareLink: async (projectId) => {
      const link = await post<{ id: string; url: string; permission: 'view' }>(
        `/projects/${projectId}/share-links`,
      );
      const origin = globalThis.location?.origin ?? '';
      return { ...link, url: link.url.startsWith('/') ? `${origin}${link.url}` : link.url };
    },
    searchPrecedents: (query, k = 20, options = {}) =>
      post('/precedents/search', {
        ...(query.trim() ? { query } : {}),
        k,
        ...(options.filters ? { filters: options.filters } : {}),
        ...(options.include?.length ? { include: options.include } : {}),
      }),
    listPrecedents: () => request('/precedents'),
    getPrecedent: (sampleId) => request(`/precedents/${enc(sampleId)}`),
    getCapabilities: async () =>
      (await request<{ capabilities: Capability[] }>('/me/capabilities')).capabilities,
    getDataStatus: (projectId) => request(`/projects/${enc(projectId)}/data-status`),
    markDataNoticeSeen: async (projectId, noticeId) => {
      await post(`/projects/${enc(projectId)}/data-notices/${enc(noticeId)}/seen`);
    },
    refreshLocalData: (siteId) => post(`/sites/${enc(siteId)}/refresh-local-data`),
    reviewQueue: () => request('/validate/queue'),
    reviewArea: (id) => request(`/validate/areas/${enc(id)}`),
    claimLayer: (id, layer) => post(`/validate/areas/${enc(id)}/claim`, { layer }),
    releaseLayer: async (id, layer) => {
      await request(`/validate/areas/${enc(id)}/claim/${layer}`, { method: 'DELETE' });
    },
    layerItems: (id, layer) =>
      request(`/validate/areas/${enc(id)}/layers/${layer}/items?flagged_first=true`),
    validationAction: async (id, input) => {
      await post(`/validate/areas/${enc(id)}/actions`, input);
    },
    completeLayer: async (id, layer) => {
      await post(`/validate/areas/${enc(id)}/layers/${layer}/complete`);
    },
    submitReview: (id, input) => post(`/validate/areas/${enc(id)}/reviews`, input),
    areaHistory: (id) => request(`/validate/areas/${enc(id)}/history`),
    getDataSettings: () => request('/validate/settings'),
    updateDataSettings: (body) => patch('/validate/settings', body),
    subscribe: (projectId, listener) => {
      let set = listeners.get(projectId);
      if (!set) {
        set = new Set();
        listeners.set(projectId, set);
      }
      set.add(listener);
      return () => {
        set.delete(listener);
      };
    },
  };
}
