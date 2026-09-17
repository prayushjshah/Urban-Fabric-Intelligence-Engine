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
  source: "precedent" | "code" | "user" | "default";
  precedent_refs?: PrecedentRef[];
  code_ref?: {
    pack: "dcpr" | "udcpr" | "gdcr" | "generic";
    clause: string;
  };
  user_ref?: {
    user_id: Id;
    edit_id?: Id;
  };
  note?: string;
};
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
  | "Problem";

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
  storage_uri: string;
  derived_only: boolean;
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
}
/**
 * This interface was referenced by `UPS`'s JSON-Schema
 * via the `definition` "VersionStamp".
 */
export interface VersionStamp {
  schema: SemVer;
  kernel?: SemVer;
  analysis_catalogue?: SemVer;
  perception_model?: string;
  intent_model?: string;
  codepack?: string;
  /**
   * Local data versions the object was made with (RFC-0002)
   */
  data_versions?: DataVersion[];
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
  };
  code_pack?: {
    id: "dcpr" | "udcpr" | "gdcr" | "generic";
    version: string;
    zone?: string;
    inputs?: {};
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
  resolution: "auto_resolved_by_constraint" | "needs_user_choice";
  options?: {
    label: string;
    patch: {}[];
  }[];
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
  }[];
  open_spaces: {
    id: string;
    geometry: Polygon;
    kind: "plaza" | "square" | "pocket" | "green";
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
  };
  constraint_report: {
    passed: boolean;
    violations: {
      constraint_id: Id;
      message: string;
      actual: number;
      limit: number;
      element_ids?: string[];
    }[];
  };
  reanalysis?: {
    form_vector_id?: Id;
    feel_vector_id?: Id;
  };
  content_hash: string;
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
   * True only when the source variant passed all hard constraints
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
