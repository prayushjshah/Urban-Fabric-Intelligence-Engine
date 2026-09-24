import type {
  BaselineReport,
  Brief,
  BriefReading,
  BriefSignals,
  Confidentiality,
  DesignIntent,
  DesignMode,
  DesignVariant,
  ExportBundle,
  HeadlineMetric,
  Lock,
  Polygon,
  PrecedentHeadline,
  PrecedentMatch,
  Problem,
  Provenance,
  SiteContext,
  UserLimits,
  VectorOrigin,
} from '@pingala/schema';

export type {
  /** RFC-0018, Explore mode: the design against the statutory code it was not held to. */
  BaselineReport,
  /** `ups:Brief` (RFC-0003): the designer's words plus the latest recorded reading. */
  Brief,
  BriefReading,
  BriefSignals,
  Confidentiality,
  DesignIntent,
  /**
   * RFC-0018: `explore` (default for new projects) reports designs against the statutory code
   * without applying it; `comply` makes the code bind. Absent on older records = `comply`.
   */
  DesignMode,
  DesignVariant,
  ExportBundle,
  HeadlineMetric,
  Lock,
  Polygon,
  PrecedentHeadline,
  /**
   * UPS 1.3.0 (RFC-0004): the generated binding, as `/v1/precedents/search` returns it — a
   * compact `headline` (<= 4 values with their analysis versions) and `vector_origins`.
   */
  PrecedentMatch,
  Problem,
  Provenance,
  SiteContext,
  UserLimits,
  VectorOrigin,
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
  /**
   * RFC-0003: `restricted` when the client agreement limits retention. The project's briefs
   * follow it; their stored readings keep no free text and are never used for training.
   */
  confidentiality?: Confidentiality;
  /**
   * RFC-0018: how the statutory code applies to new designs. New projects start in `explore`;
   * projects made before RFC-0018 are `comply`. Each design records its own mode, so changing
   * this never relabels designs already made.
   */
  mode?: DesignMode;
}

export interface ProjectCreate {
  name: string;
  units?: 'metric' | 'imperial';
  /** RFC-0018: default `explore`. */
  mode?: DesignMode;
}

/** Project settings (`PATCH /projects/{id}`): either or both. */
export type ProjectUpdate =
  | { confidentiality: Confidentiality; mode?: DesignMode }
  | { confidentiality?: Confidentiality; mode: DesignMode };

/** A journey step as the server records it (`JourneyStep`). */
export type JourneyStepName = 'describe' | 'review' | 'generate' | 'refine' | 'export';

/**
 * `GET /projects/{id}/state` (T043): where the designer left the project, with the records the
 * journey rebuilds itself from. Objects a module no longer has are null.
 */
export interface ProjectState {
  project: Project;
  step: JourneyStepName;
  brief: Brief | null;
  site: SiteContext | null;
  /** The working intent. */
  intent: DesignIntent | null;
  /** The project's intents and their edits, newest first. */
  intent_ids: string[];
  generation: { job: Job; strategy: 'seeds' | 'options'; intent_id?: string | null } | null;
  /** The working design. */
  current_variant_id: string | null;
  exports: ExportBundle[];
  updated_at?: string | null;
}

/** `PUT /projects/{id}/state`: only the fields sent change; null clears. */
export interface ProjectStateUpdate {
  step?: JourneyStepName;
  intent_id?: string | null;
  variant_id?: string | null;
}

export interface BriefCreate {
  text: string;
  reference_sample_ids?: string[];
  user_limits?: UserLimits;
  /** Default: the project's setting (a brief is never less restricted than its project). */
  confidentiality?: Confidentiality;
}

// ---- Precedent library (Explore cities, US5) ----

/** `validated`: checked by a professional validator. `provisional`: not yet checked. */
export type PrecedentDataStatus = 'validated' | 'provisional';

/** A library sample on the map (`GET /precedents`, public API `PrecedentPlace`). */
export interface PrecedentPlace {
  sample_id: string;
  key: string;
  /** As in search results: provisional samples end in "(provisional data)". */
  name: string;
  /** The name without the status label (the card shows the status itself). */
  display_name: string;
  city: string;
  country: string;
  region: string;
  climate_zone?: string;
  style_tags: string[];
  era_tags?: string[];
  data_status: PrecedentDataStatus;
  /** False for curated descriptions whose measurements are not taken yet. */
  measured: boolean;
  /** [lon, lat] WGS84, or null when the place has no location. */
  center: [number, number] | null;
  bbox_wgs84?: [number, number, number, number] | null;
}

