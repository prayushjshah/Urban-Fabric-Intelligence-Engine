import { afterEach, describe, expect, it, vi } from 'vitest';
import { createLiveApi, NOT_RUNNING_MESSAGE } from './live';
import { ApiError } from './types';

const json = (body: unknown, init: { status?: number; headers?: Record<string, string> } = {}) =>
  new Response(JSON.stringify(body), {
    status: init.status ?? 200,
    headers: { 'content-type': 'application/json', ...init.headers },
  });

describe('live API', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    sessionStorage.clear();
  });

  it('signs in with the development token and sends it as a bearer token', async () => {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith('/dev/token')) return json({ access_token: 'tok-1' });
      expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer tok-1');
      return json([]);
    });
    vi.stubGlobal('fetch', fetchMock);
    const api = createLiveApi('http://127.0.0.1:8000/v1/');
    await api.listProjects();
    await api.listProjects();
    const signIns = fetchMock.mock.calls.filter(([url]) => url.endsWith('/dev/token'));
    expect(signIns).toHaveLength(1);
    expect(sessionStorage.getItem('pingala.devToken')).toBe('tok-1');
  });

  it('relays the missing code inputs from the constraints response', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith('/dev/token')) return json({ access_token: 't' });
        expect(url).toBe('http://gw/v1/sites/s1/constraints');
        expect(JSON.parse(String(init?.body))).toEqual({
          code_pack: 'dcpr',
          inputs: { area_type: 'suburbs' },
        });
        return json({ id: 's1' }, { headers: { 'X-Pingala-Missing-Inputs': 'use,building_type' } });
      }),
    );
    const api = createLiveApi('http://gw/v1');
    const result = await api.applyConstraints('s1', {
      code_pack: 'dcpr',
      inputs: { area_type: 'suburbs' },
    });
    expect(result.missing_inputs).toEqual(['use', 'building_type']);
  });

  it('explains how to start the preview server when it is not running', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch');
      }),
    );
    const api = createLiveApi('http://gw/v1');
    const failure = await api.listProjects().catch((e: unknown) => e);
    expect(failure).toBeInstanceOf(ApiError);
    expect((failure as ApiError).problem.message).toBe(NOT_RUNNING_MESSAGE);
    expect(NOT_RUNNING_MESSAGE).toContain('uv run pingala preview');
  });

  it('turns a polled generation job into progress and success events', async () => {
    vi.useFakeTimers();
    const states = [
      {
        id: 'j1',
        kind: 'generation',
        status: 'running',
        progress: { stage: 2, of: 8, label: 'b' },
      },
      {
        id: 'j1',
        kind: 'generation',
        status: 'succeeded',
        progress: { stage: 8, of: 8, label: 'h' },
        result_ids: ['v1'],
      },
    ];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/dev/token')) return json({ access_token: 't' });
        if (url.endsWith('/generations')) {
          return json({ id: 'j1', kind: 'generation', status: 'queued' }, { status: 202 });
        }
        return json(states.shift());
      }),
    );
    const api = createLiveApi('http://gw/v1');
    const events: string[] = [];
    api.subscribe('p', (e) => events.push(`${e.type}:${e.job.progress?.stage ?? ''}`));
    await api.startGeneration('p', { intent_id: 'i' });
    await vi.advanceTimersByTimeAsync(3000);
    expect(events).toEqual(['job.progress:2', 'job.progress:8', 'job.succeeded:8']);
  });
});
