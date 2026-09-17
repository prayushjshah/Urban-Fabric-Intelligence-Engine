import type { PingalaApi } from './client';
import { ApiError, type Problem, type ProjectEvent } from './types';

/** Fetch client for the real gateway (contracts/public-api.openapi.yaml). */
export function createLiveApi(baseUrl: string): PingalaApi {
  const base = baseUrl.replace(/\/$/, '');

  async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
    let response: Response;
    try {
      response = await fetch(`${base}${path}`, {
        credentials: 'include',
        ...init,
        headers: {
          Accept: 'application/json',
          ...(init.body && !(init.body instanceof FormData)
            ? { 'Content-Type': 'application/json' }
            : {}),
          ...init.headers,
        },
      });
    } catch {
      throw new ApiError(
        {
          code: 'UPSTREAM_UNAVAILABLE',
          message: "We couldn't reach Pingala. Check your connection and try again.",
          retryable: true,
        },
        0,
      );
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
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }

  const post = <T>(path: string, body?: unknown) =>
    request<T>(path, {
      method: 'POST',
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    });

  return {
    mode: 'live',
    listProjects: () => request('/projects'),
    createProject: (input) => post('/projects', input),
    submitBrief: (projectId, input) => post(`/projects/${projectId}/briefs`, input),
    uploadSite: (projectId, file) => {
      const form = new FormData();
      form.append('file', file);
      return request(`/projects/${projectId}/sites`, { method: 'POST', body: form });
    },
    drawSite: (projectId, geometry) => post(`/projects/${projectId}/sites`, { geometry }),
    confirmSite: (siteId) => post(`/sites/${siteId}/confirm`),
    interpretIntent: (input) => post('/intents', input),
    editIntent: (intentId, edit) => post(`/intents/${intentId}/edits`, edit),
    confirmIntent: (intentId) => post(`/intents/${intentId}/confirm`),
    startGeneration: (_projectId, input) => post('/generations', input),
    cancelJob: (jobId) => post(`/jobs/${jobId}/cancel`),
    getJob: (jobId) => request(`/jobs/${jobId}`),
    getVariant: (variantId) => request(`/variants/${variantId}`),
    explain: (variantId, query) => {
      const params = new URLSearchParams();
      if (query.element) params.set('element', query.element);
      if (query.path) params.set('path', query.path);
      return request(`/variants/${variantId}/explain?${params.toString()}`);
    },
    createExport: (_projectId, variantId, input) => post(`/variants/${variantId}/exports`, input),
    getExport: (exportId) => request(`/exports/${exportId}`),
    createShareLink: (projectId) => post(`/projects/${projectId}/share-links`),
    searchPrecedents: (query, k = 20) => post('/precedents/search', { query, k }),
    subscribe: (projectId, listener) => {
      const source = new EventSource(`${base}/projects/${projectId}/events`, {
        withCredentials: true,
      });
      source.onmessage = (message: MessageEvent<string>) => {
        try {
          listener(JSON.parse(message.data) as ProjectEvent);
        } catch {
          // ignore malformed events
        }
      };
      return () => source.close();
    },
  };
}