export interface PrecedentPlaces {
  /** Changes whenever the library is rebuilt. */
  version: string;
  samples: PrecedentPlace[];
}

/** Streets and building footprints for a thumbnail: whole metres from `origin`. */
export interface PlanPreview {
  format: string;
  crs?: string;
  origin: [number, number];
  size_m: [number, number];
  streets: [number, number][][];
  buildings: [number, number][][];
  /** True when the smallest buildings were left out to keep the preview small. */
  truncated: boolean;
}

/** One library sample (`GET /precedents/{id}`). */
export interface PrecedentDetail {
  match: PrecedentMatch;
  place: PrecedentPlace;
  preview: PlanPreview | null;
}

export interface PrecedentSearchOptions {
  filters?: { region?: string; climate?: string; style?: string; era?: string };
  /** `['metrics']` adds each match's full metric set. */
  include?: 'metrics'[];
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
  /** `options`: a scored options study (US4), best first; default `seeds`. */
  strategy?: 'seeds' | 'options';
}

/** Scores of one design option (0–1). `open_space` is not a UPS score yet (RFC-0008). */
export interface OptionScores {
  yield: number;
  walkability: number;
  character_match: number;
  daylight_proxy: number;
  overall: number;
  open_space?: number | null;
}

/** One card of the options gallery (`GET /generations/{jobId}/options`); no geometry. */
export interface OptionSummary {
  variant_id: string;
  /** Stable plain name: "As briefed" or "Option 7". */
  label: string;
  index?: number;
  as_briefed?: boolean;
  seed: number;
  scores: OptionScores;
  fsi_achieved: number;
  fsi_permissible?: number | null;
  open_space_ratio: number;
  open_space_target?: number | null;
  built_area_m2: number;
  buildings?: number;
  /** False whenever the design breaks a hard constraint (never hidden). */
  passed: boolean;
  violations: number;
  /** Rules that could not be checked (a site detail is missing); never counted as broken. */
  unchecked?: number;
  front?: number | null;
  changes?: { path: string; value: number }[];
  /** RFC-0018: the mode the option was made in (absent = comply). */
  mode?: DesignMode;
  /** RFC-0018, Explore only: the option against the statutory code it was not held to. */
  baseline?: OptionBaseline;
}

/** The options listing's short form of a `BaselineReport`: `items` is a count. */
export interface OptionBaseline {
  status: BaselineReport['status'];
  /** e.g. "DCPR 2034". */
  label?: string;
  /** Rules the option goes beyond. */
  items: number;
  fsi_permissible?: number | null;
}

export type OptionsPhase = 'exploring' | 'improving' | 'done' | 'failed' | 'cancelled';

export interface OptionsListing {
  job_id: string;
  status: JobStatus;
  phase: OptionsPhase;
  label?: string;
  requested: number;
  ready: number;
  /** Best first: compliant options always before any that break a rule. */
  options: OptionSummary[];
}

