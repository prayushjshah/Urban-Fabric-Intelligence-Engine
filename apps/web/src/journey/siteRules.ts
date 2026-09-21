import { createStore, useStore } from 'zustand';
import type {
  CodeCheck,
  CodeInputSpec,
  CodeInputValue,
  ConstraintsInput,
  SiteSuggestions,
  UserLimits,
} from '@/api';

/**
 * The designer's building-rule choices for a project's site: which code pack, and the code inputs
 * they gave (area type, zone, road width…). Suggestions pre-fill these; nothing is applied until
 * the brief is read (Constitution V/VI: suggested, then confirmed by the designer).
 */

export interface SiteRulesChoice {
  siteId: string;
  /** Chosen code pack; `null` = follow the location suggestion. */
  codePack: string | null;
  inputs: Record<string, CodeInputValue>;
}

interface SiteRulesStore {
  choices: Record<string, SiteRulesChoice>;
  reset: (projectId: string, siteId: string) => void;
  setPack: (projectId: string, siteId: string, pack: string) => void;
  setInput: (
    projectId: string,
    siteId: string,
    name: string,
    value: CodeInputValue | undefined,
  ) => void;
}

const fresh = (siteId: string): SiteRulesChoice => ({ siteId, codePack: null, inputs: {} });

export const siteRulesStore = createStore<SiteRulesStore>()((set, get) => {
  const current = (projectId: string, siteId: string) => {
    const existing = get().choices[projectId];
    return existing && existing.siteId === siteId ? existing : fresh(siteId);
  };
  const put = (projectId: string, choice: SiteRulesChoice) =>
    set({ choices: { ...get().choices, [projectId]: choice } });
  return {
    choices: {},
    reset: (projectId, siteId) => put(projectId, fresh(siteId)),
    setPack: (projectId, siteId, pack) =>
      // Inputs belong to a pack: switching packs starts again.
      put(projectId, { siteId, codePack: pack, inputs: {} }),
    setInput: (projectId, siteId, name, value) => {
      const choice = current(projectId, siteId);
      const inputs = Object.fromEntries(
        Object.entries(choice.inputs).filter(([key]) => key !== name),
      );
      if (value !== undefined && value !== '') inputs[name] = value;
      put(projectId, { ...choice, inputs });
    },
  };
});

export function useSiteRules(projectId: string, siteId: string | undefined): SiteRulesChoice {
  const choice = useStore(siteRulesStore, (s) => s.choices[projectId]);
  if (!siteId) return fresh('');
  return choice && choice.siteId === siteId ? choice : fresh(siteId);
}

export function getSiteRules(projectId: string, siteId: string): SiteRulesChoice {
  const choice = siteRulesStore.getState().choices[projectId];
  return choice && choice.siteId === siteId ? choice : fresh(siteId);
}

// ---------------------------------------------------------------------------------------------
// Plain language

/** Plain names for the limits a code pack sets. */
export const LIMIT_NAMES: Record<string, string> = {
  fsi_max: 'built intensity (FSI)',
  coverage_max: 'ground coverage',
  height_max: 'building height',
  setback_front: 'front setback',
  setback_side: 'side setbacks',
  setback_rear: 'rear setback',
  road_width_min: 'road width',
  parking_min: 'parking',
  use_restriction: 'permitted uses',
  open_space_min: 'open space',
};

/** Unchecked hard limits that wait for a site detail the designer can give. */
export function siteWaitingLimits(check: CodeCheck | undefined) {
  return (check?.unchecked_limits ?? []).filter((u) => (u.waiting_for ?? 'site') === 'site');
}

/** Short "FSI and open space" / "FSI, open space and 2 more" phrase for limits waiting on site details. */
export function uncheckedSummary(check: CodeCheck | undefined): string | null {
  const kinds = [...new Set(siteWaitingLimits(check).map((u) => u.kind))];
  if (!kinds.length) return null;
  const names = kinds.map((k) => LIMIT_NAMES[k] ?? k.replaceAll('_', ' '));
  if (names.length === 1) return names[0] as string;
  if (names.length === 2) return `${names[0]} and ${names[1]}`;
  return `${names[0]}, ${names[1]} and ${names.length - 2} more`;
}

/** Input names that site-dependent unchecked limits are waiting for. */
export function inputsNeededForLimits(check: CodeCheck | undefined): Set<string> {
  return new Set(siteWaitingLimits(check).flatMap((u) => u.needs));
}

export const CODE_PACK_SHORT: Record<string, string> = {
  dcpr: 'Mumbai DCPR 2034',
  udcpr: 'Maharashtra UDCPR',
  gdcr: 'Gujarat GDCR',
  generic: 'No local code',
};

const AREA_SHORT: Record<string, string> = {
  island_city: 'Island City',
  suburbs: 'Suburbs',
  barc_m_ward: 'BARC area, M Ward',
  akse_marve_erangal_crz: 'Akse, Marve, Erangal',
};

/** Short, plain labels for code inputs; the pack's own description is the fallback. */
const INPUT_LABELS: Record<string, string> = {
  area_type: 'Part of the city',
  zone: 'Land-use zone',
  road_width_m: 'Widest road next to the site (m)',
  use: 'Main use',
  building_type: 'Building type',
  building_height_m: 'Tallest planned building (m)',
  plot_width_m: 'Plot width (m)',
  plot_depth_m: 'Plot depth (m)',
  occupancy: 'Use for parking rules',
  plot_use_category: 'Kind of development',
  tenement_carpet_area_m2: 'Typical flat size (sq m)',
  reg33_redevelopment: 'Is this a redevelopment scheme?',
  access_length_m: 'Length of the internal access road (m)',
  area_served_m2: 'Area served by the internal road (sq m)',
  pathway_length_m: 'Longest footpath to a road (m)',
};

