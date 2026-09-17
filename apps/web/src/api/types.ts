import type {
  DesignIntent,
  DesignVariant,
  ExportBundle,
  Lock,
  Polygon,
  Problem,
  Provenance,
  SiteContext,
  UserLimits,
} from '@pingala/schema';

export type {
  DesignIntent,
  DesignVariant,
  ExportBundle,
  Lock,
  Polygon,
  Problem,
  Provenance,
  SiteContext,
  UserLimits,
};

/** Shapes from contracts/public-api.openapi.yaml `components.schemas`. */
export interface Project {
  id: string;
  name: string;
  units: 'metric' | 'imperial';
  created_at: string;
  /** Client convenience (not in the public contract yet): last opened, for sorting. */
  updated_at?: string;
  /** Client convenience: one-line status shown on the project card. */
  status_label?: string;
}

export interface ProjectCreate {
  name: string;
  units?: 'metric' | 'imperial';
}

export interface BriefCreate {
  text: string;
  reference_sample_ids?: string[];
  user_limits?: UserLimits;
}

/** `ups:Brief` (not yet generated into @pingala/schema). */
export interface Brief {
  id: string;
  project_id: string;
  text: string;
  language?: string;
  reference_sample_ids: string[];
  user_limits?: UserLimits;
}

export type JobKind = 'generation' | 'regeneration' | 'export' | 'fingerprint';
export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface Job {
  id: string;
  kind: JobKind;
  status: JobStatus;
  progress?: { stage: number; of: number; label: string };
  result_ids?: string[];
}

export interface GenerationRequest {
  intent_id: string;
  n_variants?: number;
  seed?: number;
  locks?: Lock[];
}

export interface ExportRequest {
  formats: ExportFormat[];
  allow_violations?: boolean;
}

export type ExportFormat = ExportBundle['formats'][number];

export interface Explanation {
  statement: string;
  rationale: string;
  provenance: Provenance;
}

export interface PrecedentMatch {
  sample_id: string;
  name: string;
  similarity: number;
  headline_metrics?: Record<string, number>;
}

export interface ShareLink {
  id: string;
  url: string;
  permission: 'view' | 'view_comment' | 'view_export';
}

export type IntentEdit =
  { text: string } | { patch: { op: string; path: string; value?: unknown }[] };

/** An adjacent road the designer knows about (site processor `RoadInput`). */
export interface RoadInput {
  width_m: number;
  side?: 'north' | 'south' | 'east' | 'west';
  name?: string;
}

/** Optional details sent with a site boundary. */
export interface SiteOptions {
  adjacent_roads?: RoadInput[];
  crs?: string;
  units?: string;
}

/** One input a code pack reads (from the pack's `inputs`, e.g. DCPR `zone`). */
export interface CodeInputSpec {
  name: string;
  description: string;
  type?: 'number' | 'boolean' | 'string';
  enum?: string[];
  labels?: Record<string, string>;
  /** Set when the site processor fills this in itself (plot area, road width). */
  derived_from_site?: string;
}

export interface CodePack {
  id: string;
  title: string;
  version: string;
  jurisdiction?: string;
  inputs: CodeInputSpec[];
  disclaimer?: string;
}

/** `GET /sites/{id}/suggestions`. */
export interface SiteSuggestions {
  site_id: string;
  location: { lon: number; lat: number; basis: string } | null;
  needs_map_pin: boolean;
  code_pack: { id: string; title: string; available: boolean; reason: string };
  inputs: { area_type?: { value: string; label: string; reason: string } };
  reading_notes: string[];
  message: string;
}

export interface CodeAdvisory {
  rule_id: string;
  clause: string;
  kind: string;
  value: number | string | boolean | null;
  unit: string | null;
  message: string;
}

/** A hard limit the code pack could not check because a site detail is missing. */
export interface UncheckedLimit {
  rule_id: string;
  clause: string;
  kind: string;
  needs: string[];
  /** `site`: a site detail is missing (ask). `design`: depends on building height/use (not asked). */
  waiting_for?: 'site' | 'design';
}

/** `GET /sites/{id}/code-check`. */
export interface CodeCheck {
  site_id: string;
  pack: string;
  title: string;
  version: string;
  applied: boolean;
  complete: boolean;
  inputs_used: Record<string, unknown>;
  derived_inputs: Record<string, string>;
  missing_inputs: (CodeInputSpec & { rule_ids: string[] })[];
  advisories: CodeAdvisory[];
  needs_review: string[];
  unmatched: string[];
  /** Hard limits skipped for missing site details. Never silent (Constitution V). */
  unchecked_limits?: UncheckedLimit[];
  notice?: string;
}

export type CodeInputValue = string | number | boolean;

export interface ConstraintsInput {
  code_pack: string;
  zone?: string;
  inputs?: Record<string, CodeInputValue>;
  user_limits?: UserLimits;
}

export interface ConstraintsResult {
  site: SiteContext;
  /** Code inputs the pack still needs (`X-Pingala-Missing-Inputs`). */
  missing_inputs: string[];
}

/** Events on `/projects/{projectId}/events` (server-sent events). */
export type ProjectEvent =
  | { type: 'job.progress'; job: Job }
  | { type: 'job.succeeded'; job: Job }
  | { type: 'job.failed'; job: Job; problem: Problem }
  | { type: 'job.cancelled'; job: Job };

export class ApiError extends Error {
  readonly problem: Problem;
  readonly status: number;
  constructor(problem: Problem, status = 400) {
    super(problem.message);
    this.name = 'ApiError';
    this.problem = problem;
    this.status = status;
  }
}