/** `POST /variants/{id}/promote`: the working design after choosing an option. */
export interface Promotion {
  intent: DesignIntent;
  variant: DesignVariant;
  change_summary?: string;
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

/**
 * Why the brief was read by the rule reader alone (`X-Pingala-Reading-Fallback`; UPS has no field
 * yet): `quota` — the language model's daily limit is reached; `unavailable` — busy or unreachable,
 * reading again may help; `not_configured` — no language model on this server.
 */
export type ReadingFallback = 'quota' | 'unavailable' | 'not_configured';

export const isReadingFallback = (value: unknown): value is ReadingFallback =>
  value === 'quota' || value === 'unavailable' || value === 'not_configured';

/** A freshly read intent, with why the language model was not used (absent when it was). */
export type ReadIntent = DesignIntent & { reading_fallback?: ReadingFallback };

/** The rule or condition that holds a brief ask back (RFC-0006 labels). */
export interface BriefGapReason {
  kind?: string;
  source?: 'code' | 'user' | 'site';
  code_ref?: { pack: string; clause: string; rule_id?: string };
  review_status?: 'extracted' | 'needs_expert_review' | 'verified';
  constraint_id?: string;
}

export interface BriefGapItem {
  topic: 'height' | 'typology' | 'cars' | 'density' | 'open_space' | 'trees';
  /** What the brief asked, e.g. "40-storey towers". */
  asked: string;
  /** What the design gives, e.g. "up to 10 floors (32 m)". */
  delivered: string;
  status: 'met' | 'limited';
  /** One plain sentence or two, with the rule that binds. */
  text: string;
  reason?: BriefGapReason;
}

/** `GET /variants/{id}/brief-gap`: what the brief asked vs what the design gives, and why. */
export interface BriefGap {
  intent_id: string;
  variant_id: string;
  /** The most important shortfall; `null` when the design gives everything asked. */
  headline: string | null;
  limited: number;
  items: BriefGapItem[];
}

export interface ShareLink {
  id: string;
  url: string;
  permission: 'view' | 'view_comment' | 'view_export';
}

/**
 * The earlier chat request and the clarifying question it got (the designer is answering in
 * their own words). `turn_id` names the edit that asked (its options go along as context) or the
 * undone edit the designer is saying more about.
 */
export interface EditFollowUp {
  request: string;
  question: string;
  turn_id?: string;
}

export type IntentEdit =
  | { text: string; follow_up?: EditFollowUp }
  | { choice: { turn_id: string; option_id: string } }
  | { patch: { op: string; path: string; value?: unknown }[] };

/**
 * One way to do an ambiguous request (e.g. "less dense": fewer, taller buildings / lower and
 * spread out / simply less built), pre-validated by the server: `disabled` with the `reason` when
 * the locks or limits leave nothing to change.
 */
export interface EditOption {
  id: string;
  label: string;
  description: string;
  changes: { path: string; op: 'set'; value: unknown }[];
  disabled?: boolean;
  reason?: string;
}

/**
 * A chat edit that made no new intent (`200`, constitution 2.1.1): a clarifying question (answer
 * it with `follow_up`) with 2–4 `options` when the request has several valid meanings (pick one
 * with `choice`), or nothing could change (locked, held by the building rules, not possible yet).
 * The working intent is unchanged.
 */
export interface EditReply {
  question?: string;
  options?: EditOption[];
  allow_custom?: boolean;
  /** The edit turn (answer or pick with it). */
  turn_id?: string;
  understood?: string;
  unsupported?: string;
  notes?: string[];
}

/** A chat edit's new intent, with the turn it belongs to (for Undo and feedback). */
export type EditedIntent = DesignIntent & {
  edit_turn?: { id: string; interpreted: boolean };
};

/** What happened to a chat edit: undone (Undo) and/or a thumbs up/down. */
export interface EditFeedbackInput {
  outcome?: 'undone';
  rating?: 'up' | 'down';
}

export interface EditFeedbackResult {
  turn_id: string;
  recorded: boolean;
  /** The version made current again by Undo. */
  intent_id: string | null;
  /** The quiet follow-up after undoing a language-model edit ("Not what you meant? …"). */
  follow_up: string | null;
}

export const isEditReply = (value: DesignIntent | EditReply): value is EditReply =>
  !('id' in value);

/** One calm line for a reply that changed nothing (the question itself when one was asked). */
export function editReplyText(reply: EditReply): string {
  if (reply.question) return reply.question;
  const parts = [...(reply.notes ?? [])];
  if (!parts.length && reply.understood) parts.push(reply.understood);
  if (reply.unsupported) parts.push(`${CANT_DO_MARKER} ${reply.unsupported}`);
  return parts.join(' ') || 'Nothing changed.';
}

/** Marker between the understood sentence and what can't be done yet in `change_summary`. */
export const CANT_DO_MARKER = "Can't do yet:";

/** A chat edit's `change_summary` as the understood sentence and what can't be done yet. */
export function splitChangeSummary(summary: string | undefined): {
  understood: string;
  cantDo: string;
} {
  const text = summary ?? '';
  const at = text.indexOf(CANT_DO_MARKER);
  if (at < 0) return { understood: text.trim(), cantDo: '' };
  return {
    understood: text.slice(0, at).trim(),
    cantDo: text.slice(at + CANT_DO_MARKER.length).trim(),
  };
}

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
  inputs: {
    area_type?: { value: string; label: string; reason: string };
    /**
     * W2a (RFC-0015): the land-use zone the site service applies unless the designer picks one
     * (`data` = the land use mapped around the site, `brief` = the brief's uses).
     */
    zone?: { value: string; label: string; reason: string; source: 'data' | 'brief' | 'user' };
  };
  reading_notes: string[];
  message: string;
  /** Statutory coverage resolved from the site's location (absent while it is unknown). */
  jurisdiction?: SiteJurisdiction;
}

