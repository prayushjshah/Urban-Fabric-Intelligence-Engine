import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  createLiveApi,
  GAVE_UP_MESSAGE,
  RECONNECTING_NOTE,
  REDOING_NOTE,
} from './live';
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
    expect(sessionStorage.getItem('pingala.devToken:usr-demo')).toBe('tok-1');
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

  it('says when the brief was read without the language model, and asks for the brief gap', async () => {
    let fallback: string | null = 'quota';
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (url.endsWith('/dev/token')) return json({ access_token: 't' });
        if (url.endsWith('/variants/v1/brief-gap')) {
          return json({ intent_id: 'i1', variant_id: 'v1', headline: null, limited: 0, items: [] });
        }
        expect(url).toBe('http://gw/v1/intents');
        const headers: Record<string, string> = fallback
          ? { 'X-Pingala-Reading-Fallback': fallback }
          : {};
        return json({ id: 'i1' }, { status: 201, headers });
      }),
    );
    const api = createLiveApi('http://gw/v1');
    const read = await api.interpretIntent({ brief_id: 'b', site_id: 's' });
    expect(read.reading_fallback).toBe('quota');
    fallback = 'something-else'; // unknown values are ignored
    expect((await api.interpretIntent({ brief_id: 'b', site_id: 's' })).reading_fallback).toBe(
      undefined,
    );
    fallback = null;
    expect('reading_fallback' in (await api.interpretIntent({ brief_id: 'b', site_id: 's' }))).toBe(
      false,
    );
    expect((await api.briefGap('v1')).headline).toBeNull();
  });

  it('waits for a server that went away, then carries on when it comes back', async () => {
    // The supervisor (`pingala watchdog`) restarts the API. A request caught in the gap must not
    // become an error on the designer's screen: it waits, and then completes.
    vi.useFakeTimers();
    let away = 3;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) => {
        if (away > 0) {
          away -= 1;
          throw new TypeError('Failed to fetch');
        }
        if (url.endsWith('/dev/token')) return json({ access_token: 't' });
        return json([{ id: 'p1' }]);
      }),
    );
    const api = createLiveApi('http://gw/v1');
    const pending = api.listProjects();
    await vi.advanceTimersByTimeAsync(5_000);
    await expect(pending).resolves.toEqual([{ id: 'p1' }]);
  });

  it('tells a waiting job that the server went away, and gives up honestly in the end', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(async (url: string) => {
      if (url.endsWith('/dev/token')) return json({ access_token: 't' });
      if (url.endsWith('/generations')) {
        return json({ id: 'j1', kind: 'generation', status: 'queued' }, { status: 202 });
      }
      throw new TypeError('Failed to fetch');
    });
    vi.stubGlobal('fetch', fetchMock);
    const api = createLiveApi('http://gw/v1');
    const notes: string[] = [];
    api.subscribe('p', (e) => {
      if (e.type === 'job.retrying') notes.push(e.note);
    });
    await api.startGeneration('p', { intent_id: 'i' });
    await vi.advanceTimersByTimeAsync(5_000);
    expect(notes).toContain(RECONNECTING_NOTE);

    const pending = api.listProjects().catch((e: unknown) => e);
    await vi.advanceTimersByTimeAsync(120_000);
    const settled = await pending;
    expect(settled).toBeInstanceOf(ApiError);
    expect((settled as ApiError).problem.message).toBe(GAVE_UP_MESSAGE);
  });

  it('runs a forgotten job again with the same request, keeping the job id it gave out', async () => {
    // A restarted server has no memory of the job. The same request goes back (no seed, so the
    // server derives the design's own repeatable seed), and the caller's job id never changes.
    vi.useFakeTimers();
    const posts: unknown[] = [];
    let secondJob = false;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith('/dev/token')) return json({ access_token: 't' });
        if (url.endsWith('/generations')) {
          posts.push(typeof init?.body === 'string' ? JSON.parse(init.body) : undefined);
          secondJob = posts.length > 1;
          return json(
            { id: secondJob ? 'j2' : 'j1', kind: 'generation', status: 'queued' },
            { status: 202 },
          );
        }
        if (url.endsWith('/jobs/j1')) {
          return json({ code: 'NOT_FOUND', message: 'gone', retryable: false }, { status: 404 });
        }
        if (url.endsWith('/jobs/j2')) {
          return json({
            id: 'j2',
            kind: 'generation',
            status: 'succeeded',
            progress: { stage: 8, of: 8, label: 'done' },
            result_ids: ['v1'],
          });
        }
        return json({ id: 'v1' });
      }),
    );
    const api = createLiveApi('http://gw/v1');
    const seen: { type: string; id: string; note?: string }[] = [];
    api.subscribe('p', (e) =>
      seen.push({ type: e.type, id: e.job.id, ...(e.type === 'job.retrying' ? { note: e.note } : {}) }),
    );
    await api.startGeneration('p', { intent_id: 'i', n_variants: 1 });
    await vi.advanceTimersByTimeAsync(5_000);

    expect(posts).toEqual([
      { intent_id: 'i', n_variants: 1 },
      { intent_id: 'i', n_variants: 1 },
    ]);
    expect(seen.find((e) => e.type === 'job.retrying')?.note).toBe(REDOING_NOTE);
    const succeeded = seen.find((e) => e.type === 'job.succeeded');
    expect(succeeded).toBeDefined();
    expect(succeeded?.id).toBe('j1');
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

  it('sends brief confidentiality and project settings to the gateway (RFC-0003)', async () => {
    const calls: [string, unknown][] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith('/dev/token')) return json({ access_token: 't' });
        const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
        calls.push([`${init?.method ?? 'GET'} ${url.replace('http://gw/v1', '')}`, body]);
        return json({ id: 'p1', confidentiality: 'restricted' });
      }),
    );
    const api = createLiveApi('http://gw/v1');
    const project = await api.updateProject('p 1', { confidentiality: 'restricted' });
    expect(project.confidentiality).toBe('restricted');
    await api.submitBrief('p1', { text: 'Offices', confidentiality: 'restricted' });
    expect(calls).toEqual([
      ['PATCH /projects/p%201', { confidentiality: 'restricted' }],
      ['POST /projects/p1/briefs', { text: 'Offices', confidentiality: 'restricted' }],
    ]);
  });

  it('sends the design mode alone as a project setting (RFC-0018)', async () => {
    const calls: [string, unknown][] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith('/dev/token')) return json({ access_token: 't' });
        const body = typeof init?.body === 'string' ? JSON.parse(init.body) : undefined;
        calls.push([`${init?.method ?? 'GET'} ${url.replace('http://gw/v1', '')}`, body]);
        return json({ id: 'p1', mode: 'comply' });
      }),
    );
    const api = createLiveApi('http://gw/v1');
    const project = await api.updateProject('p1', { mode: 'comply' });
    expect(project.mode).toBe('comply');
    expect(calls).toEqual([['PATCH /projects/p1', { mode: 'comply' }]]);
  });

  it('calls the local data and validation routes of the gateway', async () => {
    const calls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        if (url.endsWith('/dev/token')) return json({ access_token: 't' });
        calls.push(`${init?.method ?? 'GET'} ${url.replace('http://gw/v1', '')}`);
        if (url.endsWith('/me/capabilities')) return json({ capabilities: ['validator'] });
        if (url.includes('/claim/')) return new Response(null, { status: 204 });
        return json({});
      }),
    );
    const api = createLiveApi('http://gw/v1');
    expect(await api.getCapabilities()).toEqual(['validator']);
    await api.getDataStatus('p 1');
    await api.markDataNoticeSeen('p1', 'n1');
    await api.refreshLocalData('s1');
    await api.reviewQueue();
    await api.reviewArea('a1');
    await api.claimLayer('a1', 'streets');
    await api.releaseLayer('a1', 'streets');
    await api.layerItems('a1', 'buildings');
    await api.validationAction('a1', { layer: 'streets', item_ids: ['x'], action: 'accept' });
    await api.completeLayer('a1', 'streets');
    await api.submitReview('a1', { outcome: 'approved' });
    await api.areaHistory('a1');
    await api.getDataSettings();
    await api.updateDataSettings({ required_reviews: 3 });
    expect(calls).toEqual([
      'GET /me/capabilities',
      'GET /projects/p%201/data-status',
      'POST /projects/p1/data-notices/n1/seen',
      'POST /sites/s1/refresh-local-data',
      'GET /validate/queue',
      'GET /validate/areas/a1',
      'POST /validate/areas/a1/claim',
      'DELETE /validate/areas/a1/claim/streets',
      'GET /validate/areas/a1/layers/buildings/items?flagged_first=true',
      'POST /validate/areas/a1/actions',
      'POST /validate/areas/a1/layers/streets/complete',
      'POST /validate/areas/a1/reviews',
      'GET /validate/areas/a1/history',
      'GET /validate/settings',
      'PATCH /validate/settings',
    ]);
  });
});
