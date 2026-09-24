/* GENERATED from packages/schema/jsonschema — do not edit. Run scripts/generate.py. */

/**
 * ULID
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Id".
 */
export type Id = string;
/**
 * @minItems 2
 * @maxItems 3
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Position".
 */
export type Position = [number, number] | [number, number, number];
/**
 * Object-store URI, never a local file path (RFC-0005): s3://<bucket>/<key> (object store, MinIO in dev), store://<key> (dev object store, key relative to the storage root) or seed://<path> (curated seed library, no stored bytes)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "StorageUri".
 */
export type StorageUri = string;
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "UnitScore".
 */
export type UnitScore = number;
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "SemVer".
 */
export type SemVer = string;
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "MetricValue".
 */
export type MetricValue = {
  subject_id: Id;
  analysis_id: string;
  analysis_version: SemVer;
  scalar?: number;
  distribution?: {
    /**
     * @minItems 2
     */
    bin_edges: [number, number, ...number[]];
    /**
     * @minItems 1
     */
    counts: [number, ...number[]];
  };
  raster_uri?: string;
  estimated: boolean;
  confidence?: UnitScore;
} & MetricValue1;
export type MetricValue1 = {
  [k: string]: unknown;
};
/**
 * Data Hub grid cell (0.005 deg)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "CellKey".
 */
export type CellKey = string;
/**
 * A merged library version (ULID) or provisional:<collection ULID>
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DataVersionId".
 */
export type DataVersionId = string;
/**
 * synthetic-seed = placeholder derived from curated tags; analysed = measured from real data (RFC-0005)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "VectorOrigin".
 */
export type VectorOrigin = "synthetic-seed" | "analysed";
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Metres".
 */
export type Metres = number;
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Geometry".
 */
export type Geometry = Point | LineString | Polygon | MultiPolygon;
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Provenance".
 */
export type Provenance = {
  [k: string]: unknown;
} & {
  source: "precedent" | "code" | "user" | "default" | "data";
  precedent_refs?: PrecedentRef[];
  /**
   * Same shape as CodeRef (RFC-0006); becomes $ref CodeRef in UPS 2.0
   */
  code_ref?: {
    pack: "dcpr" | "udcpr" | "gdcr" | "generic";
    clause: string;
    rule_id?: RuleId;
  };
  user_ref?: {
    user_id: Id;
    edit_id?: Id;
  };
  note?: string;
  data_ref?: DataRef;
};
/**
 * Code-pack rule id, e.g. dcpr.19.table6.min_road_width
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "RuleId".
 */
export type RuleId = string;
/**
 * Planner review status of a code-pack rule (same values as the pack's review.status)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ReviewStatus".
 */
export type ReviewStatus = "extracted" | "needs_expert_review" | "verified";
/**
 * Urban block typology (RFC-0013); the vocabulary of the typology dataset (libs/typology)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BlockTypology".
 */
export type BlockTypology =
  | "closed_perimeter_block"
  | "open_perimeter_block"
  | "terrace_row"
  | "semi_detached"
  | "detached_pavilion"
  | "courtyard_house"
  | "tower_in_park"
  | "slab"
  | "point_block_on_podium"
  | "informal_organic";
/**
 * auto = the kernel decides where the code pack permits it (default when absent); off = never (RFC-0007)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "AutoOff".
 */
export type AutoOff = "auto" | "off";
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DensityTier".
 */
export type DensityTier = "primary" | "secondary" | "tertiary" | "context" | "statutory" | "none";
/**
 * Rule kind; same values as HardConstraint.kind (which becomes $ref ConstraintKind in UPS 2.0)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ConstraintKind".
 */
export type ConstraintKind =
  | "fsi_max"
  | "coverage_max"
  | "height_max"
  | "setback_front"
  | "setback_side"
  | "setback_rear"
  | "road_width_min"
  | "parking_min"
  | "use_restriction"
  | "open_space_min";
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "CarAccess".
 */
export type CarAccess = "none" | "limited" | "full";
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "SignalLevel".
 */
export type SignalLevel = "low" | "medium" | "high";
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "SignalUse".
 */
export type SignalUse = "residential" | "commercial" | "civic" | "mixed" | "industrial";
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "SignalAttractor".
 */
export type SignalAttractor = "plaza" | "landmark" | "transit" | "water" | "view_axis";
/**
 * standard = default. restricted = client agreement limits retention: the reading is still stored but its free-text fields (signals.notes and any quoted phrases) are omitted, it is never used for training or evaluation, and it is deleted with the project (RFC-0003, constitution VIII).
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Confidentiality".
 */
export type Confidentiality = "standard" | "restricted";
/**
 * RFC-0018. explore (the default for new work) = statutory code packs are not binding: every result is reported against the code as a baseline delta and never labelled compliant when it is not; comply = the code binds and violations fail the design. Safety floors (spacing by height, workable streets, every building has a height) and the user's own limits bind in both modes. Absent on objects made before UPS 1.9.0 = comply
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DesignMode".
 */
export type DesignMode = "explore" | "comply";
/**
 * How a limit was broken; no_matching_case = the rule has no case for this design (limit = largest value it covers)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ViolationOutcome".
 */
export type ViolationOutcome = "above_max" | "below_min" | "no_matching_case";
/**
 * Unit of a limit; same values as HardConstraint.unit
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ConstraintUnit".
 */
export type ConstraintUnit = "ratio" | "share" | "m" | "spaces_per_100m2" | "none";
/**
 * Where a limit came from: code pack rule, UserLimits, or buildable envelope / site geometry; default = Pingala's own rule where no code pack says otherwise (spacing between buildings, workable streets; RFC-0013)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ConstraintSource".
 */
export type ConstraintSource = "code" | "user" | "site" | "default";
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ObjectType".
 */
export type ObjectType =
  | "CitySample"
  | "Analysis"
  | "MetricValue"
  | "FormVector"
  | "FeelVector"
  | "FabricFingerprint"
  | "SiteContext"
  | "DesignIntent"
  | "DesignVariant"
  | "ExportBundle"
  | "Problem"
  | "Brief"
  | "PrecedentSearchResult"
  | "BlendResult";
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "SearchModality".
 */
export type SearchModality = "text" | "feel" | "form";
/**
 * DesignIntent.blocks.typology values (RFC-0013): auto, off, mixed, or one BlockTypology
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "TypologyPreference".
 */
export type TypologyPreference =
  | "auto"
  | "off"
  | "mixed"
  | "closed_perimeter_block"
  | "open_perimeter_block"
  | "terrace_row"
  | "semi_detached"
  | "detached_pavilion"
  | "courtyard_house"
  | "tower_in_park"
  | "slab"
  | "point_block_on_podium"
  | "informal_organic";

