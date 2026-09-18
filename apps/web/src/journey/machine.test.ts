import { describe, expect, it } from 'vitest';
import { fixtures } from '@/api/fixtures';
import {
  canEnter,
  canReadBrief,
  furthestStep,
  initialState,
  resolveStep,
  STEPS,
  transition,
  type JourneyEvent,
  type JourneyState,
} from './machine';

const site = fixtures.site.confirmed();
const intent = () => fixtures.intent.awaitingReview();
const confirmedIntent = () => ({
  ...fixtures.intent.awaitingReview(),
  status: 'confirmed' as const,
});
const variant = () => fixtures.variants()[0]!;

const run = (events: JourneyEvent[], from: JourneyState = initialState()) =>
  events.reduce((state, event) => transition(state, event), from);

const toRefine = () =>
  run([
    { type: 'BRIEF_CHANGED', text: 'A medieval town' },
    { type: 'SITE_SET', site },
    { type: 'INTENT_READY', intent: intent(), briefId: 'b1' },
    { type: 'CONFIRM', intent: confirmedIntent() },
    { type: 'GENERATION_STARTED' },
    { type: 'GENERATION_PROGRESS', stage: 3 },
    { type: 'GENERATION_DONE', variant: variant() },
  ]);

describe('journey machine', () => {
  it('has the five steps in order', () => {
    expect(STEPS).toEqual(['describe', 'review', 'generate', 'refine', 'export']);
  });

  it('starts on Describe with nothing entered', () => {
    const s = initialState();
    expect(s.step).toBe('describe');
    expect(canReadBrief(s.context)).toBe(false);
  });

  it('requires both brief text and a site before reading the brief', () => {
    const briefOnly = run([{ type: 'BRIEF_CHANGED', text: 'Something' }]);
    expect(canReadBrief(briefOnly.context)).toBe(false);
    expect(
      transition(briefOnly, { type: 'INTENT_READY', intent: intent(), briefId: 'b' }).step,
    ).toBe('describe');

    const whitespace = run([
      { type: 'BRIEF_CHANGED', text: '   ' },
      { type: 'SITE_SET', site },
    ]);
    expect(canReadBrief(whitespace.context)).toBe(false);

    const both = run([
      { type: 'BRIEF_CHANGED', text: 'Something' },
      { type: 'SITE_SET', site },
    ]);
    expect(canReadBrief(both.context)).toBe(true);
    expect(transition(both, { type: 'INTENT_READY', intent: intent(), briefId: 'b' }).step).toBe(
      'review',
    );
  });

  it('only generates from a confirmed intent', () => {
    const review = run([
      { type: 'BRIEF_CHANGED', text: 'x' },
      { type: 'SITE_SET', site },
      { type: 'INTENT_READY', intent: intent(), briefId: 'b' },
    ]);
    expect(transition(review, { type: 'CONFIRM', intent: intent() }).step).toBe('review');
    expect(transition(review, { type: 'CONFIRM', intent: confirmedIntent() }).step).toBe(
      'generate',
    );
  });

  it('tracks progress monotonically and auto-advances to Refine when done', () => {
    const generating = run([
      { type: 'BRIEF_CHANGED', text: 'x' },
      { type: 'SITE_SET', site },
      { type: 'INTENT_READY', intent: intent(), briefId: 'b' },
      { type: 'CONFIRM', intent: confirmedIntent() },
      { type: 'GENERATION_STARTED' },
      { type: 'GENERATION_PROGRESS', stage: 4 },
      { type: 'GENERATION_PROGRESS', stage: 2 },
    ]);
    expect(generating.context.generation).toMatchObject({ status: 'running', stage: 4 });
    const done = transition(generating, { type: 'GENERATION_DONE', variant: variant() });
    expect(done.step).toBe('refine');
    expect(done.context.variant).not.toBeNull();
  });

  it('keeps the brief on failure, allows retry, and cancel returns to Review', () => {
    const generating = run([
      { type: 'BRIEF_CHANGED', text: 'keep me' },
      { type: 'SITE_SET', site },
      { type: 'INTENT_READY', intent: intent(), briefId: 'b' },
      { type: 'CONFIRM', intent: confirmedIntent() },
      { type: 'GENERATION_STARTED' },
    ]);
    const failed = transition(generating, { type: 'GENERATION_FAILED', message: 'Stopped' });
    expect(failed.step).toBe('generate');
    expect(failed.context.generation).toMatchObject({ status: 'failed', error: 'Stopped' });
    expect(failed.context.briefText).toBe('keep me');

    const retried = transition(failed, { type: 'GENERATION_RETRY' });
    expect(retried.context.generation.status).toBe('idle');

    const cancelled = transition(generating, { type: 'GENERATION_CANCELLED' });
    expect(cancelled.step).toBe('review');
    expect(cancelled.context.intent?.status).toBe('awaiting_review');
  });

  it('ignores a late result after cancelling', () => {
    const generating = run([
      { type: 'BRIEF_CHANGED', text: 'x' },
      { type: 'SITE_SET', site },
      { type: 'INTENT_READY', intent: intent(), briefId: 'b' },
      { type: 'CONFIRM', intent: confirmedIntent() },
      { type: 'GENERATION_STARTED' },
    ]);
    const cancelled = transition(generating, { type: 'GENERATION_CANCELLED' });
    expect(transition(cancelled, { type: 'GENERATION_DONE', variant: variant() })).toBe(cancelled);
  });

  it('supports undo of design updates in Refine', () => {
    const refine = toRefine();
    const first = refine.context.variant!;
    const next = { ...variant(), id: 'v2' };
    const updated = transition(refine, {
      type: 'DESIGN_UPDATED',
      intent: confirmedIntent(),
      variant: next,
    });
    expect(updated.context.variant?.id).toBe('v2');
    expect(updated.context.history).toHaveLength(1);

    const undone = transition(updated, { type: 'UNDO' });
    expect(undone.context.variant).toBe(first);
    expect(undone.context.history).toHaveLength(0);
    expect(transition(undone, { type: 'UNDO' })).toBe(undone);
  });

  it('toggles locks', () => {
    const refine = toRefine();
    const locked = transition(refine, { type: 'TOGGLE_LOCK', elementId: 'bl-1' });
    expect(locked.context.locked).toEqual(['bl-1']);
    expect(transition(locked, { type: 'TOGGLE_LOCK', elementId: 'bl-1' }).context.locked).toEqual(
      [],
    );
  });

  it('moves to Export only with a variant, and back to Refine', () => {
    const refine = toRefine();
    const exporting = transition(refine, { type: 'EXPORT' });
    expect(exporting.step).toBe('export');
    expect(transition(exporting, { type: 'GO_TO', step: 'refine' }).step).toBe('refine');
    expect(transition(initialState(), { type: 'EXPORT' }).step).toBe('describe');
  });

  it('guards direct navigation and resolves unreachable steps', () => {
    const empty = initialState();
    for (const step of STEPS) {
      expect(canEnter(step, empty.context)).toBe(step === 'describe');
    }
    expect(transition(empty, { type: 'GO_TO', step: 'refine' }).step).toBe('describe');
    expect(resolveStep('export', empty.context)).toBe('describe');

    const refine = toRefine();
    expect(furthestStep(refine.context)).toBe('refine');
    expect(canEnter('generate', refine.context)).toBe(false);
    expect(transition(refine, { type: 'GO_TO', step: 'review' }).step).toBe('review');
    expect(transition(refine, { type: 'GO_TO', step: 'describe' }).step).toBe('describe');
  });

  it('remembers a basic reading and replaces it when the brief is read again', () => {
    const review = run([
      { type: 'BRIEF_CHANGED', text: 'A medieval town' },
      { type: 'SITE_SET', site },
      { type: 'INTENT_READY', intent: intent(), briefId: 'b1', readingFallback: 'unavailable' },
    ]);
    expect(review.step).toBe('review');
    expect(review.context.readingFallback).toBe('unavailable');
    const fresh = { ...intent(), id: 'fresh' };
    const reread = transition(review, {
      type: 'INTENT_REREAD',
      intent: fresh,
      readingFallback: null,
    });
    expect(reread.step).toBe('review');
    expect(reread.context.intent?.id).toBe('fresh');
    expect(reread.context.readingFallback).toBeNull();
    expect(reread.context.briefId).toBe('b1');
    // only on Review
    const refine = toRefine();
    expect(
      transition(refine, { type: 'INTENT_REREAD', intent: fresh, readingFallback: null }),
    ).toBe(refine);
    expect(refine.context.readingFallback).toBeNull();
  });
});