/**
 * Which statutory rules apply where the site is. `code_pack: 'none'` = Pingala has no statutory
 * rules there yet (designs use generic limits and are never labelled as code-checked).
 */
export interface SiteJurisdiction {
  code_pack: string;
  covered: boolean;
  region: string | null;
  message: string;
  planned: { code_pack: string; title: string; region: string; status: 'planned' } | null;
}

/** One place from `GET /geocode?q=` (at most 5 per search). */
export interface GeocodeResult {
  name: string;
  lon: number;
  lat: number;
  /** [west, south, east, north] when the place has an extent. */
  bbox: [number, number, number, number] | null;
  kind: string;
}

/**
 * "Request guidelines for this area" (not built yet: owner decision, the button is a dummy).
 * TODO(guideline-requests): send to `POST /v1/guideline-requests` once the backend exists.
 */
export interface GuidelineRequest {
  site_id: string;
  region: string | null;
  planned_code_pack: string | null;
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
  /** W2a: the project's brief; its uses set the zone where no land use is mapped. */
  brief_id?: string;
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
  | { type: 'job.cancelled'; job: Job }
  /**
   * The work is still going, but something got in the way and we are trying again: the server
   * restarted under us, or it stopped answering for a moment. `note` is one plain sentence for the
   * person waiting. The job id may change, because a job the server has forgotten is started
   * again with the same seed.
   */
  | { type: 'job.retrying'; job: Job; note: string };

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

// ---------------------------------------------------------------------------------------------
// Feature 002: local data status for designers (contracts/datahub-api.md, "Gateway public
// additions") and the validation window for validators (`/v1/validate/*`).

/** Organisation capabilities (`GET /me/capabilities`). */
export type Capability = 'validator' | 'senior_validator' | 'data_admin';

/** What a designer is told about the local data under their site. */
export type LocalDataStatusKind =
  'none' | 'collecting' | 'provisional' | 'verified' | 'returned_to_review';

export type LocalLayerStatus = 'collecting' | 'provisional' | 'verified' | 'missing';

export interface LocalDataLayer {
  layer: string;
  /** Plain name, e.g. "Streets". */
  label: string;
  status: LocalLayerStatus;
}

export interface DataNoticeChange {
  what: string;
  old: string;
  new: string;
  /** What it affects on the site, e.g. "Permissible FSI". */
  affects?: string;
}

export type DataNoticeKind =
  | 'now_provisional'
  | 'verified'
  | 'verified_with_changes'
  | 'returned_to_review'
  | 'rolled_back'
  | 'layer_missing';

export interface DataNotice {
  id: string;
  kind: DataNoticeKind;
  /** One plain sentence. */
  summary: string;
  /** Only the changes that affect the site (road width, zone, limits). */
  changes: DataNoticeChange[];
  created_at: string;
  seen_at?: string | null;
  site_id?: string;
}

export interface CollectionProgress {
  id: string;
  /** 0..1 */
  progress: number;
  /** Plain stage label, e.g. "Getting buildings…". */
  label: string;
}

/** `GET /projects/{id}/data-status` (designer-facing summary only). */
export interface DataStatus {
  project_id: string;
  status: LocalDataStatusKind;
  layers: LocalDataLayer[];
  notices: DataNotice[];
  collection?: CollectionProgress | null;
}

/** `POST /sites/{id}/refresh-local-data`. */
export interface LocalDataRefresh {
  site_id: string;
  summary: string;
  /** New conflicts found on verified data, shown before regenerating. */
  conflicts: { message: string }[];
}

export type ReviewLayer = 'streets' | 'buildings' | 'land_use' | 'code';

export type AreaReviewStatus = 'awaiting_first_review' | 'awaiting_reviews' | 'returned' | 'merged';

export interface ReviewPerson {
  id: string;
  name: string;
}

/** One row of `GET /validate/queue`. */
export interface ReviewQueueArea {
  area_version_id: string;
  area_id: string;
  name: string;
  status: AreaReviewStatus;
  flags_by_layer: Record<ReviewLayer, number>;
  flags_total: number;
  projects_waiting: number;
  reviews_done: number;
  reviews_required: number;
  /** Reviewers who started or finished a review (at most `max_reviewers`). */
  reviewers: number;
  max_reviewers: number;
  /** The caller started or finished a review of this area. */
  mine: boolean;
  /** The caller can review it now (not already reviewed, panel not full). */
  can_review: boolean;
  created_at: string;
}

export interface ReviewQueue {
  areas: ReviewQueueArea[];
}

export interface AreaReview {
  reviewer: ReviewPerson;
  ordinal: number;
  outcome: 'approved' | 'flagged' | null;
  started_at: string;
  completed_at: string | null;
  notes?: string;
}

export interface AreaLayerState {
  layer: ReviewLayer;
  label: string;
  /** The caller's own progress on this layer. */
  review_state: 'not_started' | 'in_progress' | 'reviewed';
  lease_holder: ReviewPerson | null;
  lease_expires_at: string | null;
  flags: number;
  items: number;
}

/** How the caller relates to the area's review panel. */
export type ReviewerRole =
  'first_review' | 'later_review' | 'already_reviewed' | 'panel_full' | 'merged';

export type LonLat = [number, number];
export type ReviewGeometry =
  | { type: 'LineString'; coordinates: LonLat[] }
  | { type: 'Polygon'; coordinates: LonLat[][] }
  | { type: 'Point'; coordinates: LonLat };

/** `GET /validate/areas/{id}`. */
export interface ReviewAreaDetail {
  area_version_id: string;
  area_id: string;
  number: number;
  name: string;
  status: AreaReviewStatus;
  required_reviews: number;
  max_reviewers: number;
  reviews: AreaReview[];
  layers: AreaLayerState[];
  my_role: ReviewerRole;
  /** [minLon, minLat, maxLon, maxLat] */
  bbox: [number, number, number, number];
  boundary: { type: 'Polygon'; coordinates: LonLat[][] };
  projects_waiting: number;
}

export interface QualityFlag {
  kind: 'estimated' | 'missing' | 'conflict' | 'outlier' | 'sparse' | 'uncertain_jurisdiction';
  severity: 'info' | 'warn' | 'high';
  /** Plain language that says why. */
  message: string;
}

export interface ItemValue {
  /** Attribute name, e.g. `width_m`, `floors`, `zone`. */
  key: string;
  label: string;
  value: number | string;
  unit: 'm' | 'floors' | null;
  estimated: boolean;
  /** Allowed values for text attributes. */
  options?: string[];
}

export interface ItemEvidence {
  sources: { source: string; value: string; licence: string }[];
  method?: string;
  conflicting_values?: { source: string; value: string }[];
  photos: { url: string; caption: string }[];
}

export interface ItemResolution {
  action: 'accept' | 'correct' | 'reject';
  by: ReviewPerson;
  at: string;
  value?: number | string;
  reason?: string;
}

export interface ReviewItem {
  id: string;
  layer: ReviewLayer;
  external_ref: string;
  label: string;
  /** Secondary plain detail, e.g. "Local street" or "about 22 m tall". */
  detail?: string;
  geometry: ReviewGeometry;
  value: ItemValue;
  flags: QualityFlag[];
  evidence: ItemEvidence;
  resolution: ItemResolution | null;
}

export interface ReviewItemsPage {
  items: ReviewItem[];
  next_cursor: string | null;
}

export interface ValidationActionInput {
  layer: ReviewLayer;
  item_ids: string[];
  action: 'accept' | 'correct' | 'reject';
  after?: Record<string, number | string>;
  reason?: string;
}

export interface ReviewLease {
  layer: ReviewLayer;
  holder: ReviewPerson;
  expires_at: string;
}

export interface ReviewSubmit {
  outcome: 'approved' | 'flagged';
  notes?: string;
}

export interface ReviewOutcome {
  review: AreaReview;
  status: AreaReviewStatus;
  merged: boolean;
  /** Plain sentence for the validator. */
  message: string;
}

export interface AuditEntry {
  id: string;
  at: string;
  actor: string;
  /** Plain sentence, e.g. "Corrected the street width". */
  action: string;
  entity: string;
  before?: string;
  after?: string;
  reason?: string;
}

export interface DataSettings {
  required_reviews: number;
  context_band_m: number;
}
