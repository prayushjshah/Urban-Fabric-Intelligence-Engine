import { describe, expect, it } from 'vitest';
import { mockCodeCheck, mockSuggestions } from '@/api/codeFixtures';
import {
  constraintsRequest,
  effectiveInputs,
  effectivePack,
  effectiveZone,
  getSiteRules,
  inputLabel,
  MAX_HEADLINE_INPUTS,
  openQuestions,
  packChipLabel,
  siteRulesStore,
} from './siteRules';

describe('site rules', () => {
  const suggestions = mockSuggestions('site-1');

  it('follows the location suggestion until the designer chooses', () => {
    const choice = { siteId: 'site-1', codePack: null, inputs: {} };
    expect(effectivePack(choice, suggestions)).toBe('dcpr');
    expect(effectiveInputs(choice, suggestions, 'dcpr')).toEqual({ area_type: 'suburbs' });
    expect(packChipLabel('dcpr', 'suburbs')).toBe('Mumbai DCPR 2034 · Suburbs');
    const unavailable = {
      ...suggestions,
      code_pack: { ...suggestions.code_pack, available: false },
    };
    expect(effectivePack(choice, unavailable)).toBe('generic');
    expect(effectivePack({ ...choice, codePack: 'generic' }, suggestions)).toBe('generic');
  });

  it('asks the most important missing inputs first, in plain words', () => {
    const check = mockCodeCheck('site-1', 'dcpr', {}, false, 18);
    const questions = openQuestions(check, { area_type: 'suburbs' });
    const names = questions.map((q) => q.name);
    expect(names.slice(0, MAX_HEADLINE_INPUTS)).toEqual(['zone', 'use', 'building_type']);
    expect(names).not.toContain('area_type');
    expect(names).not.toContain('road_width_m'); // taken from the road in the file
    expect(questions.map(inputLabel).join(' ')).not.toMatch(/Reg\.|Table/);
  });

  it('builds the constraints request and forgets inputs when the site or pack changes', () => {
    expect(
      constraintsRequest('dcpr', { area_type: 'suburbs', zone: 'residential' }, undefined),
    ).toEqual({ code_pack: 'dcpr', zone: 'residential', inputs: { area_type: 'suburbs' } });
    expect(constraintsRequest('generic', { zone: 'x' }, { fsi_max: 2 })).toEqual({
      code_pack: 'generic',
      zone: 'x',
      user_limits: { fsi_max: 2 },
    });
    const store = siteRulesStore.getState();
    store.setInput('p', 's1', 'zone', 'commercial');
    expect(getSiteRules('p', 's1').inputs).toEqual({ zone: 'commercial' });
    store.setInput('p', 's1', 'zone', undefined);
    expect(getSiteRules('p', 's1').inputs).toEqual({});
    store.setInput('p', 's1', 'use', 'mixed');
    store.setPack('p', 's1', 'generic');
    expect(getSiteRules('p', 's1')).toEqual({ siteId: 's1', codePack: 'generic', inputs: {} });
    expect(getSiteRules('p', 's2').codePack).toBeNull();
  });

  it('shows the data-driven zone in the chip and lets the site service apply it (W2a)', () => {
    const choice = { siteId: 'site-1', codePack: null, inputs: {} };
    const zone = effectiveZone(choice, suggestions, 'dcpr');
    expect(zone).toMatchObject({ value: 'residential', source: 'data' });
    expect(zone?.reason).toMatch(/land use mapped/);
    expect(packChipLabel('dcpr', 'suburbs', 'Residential')).toBe(
      'Mumbai DCPR 2034 · Suburbs · Residential',
    );
    // the suggestion is not sent back as the designer's zone: the brief goes along instead
    const request = constraintsRequest(
      'dcpr',
      effectiveInputs(choice, suggestions, 'dcpr'),
      undefined,
      'brief-1',
    );
    expect(request).toEqual({
      code_pack: 'dcpr',
      inputs: { area_type: 'suburbs' },
      brief_id: 'brief-1',
    });
    const chosen = { ...choice, inputs: { zone: 'commercial' } };
    expect(effectiveZone(chosen, suggestions, 'dcpr')).toEqual({
      value: 'commercial',
      source: 'user',
      reason: null,
    });
    expect(constraintsRequest('dcpr', chosen.inputs, undefined, 'brief-1')).toEqual({
      code_pack: 'dcpr',
      zone: 'commercial',
      inputs: {},
    });
    expect(effectiveZone(choice, suggestions, 'generic')).toBeNull();
  });
});
