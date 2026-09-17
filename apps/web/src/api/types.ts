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
