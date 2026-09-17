import type {
  Brief,
  BriefCreate,
  CodeCheck,
  CodePack,
  ConstraintsInput,
  ConstraintsResult,
  DesignIntent,
  DesignVariant,
  Explanation,
  ExportBundle,
  ExportRequest,
  GenerationRequest,
  IntentEdit,
  Job,
  Polygon,
  PrecedentMatch,
  Project,
  ProjectCreate,
  ProjectEvent,
  ShareLink,
  SiteContext,
  SiteOptions,
  SiteSuggestions,
} from './types';

/**
 * Client for the public API (contracts/public-api.openapi.yaml). Implemented by the in-browser
 * mock (fixtures) and by the live fetch client; `VITE_API_MODE` picks one.
 */
export interface PingalaApi {
  readonly mode: 'mock' | 'live';

  listProjects(): Promise<Project[]>;
  createProject(input: ProjectCreate): Promise<Project>;

  submitBrief(projectId: string, input: BriefCreate): Promise<Brief>;
  uploadSite(projectId: string, file: File, options?: SiteOptions): Promise<SiteContext>;
  drawSite(projectId: string, geometry: Polygon, options?: SiteOptions): Promise<SiteContext>;
  confirmSite(siteId: string): Promise<SiteContext>;

  /** Location-based code pack suggestion for a site. */
  siteSuggestions(siteId: string): Promise<SiteSuggestions>;
  /** What a code pack still needs for a site, and its advisories. */
  codeCheck(siteId: string, query?: { code_pack?: string; zone?: string }): Promise<CodeCheck>;
  applyConstraints(siteId: string, input: ConstraintsInput): Promise<ConstraintsResult>;
  listCodePacks(): Promise<CodePack[]>;

  interpretIntent(input: { brief_id: string; site_id: string }): Promise<DesignIntent>;
  editIntent(intentId: string, edit: IntentEdit): Promise<DesignIntent>;
  confirmIntent(intentId: string): Promise<DesignIntent>;

  startGeneration(projectId: string, input: GenerationRequest): Promise<Job>;
  cancelJob(jobId: string): Promise<void>;
  getJob(jobId: string): Promise<Job>;
  getVariant(variantId: string): Promise<DesignVariant>;
  explain(variantId: string, query: { element?: string; path?: string }): Promise<Explanation>;

  createExport(projectId: string, variantId: string, input: ExportRequest): Promise<Job>;
  getExport(exportId: string): Promise<ExportBundle>;
  /** The bytes of one exported file, ready to save. */
  downloadExportFile(exportId: string, format: string): Promise<Blob>;
  createShareLink(projectId: string): Promise<ShareLink>;

  searchPrecedents(query: string, k?: number): Promise<PrecedentMatch[]>;

  /** Subscribe to the project event stream. Returns an unsubscribe function. */
  subscribe(projectId: string, listener: (event: ProjectEvent) => void): () => void;
}
