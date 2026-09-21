import { describe, expect, it } from 'vitest';
import {
  breaksRulesText,
  buildingsText,
  groupViolations,
  notCheckedNeeds,
  notCheckedText,
  splitReport,
  violationNumbers,
  type Unchecked,
  type Violation,
} from './group';

const CLAUSE = 'Reg. 41(2)(i)(a), Table A, columns 3 and 5 (light & ventilation)';

const side: Violation = {
  constraint_id: '01J0000000000000000000000A',
  message: '2 buildings are closer to the side boundary than allowed.',
  actual: 2.4,
  limit: 3.6,
  element_ids: ['bl-1', 'bl-2'],
  kind: 'setback_side',
  outcome: 'below_min',
  unit: 'm',
  source: 'code',
  code_ref: { pack: 'dcpr', clause: CLAUSE, rule_id: 'dcpr.41.2.table_a.side_open_space' },
  review_status: 'needs_expert_review',
};

const rear: Violation = {
  ...side,
  constraint_id: '01J0000000000000000000000B',
  message: '1 building is closer to the rear boundary than allowed.',
  element_ids: ['bl-3'],
  kind: 'setback_rear',
  code_ref: { pack: 'dcpr', clause: CLAUSE, rule_id: 'dcpr.41.2.table_a.rear_open_space' },
};

const road: Violation = {
  constraint_id: '01J0000000000000000000000C',
  message: 'Reg. 19 Table 6 has no case for buildings above 32 m on this road.',
  actual: 34,
  limit: 32,
  element_ids: ['bl-1'],
  kind: 'road_width_min',
  outcome: 'no_matching_case',
  unit: 'm',
  source: 'code',
  code_ref: { pack: 'dcpr', clause: 'Reg. 19, Table 6' },
  review_status: 'verified',
};

const userFsi: Violation = {
  constraint_id: '01J0000000000000000000000D',
  message: 'FSI 2.7 is above your limit of 2.5.',
  actual: 2.7,
  limit: 2.5,
  element_ids: [],
  kind: 'fsi_max',
  outcome: 'above_max',
  unit: 'ratio',
  source: 'user',
};

const envelope: Violation = {
  constraint_id: '01J0000000000000000000000E',
  message: 'The tallest building is above the site height cap.',
  actual: 310,
  limit: 300,
  kind: 'height_max',
  outcome: 'above_max',
  unit: 'm',
  source: 'site',
};

/** A pre-RFC-0006 violation: only the plain message. */
const legacy: Violation = {
  constraint_id: '01J0000000000000000000000F',
  message: 'Ground coverage is above the limit.',
  actual: 0.62,
  limit: 0.5,
};

describe('groupViolations', () => {
  it('groups code rules by clause, then your limits, site limits and other rules', () => {
    const groups = groupViolations([legacy, userFsi, side, envelope, road, rear]);
    expect(groups.map((g) => g.title)).toEqual([
      CLAUSE,
      'Reg. 19, Table 6',
      'Your limits',
      'Site limits',
      'Other rules',
    ]);
    const table = groups[0]!;
    expect(table.kind).toBe('code');
    expect(table.source).toBe('Mumbai DCPR 2034');
    expect(table.items.map((i) => i.message)).toEqual([side.message, rear.message]);
    expect(table.items.map((i) => i.buildings)).toEqual([2, 1]);
  });

  it('marks code rules not yet verified by a planner, and only those', () => {
    const groups = groupViolations([side, road, userFsi]);
    const flags = groups.flatMap((g) => g.items.map((i) => i.unverified));
    expect(flags).toEqual([true, false, false]);
  });

  it('does not claim a review status the engine did not send', () => {
    const unknown: Violation = { ...side };
    delete unknown.review_status;
    expect(groupViolations([unknown])[0]!.items[0]!.unverified).toBe(false);
  });

  it('falls back to the message under "Other rules" when the new fields are missing', () => {
    const groups = groupViolations([legacy, { ...side, code_ref: undefined, source: 'code' }]);
    expect(groups).toHaveLength(1);
    expect(groups[0]!.title).toBe('Other rules');
    expect(groups[0]!.source).toBeNull();
    expect(groups[0]!.items.map((i) => i.message)).toEqual([legacy.message, side.message]);
    expect(groups[0]!.items[0]!.buildings).toBe(0);
  });

  it('keeps rule ids and numbers for the advanced detail', () => {
    const [table] = groupViolations([side]);
    expect(table!.items[0]!.detail).toEqual({
      ruleId: 'dcpr.41.2.table_a.side_open_space',
      numbers: 'Design 2.4 m, at least 3.6 m',
    });
  });

  it('is empty for a compliant design', () => {
    expect(groupViolations([])).toEqual([]);
  });
});

describe('violation wording', () => {
  it('states the numbers with their unit and direction', () => {
    expect(violationNumbers(userFsi)).toBe('Design 2.7, at most 2.5');
    expect(violationNumbers(road)).toBe('Design 34 m; the rule only covers up to 32 m');
    expect(violationNumbers({ ...legacy, unit: 'share', outcome: 'above_max' })).toBe(
      'Design 62%, at most 50%',
    );
    expect(violationNumbers(legacy)).toBe('Design 0.62, limit 0.5');
  });

  it('counts rules and buildings in plain words', () => {
    expect(breaksRulesText(1)).toBe('Breaks 1 rule');
    expect(breaksRulesText(3)).toBe('Breaks 3 rules');
    expect(buildingsText(0)).toBe('');
    expect(buildingsText(1)).toBe('1 building');
    expect(buildingsText(2)).toBe('2 buildings');
  });

  it('never counts a rule that could not be checked as broken (RFC-0015)', () => {
    const unchecked: Unchecked = {
      constraint_id: '01J0000000000000000000000U',
      message: "5 DCPR rules could not be checked because the site's 'zone' is not set (…).",
      needs: ['zone'],
      rule_count: 5,
    };
    const now = splitReport({ passed: false, violations: [side], unchecked: [unchecked] });
    expect(now.broken).toEqual([side]);
    expect(notCheckedText(now.unchecked)).toBe('5 rules not checked');
    expect(notCheckedNeeds(now.unchecked)).toBe("the site's zone");
    // older variants carried it as a violation: it is moved, not shown as "Breaks 1 rule"
    const legacy: Violation = {
      constraint_id: unchecked.constraint_id,
      message: unchecked.message,
      actual: 0,
      limit: 0,
      element_ids: [],
      outcome: 'no_matching_case',
      unit: 'none',
      source: 'code',
    };
    const old = splitReport({ passed: false, violations: [legacy, road] });
    expect(old.broken).toEqual([road]);
    expect(old.unchecked.map((u) => u.needs)).toEqual([['zone']]);
    expect(notCheckedText(old.unchecked)).toBe('1 rule not checked');
  });
});
