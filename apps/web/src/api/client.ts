import type {
  AuditEntry,
  BriefGap,
  Brief,
  Capability,
  BriefCreate,
  CodeCheck,
  CodePack,
  ConstraintsInput,
  DataSettings,
  DataStatus,
  ConstraintsResult,
  DesignIntent,
  DesignVariant,
  Explanation,
  ExportBundle,
  ExportRequest,
  GenerationRequest,
  GeocodeResult,
  GuidelineRequest,
  IntentEdit,
  EditReply,
  EditedIntent,
  EditFeedbackInput,
  EditFeedbackResult,
  OptionsListing,
  Promotion,
  Job,
  LocalDataRefresh,
  Polygon,
  PrecedentDetail,
  PrecedentMatch,
  PrecedentPlaces,
  PrecedentSearchOptions,
  Project,
  ProjectCreate,
  ProjectEvent,
  ProjectState,
  ProjectStateUpdate,
  ProjectUpdate,
  ReadIntent,
  ReviewAreaDetail,
  ReviewItemsPage,
  ReviewLayer,
  ReviewLease,
  ReviewOutcome,
  ReviewQueue,
  ReviewSubmit,
  ShareLink,
  SiteContext,
  SiteOptions,
  SiteSuggestions,
  ValidationActionInput,
} from './types';

/**
 * Client for the public API (contracts/public-api.openapi.yaml). Implemented by the in-browser
 * mock (fixtures) and by the live fetch client; `VITE_API_MODE` picks one.
 */
export interface PingalaApi {
  readonly mode: 'mock' | 'live';

  listProjects(): Promise<Project[]>;
  createProject(input: ProjectCreate): Promise<Project>;
  /**
   * Project settings: "Restricted client brief" (RFC-0003 confidentiality) and how the rules
   * apply to new designs (RFC-0018 Explore mode / Comply mode). Either or both.
   */
  updateProject(projectId: string, input: ProjectUpdate): Promise<Project>;
  /** Where the designer left the project (T043): the journey rebuilds itself from it. */
  getProjectState(projectId: string): Promise<ProjectState>;
  /** Record the step and the working design, so the project reopens there. */
  saveProjectState(projectId: string, input: ProjectStateUpdate): Promise<void>;

  submitBrief(projectId: string, input: BriefCreate): Promise<Brief>;
  uploadSite(projectId: string, file: File, options?: SiteOptions): Promise<SiteContext>;
  drawSite(projectId: string, geometry: Polygon, options?: SiteOptions): Promise<SiteContext>;
  confirmSite(siteId: string): Promise<SiteContext>;

  /** Location-based code pack suggestion for a site. */
  siteSuggestions(siteId: string): Promise<SiteSuggestions>;
  /**
   * Find a place (map site picker). One call per submitted search — never per keystroke: the
   * server-side geocoder's usage policy forbids autocomplete. At most 5 results.
   */
  geocode(query: string): Promise<GeocodeResult[]>;
  /**
   * "Request guidelines for this area". NOT CONNECTED (owner decision): the button is a dummy
   * that only thanks the designer, and this stub is never called. TODO(guideline-requests):
   * implement `POST /v1/guideline-requests` and wire the button to it.
   */
  requestGuidelines?: (input: GuidelineRequest) => Promise<void>;
  /** What a code pack still needs for a site, and its advisories. */
  codeCheck(siteId: string, query?: { code_pack?: string; zone?: string }): Promise<CodeCheck>;
  applyConstraints(siteId: string, input: ConstraintsInput): Promise<ConstraintsResult>;
  listCodePacks(): Promise<CodePack[]>;

  /** Read the brief into an intent; `reading_fallback` says when the language model wasn't used. */
  interpretIntent(input: { brief_id: string; site_id: string }): Promise<ReadIntent>;
  /** A child intent, or (chat edits) a clarifying question / "nothing could change" reply. */
  editIntent(intentId: string, edit: IntentEdit): Promise<EditedIntent | EditReply>;
  /** What happened to a chat edit: undone (Undo reopens the version before it) or thumbs. */
  editFeedback(turnId: string, input: EditFeedbackInput): Promise<EditFeedbackResult>;
  confirmIntent(intentId: string): Promise<DesignIntent>;

  startGeneration(projectId: string, input: GenerationRequest): Promise<Job>;
  cancelJob(jobId: string): Promise<void>;
  getJob(jobId: string): Promise<Job>;
  getVariant(variantId: string): Promise<DesignVariant>;
  /** The scored options of an options study (`strategy: 'options'`), best first. */
  getOptions(jobId: string): Promise<OptionsListing>;
  /** Make an option the working design; `intentId` is the current working intent. */
  promoteVariant(variantId: string, intentId?: string): Promise<Promotion>;
  explain(variantId: string, query: { element?: string; path?: string }): Promise<Explanation>;
  /** What the brief asked for vs what this design gives, and the rule that holds it back. */
  briefGap(variantId: string): Promise<BriefGap>;

  createExport(projectId: string, variantId: string, input: ExportRequest): Promise<Job>;
  getExport(exportId: string): Promise<ExportBundle>;
  /** The bytes of one exported file, ready to save. */
  downloadExportFile(exportId: string, format: string): Promise<Blob>;
  createShareLink(projectId: string): Promise<ShareLink>;

  searchPrecedents(
    query: string,
    k?: number,
    options?: PrecedentSearchOptions,
  ): Promise<PrecedentMatch[]>;
  /** Every library sample with where it is (Explore cities map). */
  listPrecedents(): Promise<PrecedentPlaces>;
  /** One library sample: its match (headline + metrics), place and plan preview. */
  getPrecedent(sampleId: string): Promise<PrecedentDetail>;

  // ---- Feature 002: local data (designers) ----

  /** The caller's organisation capabilities (validator, senior_validator, data_admin). */
  getCapabilities(): Promise<Capability[]>;
  /** Local data status for the project's site, with collection progress while collecting. */
  getDataStatus(projectId: string): Promise<DataStatus>;
  markDataNoticeSeen(projectId: string, noticeId: string): Promise<void>;
  /** Re-check the site's rules on verified data; nothing regenerates. */
  refreshLocalData(siteId: string): Promise<LocalDataRefresh>;

  // ---- Feature 002: validation window (validators) ----

  reviewQueue(): Promise<ReviewQueue>;
  reviewArea(areaVersionId: string): Promise<ReviewAreaDetail>;
  claimLayer(areaVersionId: string, layer: ReviewLayer): Promise<ReviewLease>;
  releaseLayer(areaVersionId: string, layer: ReviewLayer): Promise<void>;
  layerItems(areaVersionId: string, layer: ReviewLayer): Promise<ReviewItemsPage>;
  validationAction(areaVersionId: string, input: ValidationActionInput): Promise<void>;
  completeLayer(areaVersionId: string, layer: ReviewLayer): Promise<void>;
  submitReview(areaVersionId: string, input: ReviewSubmit): Promise<ReviewOutcome>;
  areaHistory(areaVersionId: string): Promise<AuditEntry[]>;
  getDataSettings(): Promise<DataSettings>;
  updateDataSettings(patch: Partial<DataSettings>): Promise<DataSettings>;

  /** Subscribe to the project event stream. Returns an unsubscribe function. */
  subscribe(projectId: string, listener: (event: ProjectEvent) => void): () => void;
}
