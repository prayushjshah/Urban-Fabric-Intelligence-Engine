import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GENERATION_STAGES } from './stages';
import { createMockApi } from './mock';
import {
  ApiError,
  isEditReply,
  splitChangeSummary,
  type DesignIntent,
  type EditReply,
  type ProjectEvent,
} from './types';

describe('mock API', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  const settle = async <T>(promise: Promise<T>) => {
    await vi.runAllTimersAsync();
    return promise;
  };

  it('rejects unsupported site files with a plain-language problem', async () => {
    const api = createMockApi();
    const upload = api.uploadSite('p', new File(['x'], 'site.pdf'));
    const assertion = expect(upload).rejects.toBeInstanceOf(ApiError);
    await vi.runAllTimersAsync();
    await assertion;
  });

  it('carries brief confidentiality from the project setting (RFC-0003)', async () => {
    const api = createMockApi();
    const project = await settle(api.createProject({ name: 'Client work' }));
    expect(project.confidentiality).toBe('standard');
    const open = await settle(api.submitBrief(project.id, { text: 'Homes around a square' }));
    expect(open.confidentiality).toBe('standard');
    expect(open.language).toBe('en');
    const marked = await settle(
      api.submitBrief(project.id, { text: 'Offices', confidentiality: 'restricted' }),
    );
    expect(marked.confidentiality).toBe('restricted');

    const updated = await settle(api.updateProject(project.id, { confidentiality: 'restricted' }));
    expect(updated.confidentiality).toBe('restricted');
    const listed = await settle(api.listProjects());
    expect(listed.find((p) => p.id === project.id)?.confidentiality).toBe('restricted');
    // a brief is never less restricted than its project
    const later = await settle(
      api.submitBrief(project.id, { text: 'A park', confidentiality: 'standard' }),
    );
    expect(later.confidentiality).toBe('restricted');

    const missing = expect(
      api.updateProject('nope', { confidentiality: 'restricted' }),
    ).rejects.toMatchObject({ problem: { code: 'NOT_FOUND' } });
    await vi.runAllTimersAsync();
    await missing;
  });

  it('runs brief → intent → confirm → generation with eight plain-language stages', async () => {
    const api = createMockApi();
    const project = await settle(api.createProject({ name: 'Test' }));
    const site = await settle(api.uploadSite(project.id, new File(['x'], 'site.dxf')));
    const brief = await settle(api.submitBrief(project.id, { text: 'A medieval town' }));
    const intent = await settle(api.interpretIntent({ brief_id: brief.id, site_id: site.id }));
    expect(intent.status).toBe('awaiting_review');

    const early = expect(
      api.startGeneration(project.id, { intent_id: intent.id }),
    ).rejects.toMatchObject({
      problem: { code: 'INTENT_NOT_CONFIRMED' },
    });
    await vi.runAllTimersAsync();
    await early;

    await settle(api.confirmIntent(intent.id));
    const events: ProjectEvent[] = [];
    api.subscribe(project.id, (e) => events.push(e));
    const job = await settle(api.startGeneration(project.id, { intent_id: intent.id }));
    await vi.runAllTimersAsync();

    const labels = events
      .filter((e) => e.type === 'job.progress')
      .map((e) => e.job.progress?.label);
    expect(labels).toEqual([...GENERATION_STAGES]);
    const done = events.at(-1);
    expect(done?.type).toBe('job.succeeded');
    expect(done?.job.id).toBe(job.id);
    const variant = await settle(api.getVariant(done!.job.result_ids![0]!));
    expect(variant.buildings.length).toBeGreaterThan(0);
    expect(variant.intent_id).toBe(intent.id);
  });

  it('interprets chat edits into headline changes with a summary', async () => {
    const api = createMockApi();
    const seeded = api.seedJourney('p', { confirmed: true, withVariant: true });
    const child = (await settle(
      api.editIntent(seeded.intent.id, { text: 'make the buildings taller' }),
    )) as DesignIntent;
    expect(child.headline.height.value).toBe('high');
    expect(child.parent_intent_id).toBe(seeded.intent.id);
    expect(child.change_summary).toMatch(/heights/i);
    expect(child.affected_stages).toContain(4);

    const unclear = (await settle(
      api.editIntent(seeded.intent.id, { text: 'hmm' }),
    )) as DesignIntent;
    expect(unclear.affected_stages).toEqual([]);
  });

  it('asks instead of guessing, and reads the answer with its question', async () => {
    const api = createMockApi();
    const seeded = api.seedJourney('p', { confirmed: true, withVariant: true });
    const reply = await settle(api.editIntent(seeded.intent.id, { text: 'make it better' }));
    expect(isEditReply(reply) && reply.question).toMatch(/\?$/);

    const answer = await settle(
      api.editIntent(seeded.intent.id, {
        text: 'taller',
        follow_up: { request: 'make it better', question: (reply as EditReply).question! },
      }),
    );
    expect(isEditReply(answer)).toBe(false);
    expect(splitChangeSummary((answer as DesignIntent).change_summary).understood).toMatch(
      /heights/i,
    );
  });

  it('offers options for "less dense" and applies the one picked, once', async () => {
    const api = createMockApi();
    const seeded = api.seedJourney('p', { confirmed: true, withVariant: true });
    const reply = await settle(api.editIntent(seeded.intent.id, { text: 'make it less dense' }));
    if (!isEditReply(reply)) throw new Error('expected a question');
    expect(reply.options?.map((o) => o.label)).toEqual([
      'Fewer, taller buildings',
      'Lower and spread out',
      'Simply less built',
    ]);
    expect(reply.allow_custom).toBe(true);
    expect(reply.options?.[0]).not.toHaveProperty('headline');
    const turnId = reply.turn_id!;
    const child = (await settle(
      api.editIntent(seeded.intent.id, { choice: { turn_id: turnId, option_id: 'c' } }),
    )) as DesignIntent & { edit_turn?: { id: string } };
    expect(child.headline.density.value).toBe('low');
    expect(child.change_summary).toMatch(/^Simply less built:/);
    expect(child.edit_turn?.id).toBe(turnId);
    // the same pick again returns the same intent; another option is stale
    const again = (await settle(
      api.editIntent(seeded.intent.id, { choice: { turn_id: turnId, option_id: 'c' } }),
    )) as DesignIntent;
    expect(again.id).toBe(child.id);
    const stale = api.editIntent(seeded.intent.id, {
      choice: { turn_id: turnId, option_id: 'a' },
    });
    const assertion = expect(stale).rejects.toMatchObject({ problem: { code: 'CONFLICT' } });
    await vi.runAllTimersAsync();
    await assertion;
    // a clear request applies directly
    const direct = await settle(api.editIntent(seeded.intent.id, { text: 'taller' }));
    expect(isEditReply(direct)).toBe(false);
    const feedback = await settle(api.editFeedback(turnId, { outcome: 'undone' }));
    expect(feedback.follow_up).toBe('Not what you meant? Tell me more.');
  });

  it("says what can't be done yet", async () => {
    const api = createMockApi();
    const seeded = api.seedJourney('p', { confirmed: true, withVariant: true });
    const only = await settle(
      api.editIntent(seeded.intent.id, { text: 'move the park to the north corner' }),
    );
    expect(isEditReply(only) && only.unsupported).toMatch(/can't be moved yet/);

    const both = (await settle(
      api.editIntent(seeded.intent.id, { text: 'taller, and move the park north' }),
    )) as DesignIntent;
    const { understood, cantDo } = splitChangeSummary(both.change_summary);
    expect(understood).toMatch(/heights/i);
    expect(cantDo).toMatch(/can't be moved yet/);
  });

  it('explains a building with its rule and provenance', async () => {
    const api = createMockApi();
    const { variant } = api.seedJourney('p', { confirmed: true, withVariant: true });
    const building = variant!.buildings[0]!;
    const why = await settle(api.explain(variant!.id, { element: building.id }));
    expect(why.statement).toBeTruthy();
    expect(why.provenance.source).toBeDefined();
  });

  it('suggests building rules, lists what the code still needs and applies them', async () => {
    const api = createMockApi();
    const site = await settle(
      api.uploadSite('p', new File(['x'], 'site.geojson'), {
        adjacent_roads: [{ width_m: 18, side: 'south' }],
      }),
    );
    const suggestions = await settle(api.siteSuggestions(site.id));
    expect(suggestions.code_pack).toMatchObject({ id: 'dcpr', available: true });
    const before = await settle(api.codeCheck(site.id, { code_pack: 'dcpr' }));
    expect(before.missing_inputs.map((m) => m.name)).toContain('zone');
    expect(before.inputs_used.road_width_m).toBe(18);

    const early = expect(
      api.applyConstraints(site.id, { code_pack: 'dcpr' }),
    ).rejects.toMatchObject({ problem: { code: 'CONFLICT' } });
    await vi.runAllTimersAsync();
    await early;

    await settle(api.confirmSite(site.id));
    const { site: constrained, missing_inputs } = await settle(
      api.applyConstraints(site.id, {
        code_pack: 'dcpr',
        zone: 'residential',
        inputs: { area_type: 'suburbs' },
      }),
    );
    expect(constrained.status).toBe('constrained');
    expect(constrained.code_pack).toMatchObject({ id: 'dcpr', zone: 'residential' });
    expect(missing_inputs).not.toContain('zone');
    const after = await settle(api.codeCheck(site.id));
    expect(after.applied).toBe(true);
    expect(after.advisories.length).toBeGreaterThan(0);
    const packs = await settle(api.listCodePacks());
    expect(packs.map((p) => p.id)).toEqual(['dcpr', 'generic']);
  });

  it('makes a scored options study, streams it and ranks it best first (US4)', async () => {
    const api = createMockApi();
    const seeded = api.seedJourney('p', { confirmed: true, withVariant: true });
    const events: ProjectEvent[] = [];
    api.subscribe('p', (e) => events.push(e));
    const job = await settle(
      api.startGeneration('p', {
        intent_id: seeded.intent.id,
        n_variants: 10,
        strategy: 'options',
      }),
    );
    await vi.runAllTimersAsync();

    const progress = events.filter((e) => e.type === 'job.progress');
    expect(progress.map((e) => e.job.result_ids?.length)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
    expect(events.at(-1)?.type).toBe('job.succeeded');

    const listing = await settle(api.getOptions(job.id));
    expect(listing).toMatchObject({ status: 'succeeded', phase: 'done', requested: 10, ready: 10 });
    const overall = listing.options.map((o) => o.scores.overall);
    expect(overall).toEqual([...overall].sort((a, b) => b - a));
    expect(listing.options.filter((o) => o.as_briefed)).toHaveLength(1);
    expect(listing.options.every((o) => o.passed && o.fsi_permissible === 2.5)).toBe(true);

    const pick = listing.options.find((o) => !o.as_briefed)!;
    // RFC-0008: typed fields, plus the old block_metrics carrier for one release (dual write).
    const option = await settle(api.getVariant(pick.variant_id));
    expect(option.option).toMatchObject({ label: pick.label, index: pick.index });
    expect(option.option).not.toHaveProperty('front');
    expect(option.scores.open_space).toBe(pick.scores.open_space);
    expect(option.metrics.fsi_permissible).toBe(2.5);
    expect(option.metrics.block_metrics).toMatchObject({
      option: { label: pick.label, fsi_permissible: 2.5, front: null },
    });
    const promoted = await settle(api.promoteVariant(pick.variant_id, seeded.intent.id));
    expect(promoted.variant).toMatchObject({ id: pick.variant_id, status: 'promoted' });
    expect(promoted.intent).toMatchObject({
      parent_intent_id: seeded.intent.id,
      status: 'confirmed',
    });
    expect(promoted.intent.massing.height_mean.value).toBe(
      pick.changes?.find((c) => c.path === '/massing/height_mean')?.value,
    );
  });

  it('explains the gap between a tall brief and the design, and stays quiet otherwise', async () => {
    const api = createMockApi();
    const tall = api.seedJourney('tall', { confirmed: true, withVariant: false });
    const project = await settle(api.createProject({ name: 'Towers' }));
    const brief = await settle(
      api.submitBrief(project.id, { text: '40-storey towers around a big central park' }),
    );
    const intent = await settle(api.interpretIntent({ brief_id: brief.id, site_id: tall.site.id }));
    expect(intent.headline.height.value).toBe('high');
    expect(intent.reading_fallback).toBeUndefined();
    const confirmed = await settle(api.confirmIntent(intent.id));
    const job = await settle(api.startGeneration(project.id, { intent_id: confirmed.id }));
    await vi.runAllTimersAsync();
    const done = await settle(api.getJob(job.id));
    const variant = await settle(api.getVariant(done.result_ids![0]!));
    const gap = await settle(api.briefGap(variant.id));
    expect(gap.limited).toBe(gap.items.filter((i) => i.status === 'limited').length);
    expect(gap.limited).toBeGreaterThanOrEqual(2);
    expect(gap.headline).toMatch(
      /^You asked for 40-storey towers\. Here the rules allow about \d+ floors/,
    );
    expect(gap.items[0]?.reason?.code_ref?.rule_id).toBe('dcpr.19.table6.min_road_width');
    expect(gap.items[1]?.text).toContain('still requires parking');

    const plain = api.seedJourney('plain', { confirmed: true, withVariant: true });
    const quiet = await settle(api.briefGap(plain.variant!.id));
    expect(quiet).toMatchObject({ headline: null, limited: 0, items: [] });
  });

  it('reports Explore mode designs against the code and never relabels them (RFC-0018)', async () => {
    const api = createMockApi();
    // existing projects were migrated to Comply mode; new ones start in Explore mode
    const listed = await settle(api.listProjects());
    expect(listed.find((p) => p.id === 'demo')?.mode).toBe('comply');
    const project = await settle(api.createProject({ name: 'Towers' }));
    expect(project.mode).toBe('explore');

    const site = await settle(api.uploadSite(project.id, new File(['x'], 'site.dxf')));
    await settle(api.confirmSite(site.id));
    await settle(api.applyConstraints(site.id, { code_pack: 'dcpr', zone: 'residential' }));
    const brief = await settle(api.submitBrief(project.id, { text: 'Dense towers' }));
    const intent = await settle(api.interpretIntent({ brief_id: brief.id, site_id: site.id }));
    expect(intent.mode).toBe('explore');
    expect(intent.conflicts.map((c) => c.resolution)).toEqual(['reported_as_baseline']);
    expect(
      intent.massing.fsi_basis?.chain.filter((s) => s.status === 'no_data' && s.ask),
    ).toHaveLength(2);

    await settle(api.confirmIntent(intent.id));
    const events: ProjectEvent[] = [];
    api.subscribe(project.id, (e) => events.push(e));
    await settle(api.startGeneration(project.id, { intent_id: intent.id }));
    await vi.runAllTimersAsync();
    const made = await settle(api.getVariant(events.at(-1)!.job.result_ids![0]!));
    expect(made.mode).toBe('explore');
    expect(made.constraint_report.passed).toBe(true);
    expect(made.metrics.fsi_permissible).toBeUndefined();
    const baseline = made.constraint_report.baseline!;
    expect(baseline).toMatchObject({ pack: 'dcpr', label: 'DCPR 2034', status: 'exceeds' });
    expect(baseline.fsi_permissible).toBe(2.5);
    expect(baseline.items[0]).toMatchObject({ kind: 'fsi_max', limit: 2.5, outcome: 'above_max' });
    expect(baseline.items[0]!.delta).toBeGreaterThan(0);

    // switching to Comply mode changes new designs only
    const switched = await settle(api.updateProject(project.id, { mode: 'comply' }));
    expect(switched).toMatchObject({ mode: 'comply', confidentiality: 'standard' });
    const again = await settle(api.getVariant(made.id));
    expect(again.mode).toBe('explore');
    expect(again.constraint_report.baseline?.status).toBe('exceeds');

    // an Explore design that passed exports without a violation override, labelled beyond its code
    await settle(api.createExport(project.id, made.id, { formats: ['pdf_book'] }));
    await vi.runAllTimersAsync();
    const exported = events.findLast((e) => e.job.kind === 'export');
    const bundle = await settle(api.getExport(exported!.job.result_ids![0]!));
    expect(bundle).toMatchObject({ compliant: false, mode: 'explore' });
    expect(bundle.violation_label).toMatch(/^EXPLORE MODE, NOT COMPLIANT with DCPR 2034/);
    expect(bundle.baseline_note).toContain('not held to DCPR 2034');

    // the same project in Comply mode reads and designs as before
    const intent2 = await settle(api.interpretIntent({ brief_id: brief.id, site_id: site.id }));
    expect(intent2.mode).toBeUndefined();
    expect(intent2.conflicts.map((c) => c.resolution)).toEqual(['auto_resolved_by_constraint']);
  });

  it('carries the mode and a short baseline in the options listing (RFC-0018)', async () => {
    const api = createMockApi();
    const seeded = api.seedJourney('towers', { confirmed: true, withVariant: false });
    expect(seeded.intent.mode).toBeUndefined(); // unknown projects are in Comply mode
    const project = await settle(api.createProject({ name: 'Explore' }));
    const site = await settle(api.uploadSite(project.id, new File(['x'], 'site.dxf')));
    await settle(api.confirmSite(site.id));
    await settle(api.applyConstraints(site.id, { code_pack: 'dcpr', zone: 'residential' }));
    const brief = await settle(api.submitBrief(project.id, { text: 'Dense towers' }));
    const intent = await settle(api.interpretIntent({ brief_id: brief.id, site_id: site.id }));
    await settle(api.confirmIntent(intent.id));
    const job = await settle(
      api.startGeneration(project.id, { intent_id: intent.id, n_variants: 4, strategy: 'options' }),
    );
    await vi.runAllTimersAsync();
    const listing = await settle(api.getOptions(job.id));
    expect(listing.options.every((o) => o.mode === 'explore')).toBe(true);
    expect(listing.options.every((o) => o.fsi_permissible == null)).toBe(true);
    expect(listing.options[0]?.baseline).toMatchObject({
      status: 'exceeds',
      label: 'DCPR 2034',
      fsi_permissible: 2.5,
    });
    expect(listing.options[0]?.baseline?.items).toBeGreaterThan(0);
  });
});
