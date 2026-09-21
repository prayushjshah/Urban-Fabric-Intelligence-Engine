import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fixtures } from '@/api/fixtures';
import { createMockApi } from '@/api/mock';
import { nameFromBrief } from '@/api/projectName';
import type { ProjectState } from '@/api/types';
import { contextFromState, hasProgress, stateFromServer } from './resume';

const variant = () => fixtures.variants()[0]!;

const serverState = (patch: Partial<ProjectState> = {}): ProjectState => ({
  project: { id: 'p1', name: 'Kasba Peth', units: 'metric', created_at: '2026-09-18T00:00:00Z' },
  step: 'describe',
  brief: null,
  site: null,
  intent: null,
  intent_ids: [],
  generation: null,
  current_variant_id: null,
  exports: [],
  ...patch,
});

describe('resume from the server (T043)', () => {
  it('an empty project opens on Describe', () => {
    const state = stateFromServer(serverState(), null, null);
    expect(state.step).toBe('describe');
    expect(hasProgress(state.context)).toBe(false);
  });

  it('a project with its design opens on Refine with that design', () => {
    const intent = { ...fixtures.intent.awaitingReview(), status: 'confirmed' as const };
    const design = variant();
    const remote = serverState({
      step: 'refine',
      brief: {
        id: 'b1',
        project_id: 'p1',
        text: 'A walkable town',
        language: 'en',
        reference_sample_ids: [],
        confidentiality: 'standard',
      },
      site: fixtures.site.confirmed(),
      intent,
      current_variant_id: design.id,
    });
    const state = stateFromServer(remote, design, null);
    expect(state.step).toBe('refine');
    expect(state.context.briefText).toBe('A walkable town');
    expect(state.context.variant?.id).toBe(design.id);
    expect(state.context.generation.status).toBe('done');
    // a deep link to a step the records allow is honoured; one they don't falls back
    expect(stateFromServer(remote, design, 'review').step).toBe('review');
    expect(stateFromServer(remote, null, 'refine').step).toBe('generate');
  });

  it('a read brief without a confirmed intent opens on Review', () => {
    const context = contextFromState(
      serverState({ site: fixtures.site.confirmed(), intent: fixtures.intent.awaitingReview() }),
      null,
    );
    expect(
      stateFromServer(serverState({ site: context.site, intent: context.intent }), null, null).step,
    ).toBe('review');
  });
});

describe('mock server state', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());
  const settle = async <T>(promise: Promise<T>) => {
    await vi.runAllTimersAsync();
    return promise;
  };

  it('records where the designer is and names an untitled project from its brief', async () => {
    const api = createMockApi();
    const project = await settle(api.createProject({ name: 'Untitled project' }));
    const seed = api.seedJourney(project.id, { confirmed: true, withVariant: true });
    await settle(api.submitBrief(project.id, { text: 'A medieval European town with a twist' }));
    let state = await settle(api.getProjectState(project.id));
    expect(state.project.name).toBe('Medieval European town');
    expect(state.step).toBe('refine');
    expect(state.current_variant_id).toBe(seed.variant?.id);

    await settle(
      api.saveProjectState(project.id, {
        step: 'review',
        intent_id: seed.intent.id,
        variant_id: null,
      }),
    );
    state = await settle(api.getProjectState(project.id));
    expect(state.step).toBe('review');
    expect(state.current_variant_id).toBeNull();
    expect(state.project.status_label).toBe('Reviewing the brief');
  });
});

describe('nameFromBrief', () => {
  it.each([
    [
      'A walkable, medieval-feeling neighbourhood with small squares.',
      'Walkable, medieval-feeling neighbourhood',
    ],
    ['A medieval European town with a modern twist — narrow lanes', 'Medieval European town'],
    ['Homes around a small square', 'Homes around a small square'],
    ['Dense towers; lots of parks', 'Dense towers'],
    ['   ', null],
  ])('%s', (text, name) => {
    expect(nameFromBrief(text)).toBe(name);
  });
});