const VALUE_LABELS: Record<string, string> = {
  sdz: 'Special development zone',
  ndz: 'No development zone',
  natural_area: 'Natural area',
  green: 'Green zone',
  poz: 'POZ',
  pwfdz: 'PWFDZ',
  high_rise: 'High-rise',
  special_assembly: 'Special or assembly building',
};

/** The inputs worth asking first, most important first. Others wait behind "More details". */
export const INPUT_PRIORITY = [
  'zone',
  'road_width_m',
  'area_type',
  'use',
  'building_type',
  'plot_width_m',
  'plot_depth_m',
  'building_height_m',
];

export const MAX_HEADLINE_INPUTS = 3;

const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

export function inputLabel(spec: CodeInputSpec): string {
  if (INPUT_LABELS[spec.name]) return INPUT_LABELS[spec.name] as string;
  return sentence(spec.description.replace(/\s*\([^)]*\)/g, '').trim() || spec.name);
}

/** The pack description, without clause references, as a hint under the control. */
export function inputHint(spec: CodeInputSpec): string {
  return spec.description.replace(/\s*\((Reg\.|Table)[^)]*\)/g, '').trim();
}

export function valueLabel(spec: CodeInputSpec, value: string): string {
  return spec.labels?.[value] ?? VALUE_LABELS[value] ?? sentence(value.replaceAll('_', ' '));
}

export const isSimpleInput = (spec: CodeInputSpec) =>
  !!spec.enum?.length || spec.type === 'number' || spec.type === 'boolean';

/** Chip text: "Mumbai DCPR 2034 · Suburbs" (· "Residential" once the zone is known). */
export function packChipLabel(
  pack: string,
  areaType: string | undefined,
  zone?: string | undefined,
): string {
  const name = CODE_PACK_SHORT[pack] ?? pack.toUpperCase();
  const area = areaType ? (AREA_SHORT[areaType] ?? sentence(areaType.replaceAll('_', ' '))) : '';
  const parts = [name, area, zone ? sentence(zone.replaceAll('_', ' ')) : ''].filter(Boolean);
  return parts.join(' · ');
}

/**
 * W2a (RFC-0015): the zone the site will get — the designer's choice, else the one the site
 * service suggests from the land use mapped around the site. The suggestion is not sent back:
 * the site service applies it itself and records where it came from.
 */
export function effectiveZone(
  choice: SiteRulesChoice,
  suggestions: SiteSuggestions | undefined,
  pack: string | null,
): { value: string; source: 'user' | 'data' | 'brief'; reason: string | null } | null {
  const chosen = choice.inputs.zone;
  if (typeof chosen === 'string' && chosen) return { value: chosen, source: 'user', reason: null };
  const suggested = suggestions?.inputs.zone;
  if (suggested && pack === suggestions?.code_pack.id) {
    return { value: suggested.value, source: suggested.source, reason: suggested.reason };
  }
  return null;
}

/** The pack the site will use: the designer's choice, else the available suggestion. */
export function effectivePack(
  choice: SiteRulesChoice,
  suggestions: SiteSuggestions | undefined,
): string | null {
  if (choice.codePack) return choice.codePack;
  if (!suggestions) return null;
  return suggestions.code_pack.available ? suggestions.code_pack.id : 'generic';
}

/** Inputs to send: the suggestion's area type (when it applies) under the designer's own. */
export function effectiveInputs(
  choice: SiteRulesChoice,
  suggestions: SiteSuggestions | undefined,
  pack: string | null,
): Record<string, CodeInputValue> {
  const inputs: Record<string, CodeInputValue> = {};
  const suggestedArea = suggestions?.inputs.area_type;
  if (suggestedArea && pack === suggestions?.code_pack.id) inputs.area_type = suggestedArea.value;
  return { ...inputs, ...choice.inputs };
}

/** Missing code inputs the designer hasn't answered yet, most important first. */
export function openQuestions(
  check: CodeCheck | undefined,
  given: Record<string, CodeInputValue>,
): CodeInputSpec[] {
  if (!check) return [];
  const rank = (name: string) => {
    const index = INPUT_PRIORITY.indexOf(name);
    return index === -1 ? INPUT_PRIORITY.length : index;
  };
  return check.missing_inputs
    .filter((spec) => given[spec.name] === undefined && isSimpleInput(spec))
    .sort((a, b) => rank(a.name) - rank(b.name) || a.name.localeCompare(b.name));
}

/** The constraints request for the chosen rules. */
export function constraintsRequest(
  pack: string,
  inputs: Record<string, CodeInputValue>,
  userLimits: UserLimits | undefined,
  briefId?: string,
): ConstraintsInput {
  const { zone, ...rest } = inputs;
  return {
    code_pack: pack,
    ...(typeof zone === 'string' ? { zone } : {}),
    ...(pack === 'generic' ? {} : { inputs: rest }),
    ...(userLimits ? { user_limits: userLimits } : {}),
    // W2a: without a zone, the site's comes from the mapped land use, else the brief's uses
    ...(briefId && pack !== 'generic' && typeof zone !== 'string' ? { brief_id: briefId } : {}),
  };
}
