# GENERATED from packages/schema/jsonschema — do not edit. Run scripts/generate.py.

from __future__ import annotations

from enum import Enum, StrEnum
from typing import Any, Literal

from pydantic import (
    AnyUrl,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    RootModel,
    constr,
)


class Category(StrEnum):
    form = 'form'
    environment = 'environment'
    spatial = 'spatial'
    access = 'access'
    socioeconomic = 'socioeconomic'
    perception = 'perception'


class OutputKind(StrEnum):
    scalar = 'scalar'
    distribution = 'distribution'
    raster = 'raster'


class Method(StrEnum):
    minmax = 'minmax'
    zscore = 'zscore'
    log_minmax = 'log_minmax'
    none = 'none'


class Normalisation(BaseModel):
    method: Method | None = None
    params: dict[str, Any] | None = None


class CostClass(StrEnum):
    cpu_light = 'cpu_light'
    cpu_heavy = 'cpu_heavy'
    gpu = 'gpu'


class Count(RootModel[float]):
    root: float = Field(..., ge=0.0)


class Distribution(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    bin_edges: list[float] = Field(..., min_length=2)
    counts: list[Count] = Field(..., min_length=1)


class Distribution1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    bin_edges: list[float] = Field(..., min_length=2)
    counts: list[Count] = Field(..., min_length=1)


class Distribution2(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    bin_edges: list[float] = Field(..., min_length=2)
    counts: list[Count] = Field(..., min_length=1)


class Confidentiality(Enum):
    standard = 'standard'
    restricted = 'restricted'


class CarAccess(Enum):
    none = 'none'
    limited = 'limited'
    full = 'full'


class SignalLevel(Enum):
    low = 'low'
    medium = 'medium'
    high = 'high'


class SignalUse(Enum):
    residential = 'residential'
    commercial = 'commercial'
    civic = 'civic'
    mixed = 'mixed'
    industrial = 'industrial'


class SignalAttractor(Enum):
    plaza = 'plaza'
    landmark = 'landmark'
    transit = 'transit'
    water = 'water'
    view_axis = 'view_axis'


class StyleKeyword(RootModel[str]):
    root: str = Field(..., min_length=1)


class PrecedentPlace(RootModel[str]):
    root: str = Field(..., min_length=1)


class Note(RootModel[str]):
    root: str = Field(..., min_length=1)


class Kind(Enum):
    population = 'population'
    homes = 'homes'
    dwellings_per_ha = 'dwellings_per_ha'
    persons_per_ha = 'persons_per_ha'
    built_up_area_m2 = 'built_up_area_m2'
    revenue = 'revenue'


class BriefQuantity(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    kind: Kind
    value: float = Field(..., gt=0.0)
    currency: str | None = Field(
        None, description='ISO 4217, for revenue', pattern='^[A-Z]{3}$'
    )


class Dimension(Enum):
    height = 'height'
    grain = 'grain'
    spacing = 'spacing'
    open_space = 'open_space'
    green = 'green'
    pedestrian_share = 'pedestrian_share'
    street_width = 'street_width'
    intensity = 'intensity'
    street_pattern = 'street_pattern'


class Direction(Enum):
    up = 'up'
    down = 'down'


class FeelDimension(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    word: str | None = Field(None, max_length=40, min_length=1)
    dimension: Dimension
    direction: Direction


class FilledByRule(RootModel[str]):
    root: str = Field(..., pattern='^[a-z_]+$')


class LayerCounts(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    streets_all: int | None = Field(None, ge=0)
    streets_analysis: int | None = Field(None, ge=0)
    buildings: int | None = Field(None, ge=0)
    blocks: int | None = Field(None, ge=0)
    blocks_interior: int | None = Field(None, ge=0)
    open_space: int | None = Field(None, ge=0)
    land_use: int | None = Field(None, ge=0)
    trees: int | None = Field(None, ge=0)
    pois: int | None = Field(None, ge=0)
    repaired_geometries: int | None = Field(None, ge=0)


class Region(StrEnum):
    south_asia = 'south_asia'
    east_asia = 'east_asia'
    southeast_asia = 'southeast_asia'
    west_asia = 'west_asia'
    africa = 'africa'
    europe = 'europe'
    north_america = 'north_america'
    latin_america = 'latin_america'
    oceania = 'oceania'


class Status(StrEnum):
    acquiring = 'acquiring'
    acquired = 'acquired'
    analysing = 'analysing'
    analysed = 'analysed'
    indexed = 'indexed'
    failed = 'failed'


class Id(RootModel[str]):
    root: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')


class SemVer(RootModel[str]):
    root: str = Field(..., pattern='^\\d+\\.\\d+\\.\\d+$')


class UnitScore(RootModel[float]):
    root: float = Field(..., ge=0.0, le=1.0)


class Position(RootModel[list[float]]):
    root: list[float] = Field(..., max_length=3, min_length=2)


class Point(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    type: Literal['Point']
    coordinates: list[float] = Field(..., max_length=3, min_length=2)


class LineString(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    type: Literal['LineString']
    coordinates: list[Position] = Field(..., min_length=2)


class Coordinate(RootModel[list[Position]]):
    root: list[Position] = Field(..., min_length=4)


class Polygon(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    type: Literal['Polygon']
    coordinates: list[Coordinate] = Field(..., min_length=1)


class Coordinate1Item(RootModel[list[Position]]):
    root: list[Position] = Field(..., min_length=4)


class Coordinate1(RootModel[list[Coordinate1Item]]):
    root: list[Coordinate1Item] = Field(..., min_length=1)


class MultiPolygon(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    type: Literal['MultiPolygon']
    coordinates: list[Coordinate1] = Field(..., min_length=1)


class ObjectType(StrEnum):
    CitySample = 'CitySample'
    Analysis = 'Analysis'
    MetricValue = 'MetricValue'
    FormVector = 'FormVector'
    FeelVector = 'FeelVector'
    FabricFingerprint = 'FabricFingerprint'
    SiteContext = 'SiteContext'
    DesignIntent = 'DesignIntent'
    DesignVariant = 'DesignVariant'
    ExportBundle = 'ExportBundle'
    Problem = 'Problem'
    Brief = 'Brief'
    PrecedentSearchResult = 'PrecedentSearchResult'
    BlendResult = 'BlendResult'


class Envelope(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    schema_version: str = Field(..., pattern='^\\d+\\.\\d+\\.\\d+$')
    object_type: ObjectType
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    created_at: AwareDatetime
    trace_id: str = Field(..., pattern='^[0-9a-f]{32}$')
    payload: dict[str, Any]


class PrecedentRef(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    sample_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    weight: float = Field(..., ge=0.0, le=1.0)


class Source(StrEnum):
    precedent = 'precedent'
    code = 'code'
    user = 'user'
    default = 'default'
    data = 'data'


class Pack(StrEnum):
    dcpr = 'dcpr'
    udcpr = 'udcpr'
    gdcr = 'gdcr'
    generic = 'generic'


class UserRef(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    user_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    edit_id: str | None = Field(
        None, description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )


class Level(StrEnum):
    local = 'local'
    region = 'region'
    global_ = 'global'


class Statistic(StrEnum):
    median = 'median'
    weighted_median = 'weighted_median'
    quantile = 'quantile'
    share = 'share'
    derived = 'derived'


class Kind1(StrEnum):
    precedent = 'precedent'
    library = 'library'
    typology_profile = 'typology_profile'
    layer_stats = 'layer_stats'
    use_stats = 'use_stats'
    methods = 'methods'
    case_study = 'case_study'
    site_context = 'site_context'
    height_context = 'height_context'


class Dataset(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    kind: Kind1
    id: str = Field(..., pattern='^[A-Za-z0-9_.:-]{1,128}$')
    weight: float | None = Field(None, ge=0.0, le=1.0)


class Factor(RootModel[str]):
    root: str = Field(..., min_length=1)


class Attestation(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    source: str = Field(..., min_length=1)
    date: str = Field(..., min_length=1)
    record: str | None = Field(None, min_length=1)


class Place(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    sample_id: str = Field(..., min_length=1)
    weight: float = Field(..., ge=0.0, le=1.0)


class EvidenceWeighting(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    rule: str = Field(..., min_length=1)
    factors: list[Factor] = Field(..., min_length=1)
    attestation: Attestation | None = None
    n_weighted: int = Field(..., ge=0)
    weight_total: float | None = Field(None, ge=0.0)
    not_mapped: int | None = Field(None, ge=0)
    places: list[Place] | None = None


class Unit(StrEnum):
    m = 'm'
    m2 = 'm2'
    ratio = 'ratio'
    share = 'share'
    score = 'score'
    count = 'count'
    floors = 'floors'
    spaces_per_100m2 = 'spaces_per_100m2'
    deg = 'deg'


class DataVersion(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    cell_key: str = Field(
        ...,
        description='Data Hub grid cell (0.005 deg)',
        pattern='^g5:-?[0-9]+:-?[0-9]+$',
    )
    version_id: str = Field(
        ...,
        description='A merged library version (ULID) or provisional:<collection ULID>',
        pattern='^([0-9A-HJKMNP-TV-Z]{26}|provisional:[0-9A-HJKMNP-TV-Z]{26})$',
    )


class Kind2(StrEnum):
    streets = 'streets'
    parcels = 'parcels'
    footprints = 'footprints'
    heights = 'heights'
    model_3d = 'model_3d'
    street_imagery = 'street_imagery'
    satellite = 'satellite'
    open_space = 'open_space'
    land_use = 'land_use'
    pois = 'pois'
    trees = 'trees'
    climate = 'climate'
    population = 'population'
    pricing = 'pricing'


class AccessMode(StrEnum):
    official_api = 'official_api'
    bulk_download = 'bulk_download'


class VectorOrigin(Enum):
    synthetic_seed = 'synthetic-seed'
    analysed = 'analysed'


class KernelOptions(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    amalgamate: bool | None = Field(
        None,
        description='Plot amalgamation where the code pack permits more floor area',
    )
    podium: bool | None = Field(
        None,
        description='Tower-on-podium where the code pack permits it and FSI floor area is kept',
    )
    typology: bool | None = Field(
        None,
        description='Block typologies and a buildable area per plot (RFC-0013); written only when false (blocks.typology off)',
    )


class BlockTypology(Enum):
    closed_perimeter_block = 'closed_perimeter_block'
    open_perimeter_block = 'open_perimeter_block'
    terrace_row = 'terrace_row'
    semi_detached = 'semi_detached'
    detached_pavilion = 'detached_pavilion'
    courtyard_house = 'courtyard_house'
    tower_in_park = 'tower_in_park'
    slab = 'slab'
    point_block_on_podium = 'point_block_on_podium'
    informal_organic = 'informal_organic'


class TypologyPreference(Enum):
    auto = 'auto'
    off = 'off'
    mixed = 'mixed'
    closed_perimeter_block = 'closed_perimeter_block'
    open_perimeter_block = 'open_perimeter_block'
    terrace_row = 'terrace_row'
    semi_detached = 'semi_detached'
    detached_pavilion = 'detached_pavilion'
    courtyard_house = 'courtyard_house'
    tower_in_park = 'tower_in_park'
    slab = 'slab'
    point_block_on_podium = 'point_block_on_podium'
    informal_organic = 'informal_organic'


class FeelScores(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    enclosure: float = Field(..., ge=0.0, le=1.0)
    complexity: float = Field(..., ge=0.0, le=1.0)
    legibility: float = Field(..., ge=0.0, le=1.0)
    human_scale: float = Field(..., ge=0.0, le=1.0)
    transparency: float = Field(..., ge=0.0, le=1.0)
    imageability: float = Field(..., ge=0.0, le=1.0)
    safety: float = Field(..., ge=0.0, le=1.0)
    liveliness: float = Field(..., ge=0.0, le=1.0)


class CodeRef(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    pack: Pack
    clause: str = Field(..., min_length=1)
    rule_id: str | None = Field(
        None,
        description='Code-pack rule id, e.g. dcpr.19.table6.min_road_width',
        pattern='^[a-z]+\\.[0-9a-z_.()-]+$',
    )


class ReviewStatus(Enum):
    extracted = 'extracted'
    needs_expert_review = 'needs_expert_review'
    verified = 'verified'


class ConstraintKind(Enum):
    fsi_max = 'fsi_max'
    coverage_max = 'coverage_max'
    height_max = 'height_max'
    setback_front = 'setback_front'
    setback_side = 'setback_side'
    setback_rear = 'setback_rear'
    road_width_min = 'road_width_min'
    parking_min = 'parking_min'
    use_restriction = 'use_restriction'
    open_space_min = 'open_space_min'


class ConstraintUnit(Enum):
    ratio = 'ratio'
    share = 'share'
    m = 'm'
    spaces_per_100m2 = 'spaces_per_100m2'
    none = 'none'


class ConstraintSource(Enum):
    code = 'code'
    user = 'user'
    site = 'site'
    default = 'default'


class AutoOff(Enum):
    auto = 'auto'
    off = 'off'


class DesignMode(Enum):
    explore = 'explore'
    comply = 'comply'


class ViolationOutcome(Enum):
    above_max = 'above_max'
    below_min = 'below_min'
    no_matching_case = 'no_matching_case'


class Status1(Enum):
    used = 'used'
    cross_check = 'cross_check'
    no_data = 'no_data'
    baseline = 'baseline'
    cap = 'cap'


class DensityTier(Enum):
    primary = 'primary'
    secondary = 'secondary'
    tertiary = 'tertiary'
    context = 'context'
    statutory = 'statutory'
    none = 'none'


class Kind3(Enum):
    brief_vs_code = 'brief_vs_code'
    brief_vs_user_limit = 'brief_vs_user_limit'
    brief_vs_site = 'brief_vs_site'
    precedent_vs_precedent = 'precedent_vs_precedent'


class AffectedParam(RootModel[str]):
    root: str = Field(..., pattern='^/')


class Resolution(Enum):
    auto_resolved_by_constraint = 'auto_resolved_by_constraint'
    needs_user_choice = 'needs_user_choice'
    reported_as_baseline = 'reported_as_baseline'


class Option(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    label: str
    patch: list[dict[str, Any]]


class Conflict(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    kind: Kind3
    message: str = Field(..., min_length=1)
    affected_params: list[AffectedParam] = Field(..., min_length=1)
    constraint_ref: str | None = Field(
        None, description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    resolution: Resolution = Field(
        ...,
        description='reported_as_baseline (RFC-0018): Explore mode, the code is not applied; the conflict states the delta against it',
    )
    options: list[Option] | None = None
    rule_kind: ConstraintKind | None = None
    code_ref: CodeRef | None = None


class Kind4(Enum):
    road = 'road'
    attractor = 'attractor'
    height_zone = 'height_zone'
    parcel = 'parcel'


class Lock(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    kind: Kind4
    geometry: Point | LineString | Polygon | MultiPolygon
    values: dict[str, Any] | None = None
    created_by: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')


class Op(Enum):
    add = 'add'
    remove = 'remove'
    replace = 'replace'
    move = 'move'
    copy = 'copy'
    test = 'test'


class DiffItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    op: Op
    path: str
    from_: str | None = Field(None, alias='from')
    value: Any | None = None


class AffectedStage(RootModel[int]):
    root: int = Field(..., ge=1, le=8)


class Status2(Enum):
    draft = 'draft'
    awaiting_review = 'awaiting_review'
    confirmed = 'confirmed'
    superseded = 'superseded'


class Value(StrEnum):
    low = 'low'
    medium = 'medium'
    high = 'high'


class Value1(StrEnum):
    low = 'low'
    mid = 'mid'
    high = 'high'


class Value2(StrEnum):
    intimate = 'intimate'
    balanced = 'balanced'
    generous = 'generous'


class Precedent(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    sample_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    name: str | None = None
    similarity: float = Field(..., ge=0.0, le=1.0)
    weight: float = Field(..., ge=0.0, le=1.0)
    locked: bool | None = False


class Value3(StrEnum):
    none = 'none'
    limited = 'limited'
    full = 'full'


class Value4(StrEnum):
    none = 'none'
    shared = 'shared'
    segregated = 'segregated'


class Value5(StrEnum):
    fine = 'fine'
    medium = 'medium'
    coarse = 'coarse'


class Value6(StrEnum):
    auto = 'auto'
    mixed = 'mixed'
    closed_perimeter_block = 'closed_perimeter_block'
    open_perimeter_block = 'open_perimeter_block'
    terrace_row = 'terrace_row'
    semi_detached = 'semi_detached'
    detached_pavilion = 'detached_pavilion'
    courtyard_house = 'courtyard_house'
    tower_in_park = 'tower_in_park'
    slab = 'slab'
    point_block_on_podium = 'point_block_on_podium'
    informal_organic = 'informal_organic'


class Weight(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    typology: BlockTypology
    weight: float = Field(..., gt=0.0, le=1.0)


class Value7(StrEnum):
    uniform = 'uniform'
    attractor = 'attractor'
    gradient = 'gradient'
    painted = 'painted'


class StepbackRule(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    above_m: float = Field(..., ge=0.0)
    depth_m: float = Field(..., ge=0.0)


class Type(Enum):
    plaza = 'plaza'
    landmark = 'landmark'
    transit = 'transit'
    water = 'water'
    view_axis = 'view_axis'


class LocationRule(Enum):
    centroid = 'centroid'
    access = 'access'
    edge = 'edge'
    explicit = 'explicit'
    axis = 'axis'


class Shape(Enum):
    linear = 'linear'
    gaussian = 'gaussian'
    step = 'step'


class FalloffCurve(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    shape: Shape
    params: dict[str, Any] | None = None


class Value8(StrEnum):
    none = 'none'
    partial = 'partial'
    continuous = 'continuous'


class Value9(StrEnum):
    regular = 'regular'
    syncopated = 'syncopated'
    varied = 'varied'


class Value10(StrEnum):
    flat = 'flat'
    pitched = 'pitched'
    terrace = 'terrace'
    mixed = 'mixed'


class HierarchyEnum(Enum):
    plaza = 'plaza'
    square = 'square'
    pocket = 'pocket'
    green = 'green'


class Value11(StrEnum):
    none = 'none'
    partial = 'partial'
    continuous = 'continuous'


class Status3(Enum):
    within = 'within'
    exceeds = 'exceeds'


class Item(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    constraint_id: str = Field(
        ..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    message: str = Field(..., min_length=1)
    actual: float
    limit: float
    delta: float = Field(
        ..., description='actual - limit (negative for a minimum not reached)'
    )
    delta_share: float | None = Field(
        None, description='delta / limit, when the limit is not 0'
    )
    element_ids: list[str] | None = None
    kind: ConstraintKind | None = None
    outcome: ViolationOutcome | None = None
    unit: ConstraintUnit | None = None
    code_ref: CodeRef | None = None
    review_status: ReviewStatus | None = None


class Need(RootModel[str]):
    root: str = Field(..., pattern='^[a-z0-9_]{1,64}$')


class UncheckedItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    constraint_id: str = Field(
        ..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    message: str = Field(..., min_length=1)
    needs: list[Need] = Field(..., min_length=1)
    rule_count: int | None = Field(None, ge=1)
    kind: ConstraintKind | None = None
    code_ref: CodeRef | None = None
    review_status: ReviewStatus | None = None


class BaselineReport(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    pack: Pack
    label: str | None = Field(None, description='e.g. DCPR 2034', min_length=1)
    status: Status3
    items: list[Item]
    unchecked: list[UncheckedItem] | None = None
    fsi_permissible: float | None = Field(
        None,
        description="The code's strictest site-wide FSI, for 'FSI 7.1 · DCPR allows 2.4 here · +196%'",
        ge=0.0,
    )


class PreviewMetrics(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    fsi: float = Field(..., ge=0.0)
    built_area_m2: float = Field(..., ge=0.0)
    goal_built_area_m2: float = Field(
        ..., description='min(FSI target, FSI cap) x site area', ge=0.0
    )
    shortfall_m2: float = Field(..., ge=0.0)
    buildings: int = Field(..., ge=0)
    coverage: float = Field(
        ...,
        description='Footprints (podiums included) over the site area',
        ge=0.0,
        le=1.0,
    )
    spacing_violations: int = Field(..., ge=0)
    height_min_m: float | None = Field(None, ge=0.0)
    height_max_m: float | None = Field(None, ge=0.0)
    height_median_m: float | None = Field(None, ge=0.0)
    floors_min: int | None = Field(None, ge=0)
    floors_max: int | None = Field(None, ge=0)


class Structure(Enum):
    building = 'building'
    podium = 'podium'


class PreviewBuilding(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str
    parcel_id: str
    footprint: Polygon
    height_m: float = Field(..., gt=0.0)
    floors: int = Field(..., ge=1)
    base_m: float | None = Field(0, ge=0.0)
    structure: Structure | None = 'building'


class MassingPreview(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    metrics: PreviewMetrics
    buildings: list[PreviewBuilding]


class TypologyMix1(RootModel[float]):
    root: float = Field(..., ge=0.0, le=1.0)


class BuildableMetrics(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    coverage: float = Field(
        ...,
        description='Building footprints over the area of the plots they stand on',
        ge=0.0,
        le=1.0,
    )
    setback_front_m: float | None = Field(None, ge=0.0)
    setback_side_m: float | None = Field(None, ge=0.0)
    setback_rear_m: float | None = Field(None, ge=0.0)
    gap_median_m: float | None = Field(None, ge=0.0)
    gap_p10_m: float | None = Field(None, ge=0.0)
    attached_share: float | None = Field(
        None, description='Buildings sharing a wall with a neighbour', ge=0.0, le=1.0
    )
    frontage_continuity: float | None = Field(
        None,
        description='Share of block street edges with a building within the street-wall band',
        ge=0.0,
        le=1.0,
    )
    courtyard_share: float | None = Field(
        None,
        description="Courts and light wells inside footprints over the footprints' outer area",
        ge=0.0,
        le=1.0,
    )
    gap_to_height_median: float | None = Field(
        None,
        description="Median of each free-standing face's clear distance to the next building over the taller one's height",
        ge=0.0,
    )
    gap_to_height_min: float | None = Field(
        None, description="The least ratio the site's climate asks for", ge=0.0
    )
    gap_to_height_ok_share: float | None = Field(
        None,
        description='Floor-area share of buildings meeting gap_to_height_min',
        ge=0.0,
        le=1.0,
    )
    light_well_needed: int | None = Field(
        None,
        description='Attached buildings deeper than 15 m or covering more than 85% of their plot, plus courtyard houses',
        ge=0,
    )
    light_well_missing: int | None = Field(None, ge=0)
    light_well_share: float | None = Field(
        None,
        description='Court / light-well area over the footprint of the buildings that need one',
        ge=0.0,
        le=1.0,
    )
    typology_mix: dict[str, TypologyMix1] | None = Field(
        None, description='BlockTypology -> share of the buildable block area'
    )
    climate: str | None = Field(
        None, description='Climate group the design values were read for'
    )
    breathability: float = Field(..., ge=0.0, le=1.0)
    spacing_violations: int | None = Field(
        None,
        description='Pairs of buildings closer than the spacing floor (3 m / 0.25 x height up to 15 m, 6 m / 0.3 x height above; party walls up to 24 m exempt) after massing',
        ge=0,
    )
    spacing_repaired: int | None = Field(
        None,
        description='Pairs massing brought up to the spacing floor (fewer floors or a smaller footprint)',
        ge=0,
    )
    street_issues: int | None = Field(
        None,
        description='Streets below the least carriageway, footpath or length for their class',
        ge=0,
    )
    heights_estimated: int | None = Field(
        None, description='Buildings whose height had to be derived', ge=0
    )
    plots_open: int | None = Field(
        None,
        description='Plots left without a building (no street access, or too small for any typology down the fallback chain); the reasons are in the R-MAS-BUILDABLE guideline',
        ge=0,
    )
    plots_fallback: int | None = Field(
        None,
        description="Plots that could not take their block's typology and got its lower fallback (e.g. a tower lot too small becomes a slab)",
        ge=0,
    )
    plots_merged: int | None = Field(
        None,
        description='Plots too small for any typology that were joined to a neighbouring plot of their block so the building there could use them (RFC-0015); plots_open counts what is still left open, with its reason',
        ge=0,
    )


class Group(Enum):
    network = 'network'
    mobility = 'mobility'
    blocks = 'blocks'
    massing = 'massing'
    attractors = 'attractors'
    street_edge = 'street_edge'
    facade = 'facade'
    open_space = 'open_space'


class Origin(Enum):
    explore = 'explore'
    offspring = 'offspring'


class Genome(RootModel[float]):
    root: float = Field(..., ge=0.0, le=1.0)


class DesignOption(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    set_id: str | None = Field(
        None,
        description='The options study (job) that made it',
        pattern='^[0-9A-HJKMNP-TV-Z]{26}$',
    )
    label: str = Field(
        ..., description="Stable label, e.g. 'As briefed', 'Option 7'", min_length=1
    )
    index: int = Field(..., ge=0)
    base_seed: int = Field(..., ge=0, le=18446744073709551615)
    origin: Origin | None = None
    genome: dict[str, Genome] = Field(
        ..., description='Optimiser gene name -> normalised value'
    )
    params: dict[
        constr(
            pattern=r'^/(network|mobility|blocks|massing|street_edge|facade|open_space|feel_targets)/[a-z_]+$'
        ),
        float,
    ] = Field(
        ...,
        description="UPS JSON pointer of each DesignIntent parameter the option changed -> the value used (empty for 'As briefed')",
    )
    front: int | None = Field(
        None, description='Pareto front (1 = best); omitted when not ranked', ge=1
    )
    method: str | None = Field(None, description='e.g. nsga2', min_length=1)


class Status4(Enum):
    queued = 'queued'
    generating = 'generating'
    scoring = 'scoring'
    ready = 'ready'
    failed = 'failed'
    promoted = 'promoted'


class Class(Enum):
    arterial = 'arterial'
    collector = 'collector'
    local = 'local'
    lane = 'lane'
    pedestrian = 'pedestrian'


class Edge(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., min_length=1)
    geometry: LineString
    class_: Class = Field(..., alias='class')
    row_width_m: float = Field(..., gt=0.0)
    carriageway_m: float = Field(..., ge=0.0)
    footpath_m: float = Field(..., ge=0.0)
    one_way: bool | None = None
    locked: bool | None = None
    rule_refs: list[str] | None = None


class Network1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    edges: list[Edge]


class Block(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str
    geometry: Polygon
    courtyard: bool | None = None
    typology: BlockTypology | None = Field(
        None,
        description="The block's typology (RFC-0013); absent when typologies are off or the block is open space",
    )


class Parcel(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str
    block_id: str
    geometry: Polygon
    frontage_m: float | None = Field(None, ge=0.0)
    depth_m: float | None = Field(None, ge=0.0)


class Use(Enum):
    residential = 'residential'
    commercial = 'commercial'
    civic = 'civic'
    mixed = 'mixed'
    parking = 'parking'


class Stepback(BaseModel):
    above_m: float | None = None
    depth_m: float | None = None


class RoofForm1(Enum):
    flat = 'flat'
    pitched = 'pitched'
    terrace = 'terrace'
    mixed = 'mixed'


class Facade1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    wwr_ground: float | None = Field(None, ge=0.0, le=1.0)
    wwr_middle: float | None = Field(None, ge=0.0, le=1.0)
    wwr_top: float | None = Field(None, ge=0.0, le=1.0)
    bay_width_m: float | None = Field(None, ge=0.0)
    base_floors: int | None = Field(None, ge=0)
    top_floors: int | None = Field(None, ge=0)
    roof_form: RoofForm1 | None = None


class Building(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str
    parcel_id: str
    footprint: Polygon
    height_m: float = Field(..., gt=0.0)
    floors: int = Field(..., ge=1)
    use: Use
    stepbacks: list[Stepback] | None = None
    arcade: bool | None = None
    facade: Facade1 | None = None
    rule_refs: list[str] | None = None
    base_m: float | None = Field(
        0,
        description='Height of the podium the building stands on (RFC-0007). height_m stays the height above ground (DCPR Reg. 2(73)); floors counts floors above the base',
        ge=0.0,
    )
    structure: Structure | None = Field(
        'building',
        description='podium = a parking podium (DCPR Reg. 37(31)) whose footprint rings its tower; always use: parking (RFC-0007)',
    )
    typology: BlockTypology | None = Field(
        None,
        description='Typology of the block the building belongs to; its buildable area (set-backs, gaps, coverage, courts) follows it (RFC-0013)',
    )


class Kind5(Enum):
    plaza = 'plaza'
    square = 'square'
    pocket = 'pocket'
    green = 'green'
    water = 'water'


class OpenSpace1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str
    geometry: Polygon
    kind: Kind5 = Field(
        ...,
        description='water (RFC-0016, UPS 1.8.0): a mapped water body kept out of the buildable blocks; not counted in open_space_ratio',
    )


class Attractor1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str
    type: Type
    position: Point
    locked: bool | None = None


class Parking1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    on_street: int = Field(..., ge=0)
    podium: int = Field(..., ge=0)
    basement: int = Field(..., ge=0)


class Scores(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    yield_: float = Field(..., alias='yield', ge=0.0, le=1.0)
    walkability: float = Field(..., ge=0.0, le=1.0)
    character_match: float = Field(..., ge=0.0, le=1.0)
    daylight_proxy: float = Field(..., ge=0.0, le=1.0)
    overall: float = Field(..., ge=0.0, le=1.0)
    open_space: float | None = Field(
        None,
        description="Provided open space against the larger of the code minimum and the intent's target (RFC-0008)",
        ge=0.0,
        le=1.0,
    )
    breathability: float | None = Field(
        None,
        description='Light and air between buildings: gap-to-height, light wells of deep attached buildings and plot coverage (RFC-0013; metrics.buildable)',
        ge=0.0,
        le=1.0,
    )


class BuiltAreaByUse(RootModel[float]):
    root: float = Field(..., ge=0.0)


class Metrics(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    fsi_achieved: float = Field(..., ge=0.0)
    built_area_m2: float = Field(..., ge=0.0)
    built_area_by_use: dict[str, BuiltAreaByUse]
    open_space_ratio: float = Field(..., ge=0.0, le=1.0)
    parking_provided: int = Field(..., ge=0)
    block_metrics: dict[str, Any] | None = None
    fsi_exempt_area_m2: float | None = Field(
        None,
        description='Floor area excluded from FSI, e.g. floors used only for parking (DCPR Reg. 31(1)(iii)); built_area_m2 and fsi_achieved exclude it (RFC-0007)',
        ge=0.0,
    )
    fsi_permissible: float | None = Field(
        None,
        description='Strictest fsi_max hard constraint the variant was checked against; absent when the site has none (RFC-0008)',
        ge=0.0,
    )
    buildable: BuildableMetrics | None = None


class Violation(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    constraint_id: str = Field(
        ..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    message: str
    actual: float
    limit: float
    element_ids: list[str] | None = None
    kind: ConstraintKind | None = None
    outcome: ViolationOutcome | None = None
    unit: ConstraintUnit | None = None
    source: ConstraintSource | None = None
    code_ref: CodeRef | None = None
    review_status: ReviewStatus | None = Field(
        None,
        description="Review status of the broken code rule, so clients can say 'rule not yet verified by a planner' (RFC-0006)",
    )


class UncheckedItem1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    constraint_id: str = Field(
        ..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    message: str = Field(..., min_length=1)
    needs: list[Need] = Field(
        ..., description='Site inputs the rules wait for', min_length=1
    )
    rule_count: int | None = Field(None, ge=1)
    kind: ConstraintKind | None = None
    source: ConstraintSource | None = None
    code_ref: CodeRef | None = None
    review_status: ReviewStatus | None = None


class ConstraintReport(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    passed: bool
    violations: list[Violation]
    unchecked: list[UncheckedItem1] | None = Field(
        None,
        description="Rules that could not be checked because a site input they need is missing (e.g. DCPR Table A needs the site's zone). Never counted as broken and never silent (RFC-0015, UPS 1.7.0): passed says nothing about them, clients show them as 'not checked'",
    )
    baseline: BaselineReport | None = None


class Reanalysis(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    form_vector_id: str | None = Field(
        None, description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    feel_vector_id: str | None = Field(
        None, description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )


class Previews(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    as_designed: PreviewMetrics
    max_height: MassingPreview
    max_footprint: MassingPreview


class Code(StrEnum):
    UNSUPPORTED_SCHEMA_VERSION = 'UNSUPPORTED_SCHEMA_VERSION'
    VALIDATION_FAILED = 'VALIDATION_FAILED'
    NOT_FOUND = 'NOT_FOUND'
    FORBIDDEN = 'FORBIDDEN'
    UNAUTHENTICATED = 'UNAUTHENTICATED'
    CONFLICT = 'CONFLICT'
    INTENT_NOT_CONFIRMED = 'INTENT_NOT_CONFIRMED'
    SITE_OUT_OF_RANGE = 'SITE_OUT_OF_RANGE'
    BOUNDARY_UNREADABLE = 'BOUNDARY_UNREADABLE'
    CONSTRAINT_VIOLATION = 'CONSTRAINT_VIOLATION'
    GENERATION_FAILED = 'GENERATION_FAILED'
    TIMEOUT = 'TIMEOUT'
    UPSTREAM_UNAVAILABLE = 'UPSTREAM_UNAVAILABLE'
    INTERNAL = 'INTERNAL'


class Problem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    code: Code
    message: str = Field(
        ..., description='Plain language: what happened and what to do', min_length=1
    )
    detail: str | None = None
    retryable: bool


class Format(Enum):
    field_3dm = '3dm'
    ifc = 'ifc'
    dxf = 'dxf'
    gltf = 'gltf'
    obj = 'obj'
    geojson = 'geojson'
    pdf_book = 'pdf_book'
    xlsx = 'xlsx'


class File(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    format: Format
    uri: str = Field(..., min_length=1)
    size_bytes: int = Field(..., ge=0)
    checksum: str = Field(..., pattern='^sha256:[0-9a-f]{64}$')


class Status5(Enum):
    queued = 'queued'
    building = 'building'
    ready = 'ready'
    failed = 'failed'


class ExportBundle(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    variant_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    formats: list[Format] = Field(..., min_length=1)
    files: list[File]
    attributions: list[str]
    simplifications: list[str]
    compliant: bool = Field(
        ...,
        description='True only when the source variant passed all hard constraints (and, in Explore mode, is also within its statutory baseline)',
    )
    violation_label: str | None = None
    status: Status5
    provisional_data: Literal[True] | None = Field(
        None,
        description='Present (true) only when local data used is not yet professionally checked (RFC-0002)',
    )
    data_notice: str | None = Field(
        None,
        description='Plain notice carried in the bundle and every file',
        min_length=1,
    )
    mode: DesignMode | None = Field(
        None,
        description='RFC-0018: the mode the source variant was made in (absent = comply)',
    )
    baseline_note: str | None = Field(
        None,
        description="RFC-0018, Explore: the design against the statutory baseline in plain words, e.g. 'Explore mode: not held to DCPR 2034; exceeds it on 3 rules (FSI 3.1, DCPR allows 2.4 here, +29%)'. Carried in every file",
        min_length=1,
    )


class HeadlineMetric1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    analysis_id: str
    label: str
    value: float
    unit: str
    estimated: bool


class Scores1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    enclosure: float = Field(..., ge=0.0, le=1.0)
    complexity: float = Field(..., ge=0.0, le=1.0)
    legibility: float = Field(..., ge=0.0, le=1.0)
    human_scale: float = Field(..., ge=0.0, le=1.0)
    transparency: float = Field(..., ge=0.0, le=1.0)
    imageability: float = Field(..., ge=0.0, le=1.0)
    safety: float = Field(..., ge=0.0, le=1.0)
    liveliness: float = Field(..., ge=0.0, le=1.0)


class Rhythm(StrEnum):
    regular = 'regular'
    syncopated = 'syncopated'
    varied = 'varied'


class Facade2(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    wwr_by_level: list[UnitScore] | None = None
    bay_width: float | None = Field(None, ge=0.0)
    rhythm: Rhythm | None = None
    materials: list[str] | None = None
    ground_floor_activity: float | None = Field(None, ge=0.0, le=1.0)


class Feature(RootModel[float]):
    root: float = Field(..., ge=0.0, le=1.0)


class HeadlineMetric(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    analysis_id: str = Field(..., min_length=1)
    label: str = Field(..., min_length=1)
    value: float
    unit: str
    estimated: bool
    confidence: float | None = Field(None, ge=0.0, le=1.0)


class PrecedentHeadline(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    metrics: list[HeadlineMetric] = Field(..., max_length=4)
    analysis_versions: dict[
        constr(
            pattern=r'^(form|env|spatial|access|socio|perception)\.[a-z0-9_]+(\.[a-z0-9_]+)*$'
        ),
        SemVer,
    ] = Field(
        ...,
        description='Analysis id -> version actually run (RFC-0005), e.g. {"form.network.orientation_entropy": "0.2.0"}',
    )
    indexed_at: AwareDatetime | None = None


class SearchModality(Enum):
    text = 'text'
    feel = 'feel'
    form = 'form'


class MatchComponents(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    text: float | None = Field(None, ge=0.0, le=1.0)
    feel: float | None = Field(None, ge=0.0, le=1.0)
    form: float | None = Field(None, ge=0.0, le=1.0)


class MatchVectorOrigins(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    form: VectorOrigin
    feel: VectorOrigin


class IncludeEnum(Enum):
    metrics = 'metrics'


class BlendForm(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    features: list[UnitScore] = Field(..., min_length=1)
    feature_index_version: str = Field(..., pattern='^\\d+\\.\\d+\\.\\d+$')
    estimated_mask: list[bool] | None = None


class BlendFeel(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    scores: FeelScores


class BlendVectorOrigins(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    form: list[VectorOrigin] | None = None
    feel: list[VectorOrigin] | None = None


class ContextStreet(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    geometry: LineString
    class_: Class = Field(..., alias='class')
    width_m: float = Field(
        ..., description='Right-of-way width in metres', gt=0.0, le=200.0
    )
    width_estimated: bool | None = True
    name: str | None = Field(None, max_length=200)
    source: str = Field(..., pattern='^[a-z0-9_.:-]{1,64}$')
    version_id: str | None = Field(
        None,
        description='A merged library version (ULID) or provisional:<collection ULID>',
        pattern='^([0-9A-HJKMNP-TV-Z]{26}|provisional:[0-9A-HJKMNP-TV-Z]{26})$',
    )


class Kind6(Enum):
    water = 'water'
    rail = 'rail'
    protected_tree = 'protected_tree'
    park = 'park'


class ContextFeature(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    kind: Kind6
    geometry: Point | LineString | Polygon | MultiPolygon
    name: str | None = Field(None, max_length=200)
    source: str = Field(..., pattern='^[a-z0-9_.:-]{1,64}$')
    version_id: str | None = Field(
        None,
        description='A merged library version (ULID) or provisional:<collection ULID>',
        pattern='^([0-9A-HJKMNP-TV-Z]{26}|provisional:[0-9A-HJKMNP-TV-Z]{26})$',
    )


class Status6(Enum):
    collecting = 'collecting'
    provisional = 'provisional'
    verified = 'verified'
    returned_to_review = 'returned_to_review'
    unavailable = 'unavailable'


class Status7(Enum):
    collecting = 'collecting'
    provisional = 'provisional'
    verified = 'verified'
    returned_to_review = 'returned_to_review'
    missing = 'missing'


class Layer(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    layer: str = Field(..., min_length=1)
    status: Status7
    version_id: str | None = Field(
        None,
        description='A merged library version (ULID) or provisional:<collection ULID>',
        pattern='^([0-9A-HJKMNP-TV-Z]{26}|provisional:[0-9A-HJKMNP-TV-Z]{26})$',
    )


class LocalData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    status: Status6
    layers: list[Layer]
    cells: list[DataVersion] | None = None
    collection_id: str | None = Field(
        None, description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    notice: str | None = Field(None, min_length=1)


class ProgramMix(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    residential: float | None = Field(None, ge=0.0, le=1.0)
    commercial: float | None = Field(None, ge=0.0, le=1.0)
    civic: float | None = Field(None, ge=0.0, le=1.0)
    mixed: float | None = Field(None, ge=0.0, le=1.0)


class UserLimits(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    fsi_max: float | None = Field(None, gt=0.0)
    height_max_m: float | None = Field(None, gt=0.0)
    setback_front_m: float | None = Field(None, ge=0.0)
    setback_side_m: float | None = Field(None, ge=0.0)
    setback_rear_m: float | None = Field(None, ge=0.0)
    ground_coverage_max: float | None = Field(None, ge=0.0, le=1.0)
    parking_min_per_100m2: float | None = Field(None, ge=0.0)
    program_mix: ProgramMix | None = None


class Kind7(Enum):
    fsi_max = 'fsi_max'
    coverage_max = 'coverage_max'
    height_max = 'height_max'
    setback_front = 'setback_front'
    setback_side = 'setback_side'
    setback_rear = 'setback_rear'
    road_width_min = 'road_width_min'
    parking_min = 'parking_min'
    use_restriction = 'use_restriction'
    open_space_min = 'open_space_min'


class Unit69(Enum):
    ratio = 'ratio'
    share = 'share'
    m = 'm'
    spaces_per_100m2 = 'spaces_per_100m2'
    none = 'none'


class Scope(Enum):
    site = 'site'
    zone = 'zone'
    road_class = 'road_class'
    use = 'use'


class RoadClass(Enum):
    arterial = 'arterial'
    collector = 'collector'
    local = 'local'
    lane = 'lane'
    pedestrian = 'pedestrian'


class AppliesTo(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    scope: Scope
    geometry: Point | LineString | Polygon | MultiPolygon | None = None
    road_class: RoadClass | None = None
    use: str | None = None


class Format2(Enum):
    dxf = 'dxf'
    dwg = 'dwg'
    field_3dm = '3dm'
    kml = 'kml'
    geojson = 'geojson'
    map_pick = 'map_pick'


class SourceFile(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    format: Format2
    uri: str
    checksum: str = Field(..., pattern='^sha256:[0-9a-f]{64}$')


class Type2(Enum):
    snapped_vertices = 'snapped_vertices'
    closed_ring = 'closed_ring'
    made_valid = 'made_valid'
    merged_parts = 'merged_parts'
    unit_converted = 'unit_converted'
    reprojected = 'reprojected'
    georeferenced_by_user = 'georeferenced_by_user'


class Repair(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    type: Type2
    description: str = Field(..., min_length=1)


class AdjacentRoad(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    geometry: LineString
    width_m: float = Field(..., gt=0.0)
    width_estimated: bool | None = None
    class_: Class = Field(..., alias='class')
    name: str | None = None


class Neighbour(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    footprint: Polygon
    height_m: float | None = Field(None, ge=0.0)
    height_estimated: bool | None = None


class Context(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    adjacent_roads: list[AdjacentRoad]
    access_points: list[Point]
    neighbours: list[Neighbour] | None = None
    trees: list[Point] | None = None
    easements: list[Point | LineString | Polygon | MultiPolygon] | None = None
    streets: list[ContextStreet] | None = Field(
        None,
        description='Surrounding street centrelines outside the site, within the 300 m context band (RFC-0012, UPS 1.4.0). The kernel continues the ones that reach the boundary into the site. Absent or empty = no context streets known',
        max_length=2000,
    )
    features: list[ContextFeature] | None = Field(
        None,
        description='Key context features the network must respect: water, rail, protected trees (RFC-0012, UPS 1.4.0)',
        max_length=500,
    )


class Id1(Enum):
    dcpr = 'dcpr'
    udcpr = 'udcpr'
    gdcr = 'gdcr'
    generic = 'generic'


class Source1(Enum):
    data = 'data'
    brief = 'brief'
    user = 'user'


class Shares1(RootModel[float]):
    root: float = Field(..., ge=0.0, le=1.0)


class Dataset1(RootModel[str]):
    root: str = Field(..., pattern='^[A-Za-z0-9_.:-]{1,128}$')


class ZoneBasis(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    source: Source1
    note: str = Field(..., min_length=1)
    shares: dict[str, Shares1] | None = Field(
        None,
        description='Zone -> share of the mapped land use in the context band (data)',
    )
    datasets: list[Dataset1] | None = Field(
        None, description='Data Hub sources / versions the shares were read from'
    )


class CodePack(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: Id1
    version: str
    zone: str | None = None
    inputs: dict[str, Any] | None = None
    zone_basis: ZoneBasis | None = Field(
        None,
        description="Where the zone came from (RFC-0015, UPS 1.7.0): data = the surrounding land use in the context band (Data Hub), brief = the brief's uses where no land-use data is known, user = the designer chose it. Absent = no zone",
    )


class BuildableEnvelope(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    footprint: MultiPolygon
    height_cap_m: float = Field(..., gt=0.0)


class Status8(Enum):
    uploaded = 'uploaded'
    repaired = 'repaired'
    awaiting_confirmation = 'awaiting_confirmation'
    confirmed = 'confirmed'
    constrained = 'constrained'


class Analysis(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(
        ...,
        pattern='^(form|env|spatial|access|socio|perception)\\.[a-z0-9_]+(\\.[a-z0-9_]+)*$',
    )
    version: str = Field(..., pattern='^\\d+\\.\\d+\\.\\d+$')
    category: Category
    title: str | None = None
    inputs: list[str] = Field(..., min_length=1)
    output_kind: OutputKind
    unit: str
    normalisation: Normalisation | None = None
    cost_class: CostClass


class MetricValue1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    subject_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    analysis_id: str
    analysis_version: str = Field(..., pattern='^\\d+\\.\\d+\\.\\d+$')
    scalar: float
    distribution: Distribution | None = None
    raster_uri: str | None = None
    estimated: bool
    confidence: float | None = Field(None, ge=0.0, le=1.0)


class MetricValue2(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    subject_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    analysis_id: str
    analysis_version: str = Field(..., pattern='^\\d+\\.\\d+\\.\\d+$')
    scalar: float | None = None
    distribution: Distribution1
    raster_uri: str | None = None
    estimated: bool
    confidence: float | None = Field(None, ge=0.0, le=1.0)


class MetricValue3(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    subject_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    analysis_id: str
    analysis_version: str = Field(..., pattern='^\\d+\\.\\d+\\.\\d+$')
    scalar: float | None = None
    distribution: Distribution2 | None = None
    raster_uri: str
    estimated: bool
    confidence: float | None = Field(None, ge=0.0, le=1.0)


class ReferenceImage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    uri: str = Field(
        ...,
        description='Object-store URI, never a local file path (RFC-0005): s3://<bucket>/<key> (object store, MinIO in dev), store://<key> (dev object store, key relative to the storage root) or seed://<path> (curated seed library, no stored bytes)',
        max_length=1024,
        pattern='^(s3|store|seed)://[A-Za-z0-9][A-Za-z0-9._-]*(/[^\\s]*)?$',
    )
    caption: str | None = Field(None, max_length=500, min_length=1)
    licence: str | None = Field(None, min_length=1)


class BriefSignals(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    style_keywords: list[StyleKeyword] | None = Field(
        None,
        description='Character words, free text (not a closed vocabulary), e.g. medieval, grid',
    )
    precedent_places: list[PrecedentPlace] | None = Field(
        None, description='Named cities or districts to emulate'
    )
    car_access: CarAccess | None = None
    through_traffic: bool | None = Field(
        None, description='The brief asks to carry car traffic'
    )
    pedestrian_priority: bool | None = None
    cycling: bool | None = None
    transit: bool | None = None
    density: SignalLevel | None = None
    height: SignalLevel | None = None
    storeys_max: int | None = Field(None, ge=1, le=100)
    height_max_m: float | None = Field(
        None,
        description="RFC-0020 (UPS 1.11.0): a maximum building height the brief states in metres ('max height 200 m'); storeys_max stays for heights stated in storeys",
        ge=3.0,
        le=1000.0,
    )
    fsi_target: float | None = Field(None, gt=0.0, le=10.0)
    open_space_share: float | None = Field(None, ge=0.0, le=1.0)
    green: bool | None = None
    modern_twist: bool | None = None
    uses: list[SignalUse] | None = None
    attractors: list[SignalAttractor] | None = None
    arcades: bool | None = None
    courtyards: bool | None = None
    language: str | None = Field(None, pattern='^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$')
    notes: list[Note] | None = Field(
        None,
        description='Assumptions or ambiguities in plain language (free text: omitted from restricted readings)',
    )
    quantities: list[BriefQuantity] | None = Field(
        None,
        description='RFC-0018: explicit amounts the brief states that fix how much is built (population, homes, densities, built-up area, revenue). Converted to FSI with data-derived factors; FSI itself stays fsi_target',
    )
    feel: list[FeelDimension] | None = Field(
        None,
        description='RFC-0018: qualitative words (cozy, luxurious, lively ...) read as the measurable dimensions they imply and the direction of each. The reader says only WHICH dimension moves and which way; the numbers come from the measured library',
    )


class BriefReading(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    brief_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    signals: BriefSignals
    reader: str = Field(
        ...,
        description='Reader chain, model first, e.g. gemini:gemini-flash-latest+rules:brief-reader-v1 (claude-code:<model> = the local Claude Code CLI reader, RFC-0011); rules only when the model was unavailable. Equals version_stamp.intent_model of the intent built from it',
        pattern='^((gemini|claude-code|local):[A-Za-z0-9._-]+\\+)?rules:[a-z0-9-]+$',
    )
    filled_by_rules: list[FilledByRule] | None = Field(
        None,
        description='BriefSignals fields the model left empty and the rule reader filled',
    )
    read_at: AwareDatetime | None = None
    confidentiality: Confidentiality | None = 'standard'


class Brief(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    project_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    text: str = Field(
        ...,
        description="The designer's words. The ONLY brief field that may be sent to the external brief reader (constitution VIII).",
        max_length=20000,
        min_length=1,
    )
    language: str = Field(..., pattern='^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$')
    reference_sample_ids: list[Id] | None = Field(None, max_length=20)
    user_limits: UserLimits | None = None
    created_at: AwareDatetime | None = None
    confidentiality: Confidentiality | None = 'standard'
    reference_images: list[ReferenceImage] | None = Field(
        [],
        description='RESERVED (RFC-0003): reference images named in data-model.md. Not produced yet; producers omit it or send [].',
        max_length=20,
        validate_default=True,
    )
    reading: BriefReading | None = None


class LayerManifest(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    format: str = Field(..., pattern='^pingala-layers/[0-9]+\\.[0-9]+$')
    uri: str = Field(
        ...,
        description='Object-store URI, never a local file path (RFC-0005): s3://<bucket>/<key> (object store, MinIO in dev), store://<key> (dev object store, key relative to the storage root) or seed://<path> (curated seed library, no stored bytes)',
        max_length=1024,
        pattern='^(s3|store|seed)://[A-Za-z0-9][A-Za-z0-9._-]*(/[^\\s]*)?$',
    )
    checksum: str = Field(..., pattern='^sha256:[0-9a-f]{64}$')
    crs: str = Field(..., pattern='^EPSG:\\d+$')
    pipeline_version: str | None = Field(None, pattern='^\\d+\\.\\d+\\.\\d+$')
    counts: LayerCounts | None = None
    dataset_ids: list[Id] | None = Field(
        None,
        description='DatasetRecord ids (in CitySample.datasets) the bundle was built from',
    )


class Coverage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    height_pct: float = Field(..., ge=0.0, le=1.0)
    imagery_pct: float = Field(..., ge=0.0, le=1.0)
    pricing_available: bool
    heights_estimated_flagged: bool = Field(
        ...,
        description='True when all missing heights are modelled and flagged estimated',
    )


class CodeRef1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    pack: Pack
    clause: str = Field(..., min_length=1)
    rule_id: str | None = Field(
        None,
        description='Code-pack rule id, e.g. dcpr.19.table6.min_road_width',
        pattern='^[a-z]+\\.[0-9a-z_.()-]+$',
    )


class DataRef(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    level: Level
    statistic: Statistic
    quantile: float | None = Field(None, ge=0.0, le=1.0)
    n: int = Field(..., ge=0)
    median: float | None = None
    q25: float | None = None
    q75: float | None = None
    measured_share: float | None = Field(None, ge=0.0, le=1.0)
    datasets: list[Dataset] = Field(..., min_length=1)
    weighting: EvidenceWeighting | None = None


class VersionStamp(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    schema_: str = Field(..., alias='schema', pattern='^\\d+\\.\\d+\\.\\d+$')
    kernel: str | None = Field(None, pattern='^\\d+\\.\\d+\\.\\d+$')
    analysis_catalogue: str | None = Field(
        None,
        description='DEPRECATED (RFC-0005): superseded by analysis_versions; removed in UPS 2.0. Producers keep writing it until then.',
        pattern='^\\d+\\.\\d+\\.\\d+$',
    )
    perception_model: str | None = None
    intent_model: str | None = None
    codepack: str | None = None
    data_versions: list[DataVersion] | None = Field(
        None, description='Local data versions the object was made with (RFC-0002)'
    )
    analysis_versions: (
        dict[
            constr(
                pattern=r'^(form|env|spatial|access|socio|perception)\.[a-z0-9_]+(\.[a-z0-9_]+)*$'
            ),
            SemVer,
        ]
        | None
    ) = Field(
        None,
        description='Analysis id -> version actually run (RFC-0005), e.g. {"form.network.orientation_entropy": "0.2.0"}',
    )
    kernel_options: KernelOptions | None = None


class DatasetRecord(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    source_id: str = Field(..., min_length=1)
    kind: Kind2
    access_mode: AccessMode
    licence: str = Field(..., min_length=1)
    terms_url: AnyUrl
    attribution: str
    acquired_at: AwareDatetime
    checksum: str = Field(..., pattern='^sha256:[0-9a-f]{64}$')
    storage_uri: str = Field(
        ...,
        description='Object-store URI, never a local file path (RFC-0005): s3://<bucket>/<key> (object store, MinIO in dev), store://<key> (dev object store, key relative to the storage root) or seed://<path> (curated seed library, no stored bytes)',
        max_length=1024,
        pattern='^(s3|store|seed)://[A-Za-z0-9][A-Za-z0-9._-]*(/[^\\s]*)?$',
    )
    derived_only: bool
    source_version: str | None = Field(
        None,
        description='Source release, query and snapshot (RFC-0005), e.g. osm@0.1.0/osm-overpass-q1/osm_base=2026-09-17T10:03:12Z',
        max_length=200,
        min_length=1,
    )


class ChainItem(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    tier: DensityTier
    key: str = Field(..., pattern='^[a-z0-9_]{1,48}$')
    status: Status1 = Field(
        ...,
        description="used = set the target; cross_check = a lower tier's answer, shown for comparison; no_data = a factor with no data (not considered; ask names what the designer could tell us); baseline = the code's value in Explore (reported, not applied); cap = the code's value in Comply",
    )
    value: float | None = None
    unit: str | None = Field(None, max_length=24)
    note: str = Field(..., min_length=1)
    ask: str | None = Field(
        None,
        description='A quiet question for Review when the step has no data',
        min_length=1,
    )
    data_ref: DataRef | None = None


class DensityBasis(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    tier: DensityTier
    chain: list[ChainItem] = Field(..., min_length=1)


class FeelVector(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    subject_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    scores: Scores1
    facade: Facade2 | None = None
    description: str = Field(..., min_length=1)
    embedding: list[float] | None = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    version_stamp: VersionStamp
    origin: VectorOrigin | None = Field(
        None,
        description='synthetic-seed feel is a placeholder; the knowledge service caps its confidence at 0.3 (RFC-0005, enforced in code, not here)',
    )


class FormVector(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    subject_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    features: list[Feature] = Field(..., min_length=1)
    feature_index_version: str = Field(..., pattern='^\\d+\\.\\d+\\.\\d+$')
    estimated_mask: list[bool] | None = None
    version_stamp: VersionStamp
    origin: VectorOrigin | None = None


class PrecedentMatch(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    sample_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    name: str = Field(..., min_length=1)
    similarity: float = Field(..., ge=0.0, le=1.0)
    key: str | None = Field(None, pattern='^[a-z0-9]+(-[a-z0-9]+)*$')
    region: str | None = Field(
        None,
        description='CitySample.region (a shared Region enum is on the UPS 2.0 cleanup list)',
        min_length=1,
    )
    climate_zone: str | None = Field(None, pattern='^[A-E][a-zA-Z]{0,2}$')
    components: MatchComponents | None = None
    vector_origins: MatchVectorOrigins | None = None
    headline: PrecedentHeadline
    metrics: list[MetricValue1 | MetricValue2 | MetricValue3] | None = Field(
        None,
        description='Full metric set; present only when the request asked for include: ["metrics"]',
    )


class PrecedentSearchResult(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    modalities: list[SearchModality] = Field(..., min_length=1)
    include: list[IncludeEnum] | None = None
    matches: list[PrecedentMatch] = Field(..., max_length=100)
    searched_at: AwareDatetime | None = None


class CitySample(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    name: str = Field(..., min_length=1)
    city: str = Field(..., min_length=1)
    country: str = Field(..., pattern='^[A-Z]{2}$')
    region: Region
    climate_zone: str = Field(
        ..., description='Köppen code', pattern='^[A-E][a-zA-Z]{0,2}$'
    )
    era_tags: list[str] | None = None
    style_tags: list[str] | None = None
    tile: Polygon
    local_crs: str | None = Field(None, pattern='^EPSG:\\d+$')
    area_ha: float = Field(..., gt=0.0)
    datasets: list[DatasetRecord] = Field(..., min_length=1)
    coverage: Coverage
    status: Status
    layers: LayerManifest | None = None


class Provenance(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    source: Source
    precedent_refs: list[PrecedentRef] | None = None
    code_ref: CodeRef1 | None = Field(
        None,
        description='Same shape as CodeRef (RFC-0006); becomes $ref CodeRef in UPS 2.0',
    )
    user_ref: UserRef | None = None
    note: str | None = None
    data_ref: DataRef | None = None


class ParamNumber(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    value: float
    min: float | None = None
    max: float | None = None
    unit: Unit
    provenance: Provenance
    locked: bool | None = False


class ParamEnum(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    value: str
    provenance: Provenance
    locked: bool | None = False


class Density(ParamEnum):
    value: Value


class Height(ParamEnum):
    value: Value1


class StreetCharacter(ParamEnum):
    value: Value2


class Headline(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    density: Density
    height: Height
    street_character: StreetCharacter


class HierarchyLevels(ParamNumber):
    value: float = Field(..., ge=1.0, le=5.0)
    unit: Literal['count']


class Arterial(ParamNumber):
    value: float = Field(..., ge=3.0, le=60.0)
    unit: Literal['m']


class Collector(ParamNumber):
    value: float = Field(..., ge=3.0, le=60.0)
    unit: Literal['m']


class Local(ParamNumber):
    value: float = Field(..., ge=3.0, le=60.0)
    unit: Literal['m']


class Lane(ParamNumber):
    value: float = Field(..., ge=3.0, le=60.0)
    unit: Literal['m']


class Pedestrian(ParamNumber):
    value: float = Field(..., ge=3.0, le=60.0)
    unit: Literal['m']


class RowWidthByLevel(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    arterial: Arterial | None = None
    collector: Collector | None = None
    local: Local | None = None
    lane: Lane | None = None
    pedestrian: Pedestrian | None = None


class Arterial1(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Collector1(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Local1(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Lane1(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Pedestrian1(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class CarriagewaySplit(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    arterial: Arterial1 | None = None
    collector: Collector1 | None = None
    local: Local1 | None = None
    lane: Lane1 | None = None
    pedestrian: Pedestrian1 | None = None


class IntersectionSpacing(ParamNumber):
    value: float = Field(..., ge=20.0, le=400.0)
    unit: Literal['m']


class BlockPerimeterMax(ParamNumber):
    value: float = Field(..., ge=80.0, le=1600.0)
    unit: Literal['m']


class ConnectivityIndex(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Organicness(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class DeadEndRatio(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Superblock(ParamNumber):
    value: float = Field(..., ge=0.0, le=5.0)
    unit: Literal['count']


class Network(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    hierarchy_levels: HierarchyLevels
    row_width_by_level: RowWidthByLevel
    carriageway_split: CarriagewaySplit
    intersection_spacing: IntersectionSpacing
    block_perimeter_max: BlockPerimeterMax
    connectivity_index: ConnectivityIndex
    organicness: Organicness
    dead_end_ratio: DeadEndRatio
    superblock: Superblock | None = Field(
        None,
        description="RFC-0020 (UPS 1.11.0). Superblocks: the street grid is grouped into superblocks of this many blocks per side (3 = Barcelona's superilla, 3 x 3 blocks) whose interior streets are calmed (pedestrian priority, no through traffic); the perimeter streets carry the traffic. 0 or absent = no superblocks",
    )


class CarAccessLevel(ParamEnum):
    value: Value3


class OneWayRatio(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class PedestrianOnlyShare(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class CycleNetwork(ParamEnum):
    value: Value4


class TransitStops(ParamNumber):
    value: float = Field(..., ge=0.0)
    unit: Literal['count']


class RatioPer100m2(ParamNumber):
    value: float = Field(..., ge=0.0, le=10.0)
    unit: Literal['spaces_per_100m2']


class OnStreet(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Podium(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Basement(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class TypeMix(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    on_street: OnStreet
    podium: Podium
    basement: Basement


class Parking(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    ratio_per_100m2: RatioPer100m2
    type_mix: TypeMix


class Mobility(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    car_access_level: CarAccessLevel
    one_way_ratio: OneWayRatio
    pedestrian_only_share: PedestrianOnlyShare
    cycle_network: CycleNetwork
    transit_stops: TransitStops
    parking: Parking


class SizeMin(ParamNumber):
    value: float = Field(..., ge=200.0, le=40000.0)
    unit: Literal['m2']


class SizeMax(ParamNumber):
    value: float = Field(..., ge=200.0, le=40000.0)
    unit: Literal['m2']


class ShapeIrregularity(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class ParcelFrontage(ParamNumber):
    value: float = Field(..., ge=4.0, le=200.0)
    unit: Literal['m']


class ParcelDepth(ParamNumber):
    value: float = Field(..., ge=4.0, le=200.0)
    unit: Literal['m']


class Grain(ParamEnum):
    value: Value5


class CourtyardPresence(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Typology(ParamEnum):
    value: Value6


class TypologyMix(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    weights: list[Weight] = Field(..., max_length=10, min_length=1)
    provenance: Provenance
    locked: bool | None = False


class CornerChamferM(ParamNumber):
    value: float = Field(..., ge=0.0, le=40.0)
    unit: Literal['m']


class Blocks(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    size_min: SizeMin
    size_max: SizeMax
    shape_irregularity: ShapeIrregularity
    parcel_frontage: ParcelFrontage
    parcel_depth: ParcelDepth
    grain: Grain
    courtyard_presence: CourtyardPresence
    typology: Typology | None = Field(
        None,
        description="RFC-0021 (UPS 1.12.0). The building type the design reproduces, read off the blocks of the place the brief names (the typology dataset's per-block labels; 'like the Eixample' -> closed perimeter blocks), or set by a chat edit. 'auto' and absent both leave the kernel to choose per block from the measured form; 'mixed' asks for several types. The kernel treats a type stated here the way it treats one the brief names: it is not silently replaced",
    )
    typology_mix: TypologyMix | None = Field(
        None,
        description='RFC-0013 (UPS 1.5.0). A weighted mix of block typologies (shares of the buildable block area, normalised by the kernel); wins over typology auto / mixed',
    )
    corner_chamfer_m: CornerChamferM | None = Field(
        None,
        description="RFC-0020 (UPS 1.11.0). Chamfered (cut) block corners: the length of the 45-degree cut at each street corner of a block (Barcelona's Eixample about 20 m, Paris's pan coupe about 5 m), measured on the named place's buildings; 0 or absent = square corners",
    )


class FsiTarget(ParamNumber):
    value: float = Field(..., ge=0.1, le=10.0)
    unit: Literal['ratio']


class GroundCoverage(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class HeightMin(ParamNumber):
    value: float = Field(..., ge=3.0, le=300.0)
    unit: Literal['m']


class HeightMax(ParamNumber):
    value: float = Field(..., ge=3.0, le=300.0)
    unit: Literal['m']


class HeightMean(ParamNumber):
    value: float = Field(..., ge=3.0, le=300.0)
    unit: Literal['m']


class HeightVariance(ParamNumber):
    value: float = Field(..., ge=0.0, le=300.0)
    unit: Literal['m']


class HeightFieldType(ParamEnum):
    value: Value7


class BuildingDepth(ParamNumber):
    value: float = Field(..., ge=6.0, le=40.0)
    unit: Literal['m']


class PlotAmalgamation(ParamEnum):
    value: AutoOff


class Podium1(ParamEnum):
    value: AutoOff


class Massing(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    fsi_target: FsiTarget
    ground_coverage: GroundCoverage
    height_min: HeightMin
    height_max: HeightMax
    height_mean: HeightMean
    height_variance: HeightVariance
    height_field_type: HeightFieldType
    stepback_rules: list[StepbackRule] | None = None
    building_depth: BuildingDepth
    plot_amalgamation: PlotAmalgamation | None = Field(
        None,
        description='RFC-0007. auto (default when absent) = the kernel joins plots wherever the code pack then permits more floor area; off = every plot is massed on its own',
    )
    podium: Podium1 | None = Field(
        None,
        description='RFC-0007. auto (default when absent) = the kernel may put a tower on a parking podium where the pack permits it and FSI floor area is kept; off = no podiums',
    )
    fsi_basis: DensityBasis | None = None


class InfluenceRadius(ParamNumber):
    value: float = Field(..., ge=20.0, le=1000.0)
    unit: Literal['m']


class Attractor(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    type: Type
    location_rule: LocationRule
    position: Point | None = None
    influence_radius: InfluenceRadius
    falloff_curve: FalloffCurve
    provenance: Provenance
    locked: bool | None = False


class WallContinuity(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class BuildToLine(ParamNumber):
    value: float = Field(..., ge=0.0, le=30.0)
    unit: Literal['m']


class Setback(ParamNumber):
    value: float = Field(..., ge=0.0, le=30.0)
    unit: Literal['m']


class HwRatio(ParamNumber):
    value: float = Field(..., ge=0.1, le=5.0)
    unit: Literal['ratio']


class Arcade(ParamEnum):
    value: Value8


class ActiveFrontageShare(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class StreetEdge(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    wall_continuity: WallContinuity
    build_to_line: BuildToLine
    setback: Setback
    hw_ratio: HwRatio
    arcade: Arcade
    active_frontage_share: ActiveFrontageShare


class WwrGround(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class WwrMiddle(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class WwrTop(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class BayWidth(ParamNumber):
    value: float = Field(..., ge=2.0, le=15.0)
    unit: Literal['m']


class VerticalRhythm(ParamEnum):
    value: Value9


class BaseFloors(ParamNumber):
    value: float = Field(..., ge=0.0, le=10.0)
    unit: Literal['floors']


class TopFloors(ParamNumber):
    value: float = Field(..., ge=0.0, le=10.0)
    unit: Literal['floors']


class RoofForm(ParamEnum):
    value: Value10


class Facade(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    wwr_ground: WwrGround
    wwr_middle: WwrMiddle
    wwr_top: WwrTop
    bay_width: BayWidth
    vertical_rhythm: VerticalRhythm
    base_floors: BaseFloors
    top_floors: TopFloors
    roof_form: RoofForm
    material_palette: list[str] | None = None


class Ratio(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class TreeCoverTarget(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class NmtNetwork(ParamEnum):
    value: Value11


class CatchmentM(ParamNumber):
    value: float = Field(..., ge=50.0, le=2000.0)
    unit: Literal['m']


class OpenSpace(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    ratio: Ratio
    hierarchy: list[HierarchyEnum] | None = None
    tree_cover_target: TreeCoverTarget
    nmt_network: NmtNetwork
    catchment_m: CatchmentM | None = Field(
        None,
        description="Walking catchment of a public open space (RFC-0016, UPS 1.8.0): the kernel places parks and squares so every home is within this straight-line distance of one where the open-space budget allows. From the methods dataset's catchment / facility-location records. Absent = 250 m",
    )


class Enclosure(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['score']


class Complexity(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['score']


class Legibility(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['score']


class HumanScale(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['score']


class Transparency(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['score']


class Liveliness(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['score']


class FeelTargets(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    enclosure: Enclosure
    complexity: Complexity
    legibility: Legibility
    human_scale: HumanScale
    transparency: Transparency
    liveliness: Liveliness


class Residential(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Commercial(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Civic(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Shares(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    residential: Residential = Field(..., description='Homes only')
    commercial: Commercial | None = Field(
        None, description='Whole commercial buildings (offices, retail, hotels)'
    )
    civic: Civic | None = Field(
        None, description='Civic buildings (schools, clinics, community, worship)'
    )


class ActiveFrontage(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    arterial: Arterial1 | None = Field(
        None, description='Active share on arterial frontage'
    )
    collector: Collector1 | None = Field(
        None, description='Active share on collector frontage'
    )
    local: Local1 | None = Field(None, description='Active share on local frontage')
    lane: Lane1 | None = Field(None, description='Active share on lane frontage')
    pedestrian: Pedestrian1 | None = Field(
        None, description='Active share on pedestrian frontage'
    )


class CornerActive(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Uses(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    shares: Shares = Field(
        ...,
        description='Floor-area share per whole-building use (residential takes what the others leave). Active ground floors (shops and services under homes, use mixed) are set by street_edge.active_frontage_share and placed by active_frontage / corner_active',
    )
    active_frontage: ActiveFrontage | None = Field(
        None,
        description='Share of buildings fronting each street class with an active (commercial or mixed) ground floor in comparable places; ranks where active ground floors go',
    )
    corner_active: CornerActive | None = Field(
        None,
        description='Share of corner plots (near a junction) with an active ground floor',
    )


class DesignIntent(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    project_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    brief_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    site_context_id: str = Field(
        ..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    parent_intent_id: str | None = Field(
        None, description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    diff: list[DiffItem] | None = None
    change_summary: str | None = None
    affected_stages: list[AffectedStage] | None = None
    status: Status2
    summary: str = Field(..., min_length=1)
    headline: Headline
    precedents: list[Precedent]
    network: Network
    mobility: Mobility
    blocks: Blocks
    massing: Massing
    attractors: list[Attractor]
    street_edge: StreetEdge
    facade: Facade
    open_space: OpenSpace
    feel_targets: FeelTargets
    conflicts: list[Conflict]
    locks: list[Lock] | None = None
    assumptions: list[str]
    version_stamp: VersionStamp
    brief_reading: BriefReading | None = None
    uses: Uses | None = Field(
        None,
        description="Use per building (RFC-0016, UPS 1.8.0): how much floor area each use gets and where active (commercial / mixed) ground floors go. Shares come from the brief's uses and the measured land use and POIs of comparable places (use statistics); absent = the kernel's street-class rule (mixed on arterials and collectors, kernel <= 0.6)",
    )
    mode: DesignMode | None = None


class GuidelineRule(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., min_length=1)
    group: Group
    statement: str = Field(..., min_length=1)
    diagram_spec: dict[str, Any] | None = None
    rationale: str = Field(..., min_length=1)
    provenance: Provenance
    applies_to: list[str] | None = None


class DesignVariant(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    intent_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    site_context_id: str = Field(
        ..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    seed: int = Field(..., ge=0, le=18446744073709551615)
    version_stamp: VersionStamp
    status: Status4
    stage: int | None = Field(None, ge=0, le=8)
    network: Network1
    blocks: list[Block]
    parcels: list[Parcel]
    buildings: list[Building]
    open_spaces: list[OpenSpace1]
    attractors: list[Attractor1]
    parking: Parking1
    rules: list[GuidelineRule]
    scores: Scores
    metrics: Metrics
    constraint_report: ConstraintReport
    reanalysis: Reanalysis | None = None
    content_hash: str = Field(..., pattern='^sha256:[0-9a-f]{64}$')
    option: DesignOption | None = None
    mode: DesignMode | None = None
    previews: Previews | None = Field(
        None,
        description='Three massings of the same built-up area (RFC-0019, UPS 1.10.0), derived deterministically from this design (same seed, same FSI): as_designed = the buildings above (totals only); max_height = every building at its height cap with the smallest plate; max_footprint = plates filling the buildable area after its margins, lowest heights. Absent on variants made before kernel 0.8.0 or with blocks.typology off',
    )


class FabricFingerprint(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    subject_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    name: str
    headline_metrics: list[HeadlineMetric1] = Field(..., max_length=6, min_length=4)
    groups: dict[
        Literal[
            'form', 'environment', 'spatial', 'access', 'socioeconomic', 'perception'
        ],
        list[MetricValue1 | MetricValue2 | MetricValue3],
    ]
    form: FormVector
    feel: FeelVector


class BlendResult(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    form: BlendForm
    feel: BlendFeel
    provenance: Provenance
    vector_origins: BlendVectorOrigins | None = None


class HardConstraint(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    kind: Kind7
    value: float
    unit: Unit69 | None = None
    applies_to: AppliesTo
    provenance: Provenance
    strictest_of: list[Id] | None = None
    depends_on_design: bool | None = Field(
        False,
        description="True for a code rule resolved per building once the design exists (e.g. DCPR Table A side open space grows with building height). value is then the rule's base-case limit and the kernel reports the resolved limit on each violation, so constraint_id always resolves to a real HardConstraint (RFC-0006)",
    )
    review_status: ReviewStatus | None = None


class SiteContext(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    project_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    source_file: SourceFile | None = None
    boundary: Polygon | MultiPolygon
    crs: str = Field(..., pattern='^EPSG:[0-9]+$')
    area_ha: float = Field(..., ge=0.5, le=50.0)
    repairs: list[Repair]
    confirmed_by_user: bool
    context: Context
    code_pack: CodePack | None = None
    user_limits: UserLimits | None = None
    hard_constraints: list[HardConstraint]
    buildable_envelope: BuildableEnvelope | None = None
    local_data: LocalData | None = None
    status: Status8


class UPS(BaseModel):
    CitySample_1: CitySample | None = Field(None, alias='CitySample')
    Analysis_1: Analysis | None = Field(None, alias='Analysis')
    MetricValue: MetricValue1 | MetricValue2 | MetricValue3 | None = None
    FormVector_1: FormVector | None = Field(None, alias='FormVector')
    FeelVector_1: FeelVector | None = Field(None, alias='FeelVector')
    FabricFingerprint_1: FabricFingerprint | None = Field(
        None, alias='FabricFingerprint'
    )
    SiteContext_1: SiteContext | None = Field(None, alias='SiteContext')
    HardConstraint_1: HardConstraint | None = Field(None, alias='HardConstraint')
    UserLimits_1: UserLimits | None = Field(None, alias='UserLimits')
    DesignIntent_1: DesignIntent | None = Field(None, alias='DesignIntent')
    Conflict_1: Conflict | None = Field(None, alias='Conflict')
    Lock_1: Lock | None = Field(None, alias='Lock')
    DesignVariant_1: DesignVariant | None = Field(None, alias='DesignVariant')
    GuidelineRule_1: GuidelineRule | None = Field(None, alias='GuidelineRule')
    ExportBundle_1: ExportBundle | None = Field(None, alias='ExportBundle')
    Problem_1: Problem | None = Field(None, alias='Problem')
    Envelope_1: Envelope | None = Field(None, alias='Envelope')
    Provenance_1: Provenance | None = Field(None, alias='Provenance')
    DatasetRecord_1: DatasetRecord | None = Field(None, alias='DatasetRecord')
    VersionStamp_1: VersionStamp | None = Field(None, alias='VersionStamp')
    Brief_1: Brief | None = Field(None, alias='Brief')
    BriefSignals_1: BriefSignals | None = Field(None, alias='BriefSignals')
    BriefReading_1: BriefReading | None = Field(None, alias='BriefReading')
    PrecedentMatch_1: PrecedentMatch | None = Field(None, alias='PrecedentMatch')
    PrecedentSearchResult_1: PrecedentSearchResult | None = Field(
        None, alias='PrecedentSearchResult'
    )
    BlendResult_1: BlendResult | None = Field(None, alias='BlendResult')
    HeadlineMetric_1: HeadlineMetric | None = Field(None, alias='HeadlineMetric')
    FeelScores_1: FeelScores | None = Field(None, alias='FeelScores')
    CodeRef_1: CodeRef | None = Field(None, alias='CodeRef')
    LayerManifest_1: LayerManifest | None = Field(None, alias='LayerManifest')
    DesignOption_1: DesignOption | None = Field(None, alias='DesignOption')
    ContextStreet_1: ContextStreet | None = Field(None, alias='ContextStreet')
    ContextFeature_1: ContextFeature | None = Field(None, alias='ContextFeature')
    BuildableMetrics_1: BuildableMetrics | None = Field(None, alias='BuildableMetrics')
    DataRef_1: DataRef | None = Field(None, alias='DataRef')
    DesignMode_1: DesignMode | None = Field(None, alias='DesignMode')
    DensityBasis_1: DensityBasis | None = Field(None, alias='DensityBasis')
    BaselineReport_1: BaselineReport | None = Field(None, alias='BaselineReport')
    BriefQuantity_1: BriefQuantity | None = Field(None, alias='BriefQuantity')
    FeelDimension_1: FeelDimension | None = Field(None, alias='FeelDimension')
    PreviewMetrics_1: PreviewMetrics | None = Field(None, alias='PreviewMetrics')
    PreviewBuilding_1: PreviewBuilding | None = Field(None, alias='PreviewBuilding')
    MassingPreview_1: MassingPreview | None = Field(None, alias='MassingPreview')