export interface UPS {
  CitySample?: CitySample;
  Analysis?: Analysis;
  MetricValue?: MetricValue;
  FormVector?: FormVector;
  FeelVector?: FeelVector;
  FabricFingerprint?: FabricFingerprint;
  SiteContext?: SiteContext;
  HardConstraint?: HardConstraint;
  UserLimits?: UserLimits;
  DesignIntent?: DesignIntent;
  Conflict?: Conflict;
  Lock?: Lock;
  DesignVariant?: DesignVariant;
  GuidelineRule?: GuidelineRule;
  ExportBundle?: ExportBundle;
  Problem?: Problem;
  Envelope?: Envelope;
  Provenance?: Provenance;
  DatasetRecord?: DatasetRecord;
  VersionStamp?: VersionStamp;
  Brief?: Brief;
  BriefSignals?: BriefSignals;
  BriefReading?: BriefReading;
  PrecedentMatch?: PrecedentMatch;
  PrecedentSearchResult?: PrecedentSearchResult;
  BlendResult?: BlendResult;
  HeadlineMetric?: HeadlineMetric;
  FeelScores?: FeelScores;
  CodeRef?: CodeRef;
  LayerManifest?: LayerManifest;
  DesignOption?: DesignOption;
  ContextStreet?: ContextStreet;
  ContextFeature?: ContextFeature;
  BuildableMetrics?: BuildableMetrics;
  DataRef?: DataRef;
  DesignMode?: DesignMode;
  DensityBasis?: DensityBasis;
  BaselineReport?: BaselineReport;
  BriefQuantity?: BriefQuantity;
  FeelDimension?: FeelDimension;
  PreviewMetrics?: PreviewMetrics;
  PreviewBuilding?: PreviewBuilding;
  MassingPreview?: MassingPreview;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "CitySample".
 */
export interface CitySample {
  id: Id;
  name: string;
  city: string;
  country: string;
  region:
    | "south_asia"
    | "east_asia"
    | "southeast_asia"
    | "west_asia"
    | "africa"
    | "europe"
    | "north_america"
    | "latin_america"
    | "oceania";
  /**
   * Köppen code
   */
  climate_zone: string;
  era_tags?: string[];
  style_tags?: string[];
  tile: Polygon;
  local_crs?: string;
  area_ha: number;
  /**
   * @minItems 1
   */
  datasets: [DatasetRecord, ...DatasetRecord[]];
  coverage: {
    height_pct: UnitScore;
    imagery_pct: UnitScore;
    pricing_available: boolean;
    /**
     * True when all missing heights are modelled and flagged estimated
     */
    heights_estimated_flagged: boolean;
  };
  status: "acquiring" | "acquired" | "analysing" | "analysed" | "indexed" | "failed";
  layers?: LayerManifest;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Polygon".
 */
export interface Polygon {
  type: "Polygon";
  /**
   * @minItems 1
   */
  coordinates: [
    [Position, Position, Position, Position, ...Position[]],
    ...[Position, Position, Position, Position, ...Position[]][]
  ];
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DatasetRecord".
 */
export interface DatasetRecord {
  id: Id;
  source_id: string;
  kind:
    | "streets"
    | "parcels"
    | "footprints"
    | "heights"
    | "model_3d"
    | "street_imagery"
    | "satellite"
    | "open_space"
    | "land_use"
    | "pois"
    | "trees"
    | "climate"
    | "population"
    | "pricing";
  access_mode: "official_api" | "bulk_download";
  licence: string;
  terms_url: string;
  attribution: string;
  acquired_at: string;
  checksum: string;
  storage_uri: StorageUri;
  derived_only: boolean;
  /**
   * Source release, query and snapshot (RFC-0005), e.g. osm@0.1.0/osm-overpass-q1/osm_base=2026-09-17T10:03:12Z
   */
  source_version?: string;
}
/**
 * Manifest of the normalised layer bundle M1 hands to M2 (RFC-0005). The bundle itself becomes a UPS LayerBundle in RFC-0009.
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "LayerManifest".
 */
export interface LayerManifest {
  format: string;
  uri: StorageUri;
  checksum: string;
  crs: string;
  pipeline_version?: SemVer;
  counts?: LayerCounts;
  /**
   * DatasetRecord ids (in CitySample.datasets) the bundle was built from
   */
  dataset_ids?: Id[];
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "LayerCounts".
 */
export interface LayerCounts {
  streets_all?: number;
  streets_analysis?: number;
  buildings?: number;
  blocks?: number;
  blocks_interior?: number;
  open_space?: number;
  land_use?: number;
  trees?: number;
  pois?: number;
  repaired_geometries?: number;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Analysis".
 */
export interface Analysis {
  id: string;
  version: SemVer;
  category: "form" | "environment" | "spatial" | "access" | "socioeconomic" | "perception";
  title?: string;
  /**
   * @minItems 1
   */
  inputs: [string, ...string[]];
  output_kind: "scalar" | "distribution" | "raster";
  unit: string;
  normalisation?: {
    method?: "minmax" | "zscore" | "log_minmax" | "none";
    params?: {};
  };
  cost_class: "cpu_light" | "cpu_heavy" | "gpu";
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "FormVector".
 */
export interface FormVector {
  subject_id: Id;
  /**
   * @minItems 1
   */
  features: [number, ...number[]];
  feature_index_version: SemVer;
  estimated_mask?: boolean[];
  version_stamp: VersionStamp;
  origin?: VectorOrigin;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "VersionStamp".
 */
export interface VersionStamp {
  schema: SemVer;
  kernel?: SemVer;
  /**
   * DEPRECATED (RFC-0005): superseded by analysis_versions; removed in UPS 2.0. Producers keep writing it until then.
   */
  analysis_catalogue?: string;
  perception_model?: string;
  intent_model?: string;
  codepack?: string;
  /**
   * Local data versions the object was made with (RFC-0002)
   */
  data_versions?: DataVersion[];
  analysis_versions?: AnalysisVersions;
  kernel_options?: KernelOptions;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DataVersion".
 */
export interface DataVersion {
  cell_key: CellKey;
  version_id: DataVersionId;
}
/**
 * Analysis id -> version actually run (RFC-0005), e.g. {"form.network.orientation_entropy": "0.2.0"}
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "AnalysisVersions".
 */
export interface AnalysisVersions {
  [k: string]: SemVer;
}
/**
 * Kernel typology switches a variant was generated with (RFC-0007); absent = kernel defaults
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "KernelOptions".
 */
export interface KernelOptions {
  /**
   * Plot amalgamation where the code pack permits more floor area
   */
  amalgamate?: boolean;
  /**
   * Tower-on-podium where the code pack permits it and FSI floor area is kept
   */
  podium?: boolean;
  /**
   * Block typologies and a buildable area per plot (RFC-0013); written only when false (blocks.typology off)
   */
  typology?: boolean;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "FeelVector".
 */
export interface FeelVector {
  subject_id: Id;
  scores: {
    enclosure: UnitScore;
    complexity: UnitScore;
    legibility: UnitScore;
    human_scale: UnitScore;
    transparency: UnitScore;
    imageability: UnitScore;
    safety: UnitScore;
    liveliness: UnitScore;
  };
  facade?: {
    wwr_by_level?: UnitScore[];
    bay_width?: Metres;
    rhythm?: "regular" | "syncopated" | "varied";
    materials?: string[];
    ground_floor_activity?: UnitScore;
  };
  description: string;
  embedding?: number[];
  confidence: UnitScore;
  version_stamp: VersionStamp;
  /**
   * synthetic-seed = placeholder derived from curated tags; analysed = measured from real data (RFC-0005)
   */
  origin?: "synthetic-seed" | "analysed";
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "FabricFingerprint".
 */
export interface FabricFingerprint {
  subject_id: Id;
  name: string;
  /**
   * @minItems 4
   * @maxItems 6
   */
  headline_metrics:
    | [
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        }
      ]
    | [
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        }
      ]
    | [
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        },
        {
          analysis_id: string;
          label: string;
          value: number;
          unit: string;
          estimated: boolean;
        }
      ];
  groups: {
    [k: string]: MetricValue[];
  };
  form: FormVector;
  feel: FeelVector;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "SiteContext".
 */
export interface SiteContext {
  id: Id;
  project_id: Id;
  source_file?: {
    format: "dxf" | "dwg" | "3dm" | "kml" | "geojson" | "map_pick";
    uri: string;
    checksum: string;
  };
  boundary: Polygon | MultiPolygon;
  crs: string;
  area_ha: number;
  repairs: {
    type:
      | "snapped_vertices"
      | "closed_ring"
      | "made_valid"
      | "merged_parts"
      | "unit_converted"
      | "reprojected"
      | "georeferenced_by_user";
    description: string;
  }[];
  confirmed_by_user: boolean;
  context: {
    adjacent_roads: {
      geometry: LineString;
      width_m: number;
      width_estimated?: boolean;
      class: "arterial" | "collector" | "local" | "lane" | "pedestrian";
      name?: string;
    }[];
    access_points: Point[];
    neighbours?: {
      footprint: Polygon;
      height_m?: number;
      height_estimated?: boolean;
    }[];
    trees?: Point[];
    easements?: Geometry[];
    /**
     * Surrounding street centrelines outside the site, within the 300 m context band (RFC-0012, UPS 1.4.0). The kernel continues the ones that reach the boundary into the site. Absent or empty = no context streets known
     *
     * @maxItems 2000
     */
    streets?: ContextStreet[];
    /**
     * Key context features the network must respect: water, rail, protected trees (RFC-0012, UPS 1.4.0)
     *
     * @maxItems 500
     */
    features?: ContextFeature[];
  };
  code_pack?: {
    id: "dcpr" | "udcpr" | "gdcr" | "generic";
    version: string;
    zone?: string;
    inputs?: {};
    /**
     * Where the zone came from (RFC-0015, UPS 1.7.0): data = the surrounding land use in the context band (Data Hub), brief = the brief's uses where no land-use data is known, user = the designer chose it. Absent = no zone
     */
    zone_basis?: {
      source: "data" | "brief" | "user";
      note: string;
      /**
       * Zone -> share of the mapped land use in the context band (data)
       */
      shares?: {
        [k: string]: number;
      };
      /**
       * Data Hub sources / versions the shares were read from
       */
      datasets?: string[];
    };
  };
  user_limits?: UserLimits;
  hard_constraints: HardConstraint[];
  buildable_envelope?: {
    footprint: MultiPolygon;
    height_cap_m: number;
  };
  local_data?: LocalData;
  status: "uploaded" | "repaired" | "awaiting_confirmation" | "confirmed" | "constrained";
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "MultiPolygon".
 */
export interface MultiPolygon {
  type: "MultiPolygon";
  /**
   * @minItems 1
   */
  coordinates: [
    [
      [Position, Position, Position, Position, ...Position[]],
      ...[Position, Position, Position, Position, ...Position[]][]
    ],
    ...[
      [Position, Position, Position, Position, ...Position[]],
      ...[Position, Position, Position, Position, ...Position[]][]
    ][]
  ];
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "LineString".
 */
export interface LineString {
  type: "LineString";
  /**
   * @minItems 2
   */
  coordinates: [Position, Position, ...Position[]];
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Point".
 */
export interface Point {
  type: "Point";
  coordinates: Position;
}
/**
 * One surrounding street centreline (RFC-0012). Provenance: source names the dataset (a Data Hub source id such as osm_overpass, or user); version_id pins the Data Hub version it came from
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ContextStreet".
 */
export interface ContextStreet {
  geometry: LineString;
  class: "arterial" | "collector" | "local" | "lane" | "pedestrian";
  /**
   * Right-of-way width in metres
   */
  width_m: number;
  width_estimated?: boolean;
  name?: string;
  source: string;
  version_id?: DataVersionId;
}
/**
 * A context feature new streets must not cross or remove (RFC-0012): water bodies, rail corridors, protected trees; park (RFC-0019, UPS 1.10.0): a mapped park the height policy measures distances from (not a barrier)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ContextFeature".
 */
export interface ContextFeature {
  kind: "water" | "rail" | "protected_tree" | "park";
  geometry: Geometry;
  name?: string;
  source: string;
  version_id?: DataVersionId;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "UserLimits".
 */
export interface UserLimits {
  fsi_max?: number;
  height_max_m?: number;
  setback_front_m?: number;
  setback_side_m?: number;
  setback_rear_m?: number;
  ground_coverage_max?: number;
  parking_min_per_100m2?: number;
  program_mix?: {
    residential?: number;
    commercial?: number;
    civic?: number;
    mixed?: number;
  };
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "HardConstraint".
 */
export interface HardConstraint {
  id: Id;
  kind:
    | "fsi_max"
    | "coverage_max"
    | "height_max"
    | "setback_front"
    | "setback_side"
    | "setback_rear"
    | "road_width_min"
    | "parking_min"
    | "use_restriction"
    | "open_space_min";
  value: number;
  unit?: "ratio" | "share" | "m" | "spaces_per_100m2" | "none";
  applies_to: {
    scope: "site" | "zone" | "road_class" | "use";
    geometry?: Geometry;
    road_class?: "arterial" | "collector" | "local" | "lane" | "pedestrian";
    use?: string;
  };
  provenance: Provenance;
  strictest_of?: Id[];
  /**
   * True for a code rule resolved per building once the design exists (e.g. DCPR Table A side open space grows with building height). value is then the rule's base-case limit and the kernel reports the resolved limit on each violation, so constraint_id always resolves to a real HardConstraint (RFC-0006)
   */
  depends_on_design?: boolean;
  review_status?: ReviewStatus;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "PrecedentRef".
 */
export interface PrecedentRef {
  sample_id: Id;
  weight: UnitScore;
}
/**
 * Where a data-derived value comes from (RFC-0014): the level of the local -> region -> global hierarchy, the datasets, the statistic and how many observations it rests on
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DataRef".
 */
export interface DataRef {
  level: "local" | "region" | "global";
  statistic: "median" | "weighted_median" | "quantile" | "share" | "derived";
  quantile?: number;
  n: number;
  median?: number;
  q25?: number;
  q75?: number;
  measured_share?: UnitScore;
  /**
   * @minItems 1
   */
  datasets: [
    {
      kind:
        | "precedent"
        | "library"
        | "typology_profile"
        | "layer_stats"
        | "use_stats"
        | "methods"
        | "case_study"
        | "site_context"
        | "height_context";
      id: string;
      weight?: UnitScore;
    },
    ...{
      kind:
        | "precedent"
        | "library"
        | "typology_profile"
        | "layer_stats"
        | "use_stats"
        | "methods"
        | "case_study"
        | "site_context"
        | "height_context";
      id: string;
      weight?: UnitScore;
    }[]
  ];
  weighting?: EvidenceWeighting;
}
/**
 * How the measured places behind a value were weighted (RFC-0021): the rule, the factors that multiply, the dataset-level attestation the trust factor rests on, the leading places with their weights, and how many comparable places had no measurement to contribute
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "EvidenceWeighting".
 */
export interface EvidenceWeighting {
  rule: string;
  /**
   * @minItems 1
   */
  factors: [string, ...string[]];
  attestation?: {
    source: string;
    date: string;
    record?: string;
  };
  n_weighted: number;
  weight_total?: number;
  not_mapped?: number;
  places?: {
    sample_id: string;
    weight: UnitScore;
  }[];
}
/**
 * Local city data the site and its surroundings use (RFC-0002)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "LocalData".
 */
export interface LocalData {
  status: "collecting" | "provisional" | "verified" | "returned_to_review" | "unavailable";
  layers: {
    layer: string;
    status: "collecting" | "provisional" | "verified" | "returned_to_review" | "missing";
    version_id?: DataVersionId;
  }[];
  cells?: DataVersion[];
  collection_id?: Id;
  notice?: string;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DesignIntent".
 */
export interface DesignIntent {
  id: Id;
  project_id: Id;
  brief_id: Id;
  site_context_id: Id;
  parent_intent_id?: Id;
  diff?: {
    op: "add" | "remove" | "replace" | "move" | "copy" | "test";
    path: string;
    from?: string;
    value?: unknown;
  }[];
  change_summary?: string;
  affected_stages?: number[];
  status: "draft" | "awaiting_review" | "confirmed" | "superseded";
  summary: string;
  headline: {
    density: ParamEnum & {
      value?: "low" | "medium" | "high";
    };
    height: ParamEnum & {
      value?: "low" | "mid" | "high";
    };
    street_character: ParamEnum & {
      value?: "intimate" | "balanced" | "generous";
    };
  };
  precedents: {
    sample_id: Id;
    name?: string;
    similarity: number;
    weight: number;
    locked?: boolean;
  }[];
  network: {
    hierarchy_levels: ParamNumber & {
      value?: number;
      unit?: "count";
    };
    row_width_by_level: {
      arterial?: ParamNumber & {
        value?: number;
        unit?: "m";
      };
      collector?: ParamNumber & {
        value?: number;
        unit?: "m";
      };
      local?: ParamNumber & {
        value?: number;
        unit?: "m";
      };
      lane?: ParamNumber & {
        value?: number;
        unit?: "m";
      };
      pedestrian?: ParamNumber & {
        value?: number;
        unit?: "m";
      };
    };
    carriageway_split: {
      arterial?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      collector?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      local?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      lane?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      pedestrian?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
    };
    intersection_spacing: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    block_perimeter_max: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    connectivity_index: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    organicness: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    dead_end_ratio: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    /**
     * RFC-0020 (UPS 1.11.0). Superblocks: the street grid is grouped into superblocks of this many blocks per side (3 = Barcelona's superilla, 3 x 3 blocks) whose interior streets are calmed (pedestrian priority, no through traffic); the perimeter streets carry the traffic. 0 or absent = no superblocks
     */
    superblock?: ParamNumber & {
      value?: number;
      unit?: "count";
    };
  };
  mobility: {
    car_access_level: ParamEnum & {
      value?: "none" | "limited" | "full";
    };
    one_way_ratio: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    pedestrian_only_share: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    cycle_network: ParamEnum & {
      value?: "none" | "shared" | "segregated";
    };
    transit_stops: ParamNumber & {
      value?: number;
      unit?: "count";
    };
    parking: {
      ratio_per_100m2: ParamNumber & {
        value?: number;
        unit?: "spaces_per_100m2";
      };
      type_mix: {
        on_street: ParamNumber & {
          value?: number;
          unit?: "share";
        };
        podium: ParamNumber & {
          value?: number;
          unit?: "share";
        };
        basement: ParamNumber & {
          value?: number;
          unit?: "share";
        };
      };
    };
  };
  blocks: {
    size_min: ParamNumber & {
      value?: number;
      unit?: "m2";
    };
    size_max: ParamNumber & {
      value?: number;
      unit?: "m2";
    };
    shape_irregularity: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    parcel_frontage: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    parcel_depth: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    grain: ParamEnum & {
      value?: "fine" | "medium" | "coarse";
    };
    courtyard_presence: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    /**
     * RFC-0021 (UPS 1.12.0). The building type the design reproduces, read off the blocks of the place the brief names (the typology dataset's per-block labels; 'like the Eixample' -> closed perimeter blocks), or set by a chat edit. 'auto' and absent both leave the kernel to choose per block from the measured form; 'mixed' asks for several types. The kernel treats a type stated here the way it treats one the brief names: it is not silently replaced
     */
    typology?: ParamEnum & {
      value?:
        | "auto"
        | "mixed"
        | "closed_perimeter_block"
        | "open_perimeter_block"
        | "terrace_row"
        | "semi_detached"
        | "detached_pavilion"
        | "courtyard_house"
        | "tower_in_park"
        | "slab"
        | "point_block_on_podium"
        | "informal_organic";
    };
    /**
     * RFC-0013 (UPS 1.5.0). A weighted mix of block typologies (shares of the buildable block area, normalised by the kernel); wins over typology auto / mixed
     */
    typology_mix?: {
      /**
       * @minItems 1
       * @maxItems 10
       */
      weights:
        | [
            {
              typology: BlockTypology;
              weight: number;
            }
          ]
        | [
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            }
          ]
        | [
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            }
          ]
        | [
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            }
          ]
        | [
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            }
          ]
        | [
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            }
          ]
        | [
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            }
          ]
        | [
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            }
          ]
        | [
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            }
          ]
        | [
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            },
            {
              typology: BlockTypology;
              weight: number;
            }
          ];
      provenance: Provenance;
      locked?: boolean;
    };
    /**
     * RFC-0020 (UPS 1.11.0). Chamfered (cut) block corners: the length of the 45-degree cut at each street corner of a block (Barcelona's Eixample about 20 m, Paris's pan coupe about 5 m), measured on the named place's buildings; 0 or absent = square corners
     */
    corner_chamfer_m?: ParamNumber & {
      value?: number;
      unit?: "m";
    };
  };
  massing: {
    fsi_target: ParamNumber & {
      value?: number;
      unit?: "ratio";
    };
    ground_coverage: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    height_min: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    height_max: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    height_mean: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    height_variance: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    height_field_type: ParamEnum & {
      value?: "uniform" | "attractor" | "gradient" | "painted";
    };
    stepback_rules?: {
      above_m: number;
      depth_m: number;
    }[];
    building_depth: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    /**
     * RFC-0007. auto (default when absent) = the kernel joins plots wherever the code pack then permits more floor area; off = every plot is massed on its own
     */
    plot_amalgamation?: ParamEnum & {
      value?: AutoOff;
    };
    /**
     * RFC-0007. auto (default when absent) = the kernel may put a tower on a parking podium where the pack permits it and FSI floor area is kept; off = no podiums
     */
    podium?: ParamEnum & {
      value?: AutoOff;
    };
    fsi_basis?: DensityBasis;
  };
  attractors: {
    id: Id;
    type: "plaza" | "landmark" | "transit" | "water" | "view_axis";
    location_rule: "centroid" | "access" | "edge" | "explicit" | "axis";
    position?: Point;
    influence_radius: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    falloff_curve: {
      shape: "linear" | "gaussian" | "step";
      params?: {};
    };
    provenance: Provenance;
    locked?: boolean;
  }[];
  street_edge: {
    wall_continuity: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    build_to_line: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    setback: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    hw_ratio: ParamNumber & {
      value?: number;
      unit?: "ratio";
    };
    arcade: ParamEnum & {
      value?: "none" | "partial" | "continuous";
    };
    active_frontage_share: ParamNumber & {
      value?: number;
      unit?: "share";
    };
  };
  facade: {
    wwr_ground: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    wwr_middle: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    wwr_top: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    bay_width: ParamNumber & {
      value?: number;
      unit?: "m";
    };
    vertical_rhythm: ParamEnum & {
      value?: "regular" | "syncopated" | "varied";
    };
    base_floors: ParamNumber & {
      value?: number;
      unit?: "floors";
    };
    top_floors: ParamNumber & {
      value?: number;
      unit?: "floors";
    };
    roof_form: ParamEnum & {
      value?: "flat" | "pitched" | "terrace" | "mixed";
    };
    material_palette?: string[];
  };
  open_space: {
    ratio: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    hierarchy?: ("plaza" | "square" | "pocket" | "green")[];
    tree_cover_target: ParamNumber & {
      value?: number;
      unit?: "share";
    };
    nmt_network: ParamEnum & {
      value?: "none" | "partial" | "continuous";
    };
    /**
     * Walking catchment of a public open space (RFC-0016, UPS 1.8.0): the kernel places parks and squares so every home is within this straight-line distance of one where the open-space budget allows. From the methods dataset's catchment / facility-location records. Absent = 250 m
     */
    catchment_m?: ParamNumber & {
      value?: number;
      unit?: "m";
    };
  };
  feel_targets: {
    enclosure: ParamNumber & {
      value?: number;
      unit?: "score";
    };
    complexity: ParamNumber & {
      value?: number;
      unit?: "score";
    };
    legibility: ParamNumber & {
      value?: number;
      unit?: "score";
    };
    human_scale: ParamNumber & {
      value?: number;
      unit?: "score";
    };
    transparency: ParamNumber & {
      value?: number;
      unit?: "score";
    };
    liveliness: ParamNumber & {
      value?: number;
      unit?: "score";
    };
  };
  conflicts: Conflict[];
  locks?: Lock[];
  assumptions: string[];
  version_stamp: VersionStamp;
  brief_reading?: BriefReading;
  /**
   * Use per building (RFC-0016, UPS 1.8.0): how much floor area each use gets and where active (commercial / mixed) ground floors go. Shares come from the brief's uses and the measured land use and POIs of comparable places (use statistics); absent = the kernel's street-class rule (mixed on arterials and collectors, kernel <= 0.6)
   */
  uses?: {
    /**
     * Floor-area share per whole-building use (residential takes what the others leave). Active ground floors (shops and services under homes, use mixed) are set by street_edge.active_frontage_share and placed by active_frontage / corner_active
     */
    shares: {
      /**
       * Homes only
       */
      residential: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      /**
       * Whole commercial buildings (offices, retail, hotels)
       */
      commercial?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      /**
       * Civic buildings (schools, clinics, community, worship)
       */
      civic?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
    };
    /**
     * Share of buildings fronting each street class with an active (commercial or mixed) ground floor in comparable places; ranks where active ground floors go
     */
    active_frontage?: {
      /**
       * Active share on arterial frontage
       */
      arterial?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      /**
       * Active share on collector frontage
       */
      collector?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      /**
       * Active share on local frontage
       */
      local?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      /**
       * Active share on lane frontage
       */
      lane?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
      /**
       * Active share on pedestrian frontage
       */
      pedestrian?: ParamNumber & {
        value?: number;
        unit?: "share";
      };
    };
    /**
     * Share of corner plots (near a junction) with an active ground floor
     */
    corner_active?: ParamNumber & {
      value?: number;
      unit?: "share";
    };
  };
  mode?: DesignMode;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ParamEnum".
 */
export interface ParamEnum {
  value: string;
  provenance: Provenance;
  locked?: boolean;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ParamNumber".
 */
export interface ParamNumber {
  value: number;
  min?: number;
  max?: number;
  unit: "m" | "m2" | "ratio" | "share" | "score" | "count" | "floors" | "spaces_per_100m2" | "deg";
  provenance: Provenance;
  locked?: boolean;
}
/**
 * RFC-0018: how the FSI target was found, first tier with an answer wins: primary (FSI, density, population, homes, built-up area or revenue stated in the brief, converted with data-derived factors), secondary (a named place, else the brief's named character matched to measured places), tertiary (feel words read as measurable dimensions, numbers from the measured places that match them), context (the site's surroundings, then local, region and global data), statutory (the code's permitted FSI, only when nothing else answers). The chain lists every step considered, including factors with no data
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DensityBasis".
 */
export interface DensityBasis {
  tier: DensityTier;
  /**
   * @minItems 1
   */
  chain: [
    {
      tier: DensityTier;
      key: string;
      /**
       * used = set the target; cross_check = a lower tier's answer, shown for comparison; no_data = a factor with no data (not considered; ask names what the designer could tell us); baseline = the code's value in Explore (reported, not applied); cap = the code's value in Comply
       */
      status: "used" | "cross_check" | "no_data" | "baseline" | "cap";
      value?: number;
      unit?: string;
      note: string;
      /**
       * A quiet question for Review when the step has no data
       */
      ask?: string;
      data_ref?: DataRef;
    },
    ...{
      tier: DensityTier;
      key: string;
      /**
       * used = set the target; cross_check = a lower tier's answer, shown for comparison; no_data = a factor with no data (not considered; ask names what the designer could tell us); baseline = the code's value in Explore (reported, not applied); cap = the code's value in Comply
       */
      status: "used" | "cross_check" | "no_data" | "baseline" | "cap";
      value?: number;
      unit?: string;
      note: string;
      /**
       * A quiet question for Review when the step has no data
       */
      ask?: string;
      data_ref?: DataRef;
    }[]
  ];
}
/**
 * rule_kind and code_ref (RFC-0006) name the code rule in a brief_vs_code conflict; rule_kind is not called kind because kind already says what conflicts with what
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Conflict".
 */
export interface Conflict {
  id: Id;
  kind: "brief_vs_code" | "brief_vs_user_limit" | "brief_vs_site" | "precedent_vs_precedent";
  message: string;
  /**
   * @minItems 1
   */
  affected_params: [string, ...string[]];
  constraint_ref?: Id;
  /**
   * reported_as_baseline (RFC-0018): Explore mode, the code is not applied; the conflict states the delta against it
   */
  resolution: "auto_resolved_by_constraint" | "needs_user_choice" | "reported_as_baseline";
  options?: {
    label: string;
    patch: {}[];
  }[];
  rule_kind?: ConstraintKind;
  code_ref?: CodeRef;
}
/**
 * A code-pack clause (RFC-0006)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "CodeRef".
 */
export interface CodeRef {
  pack: "dcpr" | "udcpr" | "gdcr" | "generic";
  clause: string;
  rule_id?: RuleId;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Lock".
 */
export interface Lock {
  id: Id;
  kind: "road" | "attractor" | "height_zone" | "parcel";
  geometry: Geometry;
  values?: {};
  created_by: Id;
}
/**
 * A recorded reading of a brief (RFC-0003). Chat edits get their own EditReading in a later RFC.
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BriefReading".
 */
export interface BriefReading {
  brief_id: Id;
  signals: BriefSignals;
  /**
   * Reader chain, model first, e.g. gemini:gemini-flash-latest+rules:brief-reader-v1 (claude-code:<model> = the local Claude Code CLI reader, RFC-0011); rules only when the model was unavailable. Equals version_stamp.intent_model of the intent built from it
   */
  reader: string;
  /**
   * BriefSignals fields the model left empty and the rule reader filled
   */
  filled_by_rules?: string[];
  read_at?: string;
  confidentiality?: Confidentiality;
}
/**
 * Structured reading of a brief. An omitted field means 'the brief did not say' (never null). Also the output schema the external reader is held to.
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BriefSignals".
 */
export interface BriefSignals {
  /**
   * Character words, free text (not a closed vocabulary), e.g. medieval, grid
   */
  style_keywords?: string[];
  /**
   * Named cities or districts to emulate
   */
  precedent_places?: string[];
  car_access?: CarAccess;
  /**
   * The brief asks to carry car traffic
   */
  through_traffic?: boolean;
  pedestrian_priority?: boolean;
  cycling?: boolean;
  transit?: boolean;
  density?: SignalLevel;
  height?: SignalLevel;
  storeys_max?: number;
  /**
   * RFC-0020 (UPS 1.11.0): a maximum building height the brief states in metres ('max height 200 m'); storeys_max stays for heights stated in storeys
   */
  height_max_m?: number;
  fsi_target?: number;
  open_space_share?: UnitScore;
  green?: boolean;
  modern_twist?: boolean;
  uses?: SignalUse[];
  attractors?: SignalAttractor[];
  arcades?: boolean;
  courtyards?: boolean;
  language?: string;
  /**
   * Assumptions or ambiguities in plain language (free text: omitted from restricted readings)
   */
  notes?: string[];
  /**
   * RFC-0018: explicit amounts the brief states that fix how much is built (population, homes, densities, built-up area, revenue). Converted to FSI with data-derived factors; FSI itself stays fsi_target
   */
  quantities?: BriefQuantity[];
  /**
   * RFC-0018: qualitative words (cozy, luxurious, lively ...) read as the measurable dimensions they imply and the direction of each. The reader says only WHICH dimension moves and which way; the numbers come from the measured library
   */
  feel?: FeelDimension[];
}
/**
 * An amount the brief states (RFC-0018)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BriefQuantity".
 */
export interface BriefQuantity {
  kind: "population" | "homes" | "dwellings_per_ha" | "persons_per_ha" | "built_up_area_m2" | "revenue";
  value: number;
  /**
   * ISO 4217, for revenue
   */
  currency?: string;
}
/**
 * One measurable dimension a feel word implies (RFC-0018). word is the brief's own word (free text: omitted from restricted readings)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "FeelDimension".
 */
export interface FeelDimension {
  word?: string;
  dimension:
    | "height"
    | "grain"
    | "spacing"
    | "open_space"
    | "green"
    | "pedestrian_share"
    | "street_width"
    | "intensity"
    | "street_pattern";
  direction: "up" | "down";
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DesignVariant".
 */
export interface DesignVariant {
  id: Id;
  intent_id: Id;
  site_context_id: Id;
  seed: number;
  version_stamp: VersionStamp;
  status: "queued" | "generating" | "scoring" | "ready" | "failed" | "promoted";
  stage?: number;
  network: {
    edges: {
      id: string;
      geometry: LineString;
      class: "arterial" | "collector" | "local" | "lane" | "pedestrian";
      row_width_m: number;
      carriageway_m: number;
      footpath_m: number;
      one_way?: boolean;
      locked?: boolean;
      rule_refs?: string[];
    }[];
  };
  blocks: {
    id: string;
    geometry: Polygon;
    courtyard?: boolean;
    /**
     * Urban block typology (RFC-0013); the vocabulary of the typology dataset (libs/typology)
     */
    typology?:
      | "closed_perimeter_block"
      | "open_perimeter_block"
      | "terrace_row"
      | "semi_detached"
      | "detached_pavilion"
      | "courtyard_house"
      | "tower_in_park"
      | "slab"
      | "point_block_on_podium"
      | "informal_organic";
  }[];
  parcels: {
    id: string;
    block_id: string;
    geometry: Polygon;
    frontage_m?: number;
    depth_m?: number;
  }[];
  buildings: {
    id: string;
    parcel_id: string;
    footprint: Polygon;
    height_m: number;
    floors: number;
    use: "residential" | "commercial" | "civic" | "mixed" | "parking";
    stepbacks?: {
      above_m?: number;
      depth_m?: number;
    }[];
    arcade?: boolean;
    facade?: {
      wwr_ground?: number;
      wwr_middle?: number;
      wwr_top?: number;
      bay_width_m?: number;
      base_floors?: number;
      top_floors?: number;
      roof_form?: "flat" | "pitched" | "terrace" | "mixed";
    };
    rule_refs?: string[];
    /**
     * Height of the podium the building stands on (RFC-0007). height_m stays the height above ground (DCPR Reg. 2(73)); floors counts floors above the base
     */
    base_m?: number;
    /**
     * podium = a parking podium (DCPR Reg. 37(31)) whose footprint rings its tower; always use: parking (RFC-0007)
     */
    structure?: "building" | "podium";
    /**
     * Urban block typology (RFC-0013); the vocabulary of the typology dataset (libs/typology)
     */
    typology?:
      | "closed_perimeter_block"
      | "open_perimeter_block"
      | "terrace_row"
      | "semi_detached"
      | "detached_pavilion"
      | "courtyard_house"
      | "tower_in_park"
      | "slab"
      | "point_block_on_podium"
      | "informal_organic";
  }[];
  open_spaces: {
    id: string;
    geometry: Polygon;
    /**
     * water (RFC-0016, UPS 1.8.0): a mapped water body kept out of the buildable blocks; not counted in open_space_ratio
     */
    kind: "plaza" | "square" | "pocket" | "green" | "water";
  }[];
  attractors: {
    id: string;
    type: "plaza" | "landmark" | "transit" | "water" | "view_axis";
    position: Point;
    locked?: boolean;
  }[];
  parking: {
    on_street: number;
    podium: number;
    basement: number;
  };
  rules: GuidelineRule[];
  scores: {
    yield: number;
    walkability: number;
    character_match: number;
    daylight_proxy: number;
    overall: number;
    /**
     * Provided open space against the larger of the code minimum and the intent's target (RFC-0008)
     */
    open_space?: number;
    /**
     * Light and air between buildings: gap-to-height, light wells of deep attached buildings and plot coverage (RFC-0013; metrics.buildable)
     */
    breathability?: number;
  };
  metrics: {
    fsi_achieved: number;
    built_area_m2: number;
    built_area_by_use: {
      [k: string]: number;
    };
    open_space_ratio: number;
    parking_provided: number;
    block_metrics?: {};
    /**
     * Floor area excluded from FSI, e.g. floors used only for parking (DCPR Reg. 31(1)(iii)); built_area_m2 and fsi_achieved exclude it (RFC-0007)
     */
    fsi_exempt_area_m2?: number;
    /**
     * Strictest fsi_max hard constraint the variant was checked against; absent when the site has none (RFC-0008)
     */
    fsi_permissible?: number;
    buildable?: BuildableMetrics;
  };
  constraint_report: {
    passed: boolean;
    violations: {
      constraint_id: Id;
      message: string;
      actual: number;
      limit: number;
      element_ids?: string[];
      kind?: ConstraintKind;
      outcome?: ViolationOutcome;
      unit?: ConstraintUnit;
      source?: ConstraintSource;
      code_ref?: CodeRef;
      /**
       * Planner review status of a code-pack rule (same values as the pack's review.status)
       */
      review_status?: "extracted" | "needs_expert_review" | "verified";
    }[];
    /**
     * Rules that could not be checked because a site input they need is missing (e.g. DCPR Table A needs the site's zone). Never counted as broken and never silent (RFC-0015, UPS 1.7.0): passed says nothing about them, clients show them as 'not checked'
     */
    unchecked?: {
      constraint_id: Id;
      message: string;
      /**
       * Site inputs the rules wait for
       *
       * @minItems 1
       */
      needs: [string, ...string[]];
      rule_count?: number;
      kind?: ConstraintKind;
      source?: ConstraintSource;
      code_ref?: CodeRef;
      review_status?: ReviewStatus;
    }[];
    baseline?: BaselineReport;
  };
  reanalysis?: {
    form_vector_id?: Id;
    feel_vector_id?: Id;
  };
  content_hash: string;
  option?: DesignOption;
  mode?: DesignMode;
  /**
   * Three massings of the same built-up area (RFC-0019, UPS 1.10.0), derived deterministically from this design (same seed, same FSI): as_designed = the buildings above (totals only); max_height = every building at its height cap with the smallest plate; max_footprint = plates filling the buildable area after its margins, lowest heights. Absent on variants made before kernel 0.8.0 or with blocks.typology off
   */
  previews?: {
    as_designed: PreviewMetrics;
    max_height: MassingPreview;
    max_footprint: MassingPreview;
  };
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "GuidelineRule".
 */
export interface GuidelineRule {
  id: string;
  group: "network" | "mobility" | "blocks" | "massing" | "attractors" | "street_edge" | "facade" | "open_space";
  statement: string;
  diagram_spec?: {};
  rationale: string;
  provenance: Provenance;
  applies_to?: string[];
}
/**
 * Plot vs buildable area, measured on the variant (RFC-0013). Set-backs are medians of the distance from each building to its plot's front / side / rear lines; gaps are each building's distance to its nearest neighbour (0 = party wall)
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BuildableMetrics".
 */
export interface BuildableMetrics {
  /**
   * Building footprints over the area of the plots they stand on
   */
  coverage: number;
  setback_front_m?: number;
  setback_side_m?: number;
  setback_rear_m?: number;
  gap_median_m?: number;
  gap_p10_m?: number;
  /**
   * Buildings sharing a wall with a neighbour
   */
  attached_share?: number;
  /**
   * Share of block street edges with a building within the street-wall band
   */
  frontage_continuity?: number;
  /**
   * Courts and light wells inside footprints over the footprints' outer area
   */
  courtyard_share?: number;
  /**
   * Median of each free-standing face's clear distance to the next building over the taller one's height
   */
  gap_to_height_median?: number;
  /**
   * The least ratio the site's climate asks for
   */
  gap_to_height_min?: number;
  /**
   * Floor-area share of buildings meeting gap_to_height_min
   */
  gap_to_height_ok_share?: number;
  /**
   * Attached buildings deeper than 15 m or covering more than 85% of their plot, plus courtyard houses
   */
  light_well_needed?: number;
  light_well_missing?: number;
  /**
   * Court / light-well area over the footprint of the buildings that need one
   */
  light_well_share?: number;
  /**
   * BlockTypology -> share of the buildable block area
   */
  typology_mix?: {
    [k: string]: number;
  };
  /**
   * Climate group the design values were read for
   */
  climate?: string;
  breathability: number;
  /**
   * Pairs of buildings closer than the spacing floor (3 m / 0.25 x height up to 15 m, 6 m / 0.3 x height above; party walls up to 24 m exempt) after massing
   */
  spacing_violations?: number;
  /**
   * Pairs massing brought up to the spacing floor (fewer floors or a smaller footprint)
   */
  spacing_repaired?: number;
  /**
   * Streets below the least carriageway, footpath or length for their class
   */
  street_issues?: number;
  /**
   * Buildings whose height had to be derived
   */
  heights_estimated?: number;
  /**
   * Plots left without a building (no street access, or too small for any typology down the fallback chain); the reasons are in the R-MAS-BUILDABLE guideline
   */
  plots_open?: number;
  /**
   * Plots that could not take their block's typology and got its lower fallback (e.g. a tower lot too small becomes a slab)
   */
  plots_fallback?: number;
  /**
   * Plots too small for any typology that were joined to a neighbouring plot of their block so the building there could use them (RFC-0015); plots_open counts what is still left open, with its reason
   */
  plots_merged?: number;
}
/**
 * RFC-0018, Explore mode: the design measured against the statutory code it was NOT held to. status within = no checked rule of the code is exceeded (rules in unchecked were not checked); exceeds = items lists every rule the design goes beyond, with the delta. Never a compliance claim: passed says only whether the safety floors and the user's own limits hold
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BaselineReport".
 */
export interface BaselineReport {
  pack: "dcpr" | "udcpr" | "gdcr" | "generic";
  /**
   * e.g. DCPR 2034
   */
  label?: string;
  status: "within" | "exceeds";
  items: {
    constraint_id: Id;
    message: string;
    actual: number;
    limit: number;
    /**
     * actual - limit (negative for a minimum not reached)
     */
    delta: number;
    /**
     * delta / limit, when the limit is not 0
     */
    delta_share?: number;
    element_ids?: string[];
    kind?: ConstraintKind;
    outcome?: ViolationOutcome;
    unit?: ConstraintUnit;
    code_ref?: CodeRef;
    review_status?: ReviewStatus;
  }[];
  unchecked?: {
    constraint_id: Id;
    message: string;
    /**
     * @minItems 1
     */
    needs: [string, ...string[]];
    rule_count?: number;
    kind?: ConstraintKind;
    code_ref?: CodeRef;
    review_status?: ReviewStatus;
  }[];
  /**
   * The code's strictest site-wide FSI, for 'FSI 7.1 · DCPR allows 2.4 here · +196%'
   */
  fsi_permissible?: number;
}
/**
 * How a design option (US4) was made, so it can be regenerated byte for byte and promoted into the working intent (RFC-0008). Absent on variants that are not options
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "DesignOption".
 */
export interface DesignOption {
  /**
   * ULID
   */
  set_id?: string;
  /**
   * Stable label, e.g. 'As briefed', 'Option 7'
   */
  label: string;
  index: number;
  base_seed: number;
  origin?: "explore" | "offspring";
  /**
   * Optimiser gene name -> normalised value
   */
  genome: {
    [k: string]: number;
  };
  /**
   * UPS JSON pointer of each DesignIntent parameter the option changed -> the value used (empty for 'As briefed')
   */
  params: {
    [k: string]: number;
  };
  /**
   * Pareto front (1 = best); omitted when not ranked
   */
  front?: number;
  /**
   * e.g. nsga2
   */
  method?: string;
}
/**
 * Totals of one massing preview (RFC-0019). built_area_m2 is the same for every preview of a design unless a height cap binds; shortfall_m2 > 0 then says how much of the goal could not be placed
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "PreviewMetrics".
 */
export interface PreviewMetrics {
  fsi: number;
  built_area_m2: number;
  /**
   * min(FSI target, FSI cap) x site area
   */
  goal_built_area_m2: number;
  shortfall_m2: number;
  buildings: number;
  /**
   * Footprints (podiums included) over the site area
   */
  coverage: number;
  spacing_violations: number;
  height_min_m?: number;
  height_max_m?: number;
  height_median_m?: number;
  floors_min?: number;
  floors_max?: number;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "MassingPreview".
 */
export interface MassingPreview {
  metrics: PreviewMetrics;
  buildings: PreviewBuilding[];
}
/**
 * A building of a massing preview (RFC-0019): the same id and plot as in buildings (use and typology are read from there), another footprint and height
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "PreviewBuilding".
 */
export interface PreviewBuilding {
  id: string;
  parcel_id: string;
  footprint: Polygon;
  height_m: number;
  floors: number;
  base_m?: number;
  structure?: "building" | "podium";
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ExportBundle".
 */
export interface ExportBundle {
  id: Id;
  variant_id: Id;
  /**
   * @minItems 1
   */
  formats: [
    "3dm" | "ifc" | "dxf" | "gltf" | "obj" | "geojson" | "pdf_book" | "xlsx",
    ...("3dm" | "ifc" | "dxf" | "gltf" | "obj" | "geojson" | "pdf_book" | "xlsx")[]
  ];
  files: {
    format: "3dm" | "ifc" | "dxf" | "gltf" | "obj" | "geojson" | "pdf_book" | "xlsx";
    uri: string;
    size_bytes: number;
    checksum: string;
  }[];
  attributions: string[];
  simplifications: string[];
  /**
   * True only when the source variant passed all hard constraints (and, in Explore mode, is also within its statutory baseline)
   */
  compliant: boolean;
  violation_label?: string;
  status: "queued" | "building" | "ready" | "failed";
  /**
   * Present (true) only when local data used is not yet professionally checked (RFC-0002)
   */
  provisional_data?: true;
  /**
   * Plain notice carried in the bundle and every file
   */
  data_notice?: string;
  /**
   * RFC-0018. explore (the default for new work) = statutory code packs are not binding: every result is reported against the code as a baseline delta and never labelled compliant when it is not; comply = the code binds and violations fail the design. Safety floors (spacing by height, workable streets, every building has a height) and the user's own limits bind in both modes. Absent on objects made before UPS 1.9.0 = comply
   */
  mode?: "explore" | "comply";
  /**
   * RFC-0018, Explore: the design against the statutory baseline in plain words, e.g. 'Explore mode: not held to DCPR 2034; exceeds it on 3 rules (FSI 3.1, DCPR allows 2.4 here, +29%)'. Carried in every file
   */
  baseline_note?: string;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Problem".
 */
export interface Problem {
  code:
    | "UNSUPPORTED_SCHEMA_VERSION"
    | "VALIDATION_FAILED"
    | "NOT_FOUND"
    | "FORBIDDEN"
    | "UNAUTHENTICATED"
    | "CONFLICT"
    | "INTENT_NOT_CONFIRMED"
    | "SITE_OUT_OF_RANGE"
    | "BOUNDARY_UNREADABLE"
    | "CONSTRAINT_VIOLATION"
    | "GENERATION_FAILED"
    | "TIMEOUT"
    | "UPSTREAM_UNAVAILABLE"
    | "INTERNAL";
  /**
   * Plain language: what happened and what to do
   */
  message: string;
  detail?: string;
  retryable: boolean;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Envelope".
 */
export interface Envelope {
  schema_version: SemVer;
  object_type: ObjectType;
  id: Id;
  created_at: string;
  trace_id: string;
  payload: {};
}
/**
 * The designer's brief (RFC-0003). Only text is ever sent to the external brief reader (constitution VIII); the object as a whole never is. reading is the latest reading of the text; each DesignIntent also keeps a snapshot of the reading it was built from (DesignIntent.brief_reading).
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "Brief".
 */
export interface Brief {
  id: Id;
  project_id: Id;
  /**
   * The designer's words. The ONLY brief field that may be sent to the external brief reader (constitution VIII).
   */
  text: string;
  language: string;
  /**
   * @maxItems 20
   */
  reference_sample_ids?:
    | []
    | [Id]
    | [Id, Id]
    | [Id, Id, Id]
    | [Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id]
    | [Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id, Id];
  user_limits?: UserLimits;
  created_at?: string;
  confidentiality?: Confidentiality;
  /**
   * RESERVED (RFC-0003): reference images named in data-model.md. Not produced yet; producers omit it or send [].
   *
   * @maxItems 20
   */
  reference_images?:
    | []
    | [ReferenceImage]
    | [ReferenceImage, ReferenceImage]
    | [ReferenceImage, ReferenceImage, ReferenceImage]
    | [ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage]
    | [ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage]
    | [ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage]
    | [ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage, ReferenceImage]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ]
    | [
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage,
        ReferenceImage
      ];
  reading?: BriefReading;
}
/**
 * RESERVED (RFC-0003): not produced yet.
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "ReferenceImage".
 */
export interface ReferenceImage {
  uri: StorageUri;
  caption?: string;
  licence?: string;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "PrecedentMatch".
 */
export interface PrecedentMatch {
  sample_id: Id;
  name: string;
  similarity: UnitScore;
  key?: string;
  /**
   * CitySample.region (a shared Region enum is on the UPS 2.0 cleanup list)
   */
  region?: string;
  climate_zone?: string;
  components?: MatchComponents;
  vector_origins?: MatchVectorOrigins;
  headline: PrecedentHeadline;
  /**
   * Full metric set; present only when the request asked for include: ["metrics"]
   */
  metrics?: MetricValue[];
}
/**
 * Per-modality similarity, only for the modalities in the query
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "MatchComponents".
 */
export interface MatchComponents {
  text?: UnitScore;
  feel?: UnitScore;
  form?: UnitScore;
}
/**
 * Where the matched sample's vectors come from, so placeholder feel is never shown as measured
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "MatchVectorOrigins".
 */
export interface MatchVectorOrigins {
  form: VectorOrigin;
  feel: VectorOrigin;
}
/**
 * Compact headline carried by every match. Precomputed and stored in the search index at library-index time; analysis_versions holds the version of each analysis the values came from (keys cover every metrics[].analysis_id) and the index rebuilds the headline when any differs from the registry
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "PrecedentHeadline".
 */
export interface PrecedentHeadline {
  /**
   * @maxItems 4
   */
  metrics:
    | []
    | [HeadlineMetric]
    | [HeadlineMetric, HeadlineMetric]
    | [HeadlineMetric, HeadlineMetric, HeadlineMetric]
    | [HeadlineMetric, HeadlineMetric, HeadlineMetric, HeadlineMetric];
  analysis_versions: AnalysisVersions;
  indexed_at?: string;
}
/**
 * One headline value. Same shape as FabricFingerprint.headline_metrics items, which become $ref HeadlineMetric in UPS 2.0
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "HeadlineMetric".
 */
export interface HeadlineMetric {
  analysis_id: string;
  label: string;
  value: number;
  unit: string;
  estimated: boolean;
  confidence?: UnitScore;
}
/**
 * One /search answer, as stored or enveloped to replay how precedents were picked. Holds no brief text
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "PrecedentSearchResult".
 */
export interface PrecedentSearchResult {
  /**
   * @minItems 1
   */
  modalities: [SearchModality, ...SearchModality[]];
  include?: "metrics"[];
  /**
   * @maxItems 100
   */
  matches: PrecedentMatch[];
  searched_at?: string;
}
/**
 * A weighted blend of precedent vectors. It has no subject, so it is not a FormVector/FeelVector
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BlendResult".
 */
export interface BlendResult {
  form: BlendForm;
  feel: BlendFeel;
  provenance: Provenance;
  vector_origins?: BlendVectorOrigins;
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BlendForm".
 */
export interface BlendForm {
  /**
   * @minItems 1
   */
  features: [UnitScore, ...UnitScore[]];
  feature_index_version: SemVer;
  estimated_mask?: boolean[];
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BlendFeel".
 */
export interface BlendFeel {
  scores: FeelScores;
}
/**
 * The eight feel scores (RFC-0004). Same shape as FeelVector.scores, which becomes $ref FeelScores in UPS 2.0
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "FeelScores".
 */
export interface FeelScores {
  enclosure: UnitScore;
  complexity: UnitScore;
  legibility: UnitScore;
  human_scale: UnitScore;
  transparency: UnitScore;
  imageability: UnitScore;
  safety: UnitScore;
  liveliness: UnitScore;
}
/**
 * Every origin among the blended vectors; a synthetic-seed input is never dropped
 *
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "BlendVectorOrigins".
 */
export interface BlendVectorOrigins {
  form?: VectorOrigin[];
  feel?: VectorOrigin[];
}
