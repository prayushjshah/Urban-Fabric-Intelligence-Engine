# GENERATED from packages/schema/jsonschema — do not edit. Run scripts/generate.py.

from __future__ import annotations

from enum import Enum, StrEnum
from typing import Any, Literal

from pydantic import AnyUrl, AwareDatetime, BaseModel, ConfigDict, Field, RootModel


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


class Pack(StrEnum):
    dcpr = 'dcpr'
    udcpr = 'udcpr'
    gdcr = 'gdcr'
    generic = 'generic'


class CodeRef(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    pack: Pack
    clause: str = Field(..., min_length=1)


class UserRef(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    user_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    edit_id: str | None = Field(
        None, description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )


class Provenance(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    source: Source
    precedent_refs: list[PrecedentRef] | None = None
    code_ref: CodeRef | None = None
    user_ref: UserRef | None = None
    note: str | None = None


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


class Kind(StrEnum):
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


class DatasetRecord(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    source_id: str = Field(..., min_length=1)
    kind: Kind
    access_mode: AccessMode
    licence: str = Field(..., min_length=1)
    terms_url: AnyUrl
    attribution: str
    acquired_at: AwareDatetime
    checksum: str = Field(..., pattern='^sha256:[0-9a-f]{64}$')
    storage_uri: str = Field(..., min_length=1)
    derived_only: bool


class Kind1(Enum):
    brief_vs_code = 'brief_vs_code'
    brief_vs_user_limit = 'brief_vs_user_limit'
    brief_vs_site = 'brief_vs_site'
    precedent_vs_precedent = 'precedent_vs_precedent'


class AffectedParam(RootModel[str]):
    root: str = Field(..., pattern='^/')


class Resolution(Enum):
    auto_resolved_by_constraint = 'auto_resolved_by_constraint'
    needs_user_choice = 'needs_user_choice'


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
    kind: Kind1
    message: str = Field(..., min_length=1)
    affected_params: list[AffectedParam] = Field(..., min_length=1)
    constraint_ref: str | None = Field(
        None, description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$'
    )
    resolution: Resolution
    options: list[Option] | None = None


class Kind2(Enum):
    road = 'road'
    attractor = 'attractor'
    height_zone = 'height_zone'
    parcel = 'parcel'


class Lock(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    kind: Kind2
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


class Status1(Enum):
    draft = 'draft'
    awaiting_review = 'awaiting_review'
    confirmed = 'confirmed'
    superseded = 'superseded'


class Value(StrEnum):
    low = 'low'
    medium = 'medium'
    high = 'high'


class Density(ParamEnum):
    value: Value


class Value1(StrEnum):
    low = 'low'
    mid = 'mid'
    high = 'high'


class Height(ParamEnum):
    value: Value1


class Value2(StrEnum):
    intimate = 'intimate'
    balanced = 'balanced'
    generous = 'generous'


class StreetCharacter(ParamEnum):
    value: Value2


class Headline(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    density: Density
    height: Height
    street_character: StreetCharacter


class Precedent(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    sample_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    name: str | None = None
    similarity: float = Field(..., ge=0.0, le=1.0)
    weight: float = Field(..., ge=0.0, le=1.0)
    locked: bool | None = False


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


class Value3(StrEnum):
    none = 'none'
    limited = 'limited'
    full = 'full'


class CarAccessLevel(ParamEnum):
    value: Value3


class OneWayRatio(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class PedestrianOnlyShare(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Value4(StrEnum):
    none = 'none'
    shared = 'shared'
    segregated = 'segregated'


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


class Value5(StrEnum):
    fine = 'fine'
    medium = 'medium'
    coarse = 'coarse'


class Grain(ParamEnum):
    value: Value5


class CourtyardPresence(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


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


class Value6(StrEnum):
    uniform = 'uniform'
    attractor = 'attractor'
    gradient = 'gradient'
    painted = 'painted'


class HeightFieldType(ParamEnum):
    value: Value6


class StepbackRule(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    above_m: float = Field(..., ge=0.0)
    depth_m: float = Field(..., ge=0.0)


class BuildingDepth(ParamNumber):
    value: float = Field(..., ge=6.0, le=40.0)
    unit: Literal['m']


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


class InfluenceRadius(ParamNumber):
    value: float = Field(..., ge=20.0, le=1000.0)
    unit: Literal['m']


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


class Value7(StrEnum):
    none = 'none'
    partial = 'partial'
    continuous = 'continuous'


class Arcade(ParamEnum):
    value: Value7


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


class Value8(StrEnum):
    regular = 'regular'
    syncopated = 'syncopated'
    varied = 'varied'


class VerticalRhythm(ParamEnum):
    value: Value8


class BaseFloors(ParamNumber):
    value: float = Field(..., ge=0.0, le=10.0)
    unit: Literal['floors']


class TopFloors(ParamNumber):
    value: float = Field(..., ge=0.0, le=10.0)
    unit: Literal['floors']


class Value9(StrEnum):
    flat = 'flat'
    pitched = 'pitched'
    terrace = 'terrace'
    mixed = 'mixed'


class RoofForm(ParamEnum):
    value: Value9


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


class HierarchyEnum(Enum):
    plaza = 'plaza'
    square = 'square'
    pocket = 'pocket'
    green = 'green'


class TreeCoverTarget(ParamNumber):
    value: float = Field(..., ge=0.0, le=1.0)
    unit: Literal['share']


class Value10(StrEnum):
    none = 'none'
    partial = 'partial'
    continuous = 'continuous'


class NmtNetwork(ParamEnum):
    value: Value10


class OpenSpace(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    ratio: Ratio
    hierarchy: list[HierarchyEnum] | None = None
    tree_cover_target: TreeCoverTarget
    nmt_network: NmtNetwork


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


class Group(Enum):
    network = 'network'
    mobility = 'mobility'
    blocks = 'blocks'
    massing = 'massing'
    attractors = 'attractors'
    street_edge = 'street_edge'
    facade = 'facade'
    open_space = 'open_space'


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


class Status2(Enum):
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


class Kind3(Enum):
    plaza = 'plaza'
    square = 'square'
    pocket = 'pocket'
    green = 'green'


class OpenSpace1(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str
    geometry: Polygon
    kind: Kind3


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


class ConstraintReport(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    passed: bool
    violations: list[Violation]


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


class Status3(Enum):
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
        ..., description='True only when the source variant passed all hard constraints'
    )
    violation_label: str | None = None
    status: Status3
    provisional_data: Literal[True] | None = Field(
        None,
        description='Present (true) only when local data used is not yet professionally checked (RFC-0002)',
    )
    data_notice: str | None = Field(
        None,
        description='Plain notice carried in the bundle and every file',
        min_length=1,
    )


class HeadlineMetric(BaseModel):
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


class Status4(Enum):
    collecting = 'collecting'
    provisional = 'provisional'
    verified = 'verified'
    returned_to_review = 'returned_to_review'
    unavailable = 'unavailable'


class Status5(Enum):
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
    status: Status5
    version_id: str | None = Field(
        None,
        description='A merged library version (ULID) or provisional:<collection ULID>',
        pattern='^([0-9A-HJKMNP-TV-Z]{26}|provisional:[0-9A-HJKMNP-TV-Z]{26})$',
    )


class LocalData(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    status: Status4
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


class Kind4(Enum):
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


class Unit57(Enum):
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


class HardConstraint(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    kind: Kind4
    value: float
    unit: Unit57 | None = None
    applies_to: AppliesTo
    provenance: Provenance
    strictest_of: list[Id] | None = None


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


class Id1(Enum):
    dcpr = 'dcpr'
    udcpr = 'udcpr'
    gdcr = 'gdcr'
    generic = 'generic'


class CodePack(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    id: Id1
    version: str
    zone: str | None = None
    inputs: dict[str, Any] | None = None


class BuildableEnvelope(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    footprint: MultiPolygon
    height_cap_m: float = Field(..., gt=0.0)


class Status6(Enum):
    uploaded = 'uploaded'
    repaired = 'repaired'
    awaiting_confirmation = 'awaiting_confirmation'
    confirmed = 'confirmed'
    constrained = 'constrained'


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
    status: Status6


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


class VersionStamp(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    schema_: str = Field(..., alias='schema', pattern='^\\d+\\.\\d+\\.\\d+$')
    kernel: str | None = Field(None, pattern='^\\d+\\.\\d+\\.\\d+$')
    analysis_catalogue: str | None = Field(None, pattern='^\\d+\\.\\d+\\.\\d+$')
    perception_model: str | None = None
    intent_model: str | None = None
    codepack: str | None = None
    data_versions: list[DataVersion] | None = Field(
        None, description='Local data versions the object was made with (RFC-0002)'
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
    status: Status1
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
    status: Status2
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


class FormVector(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    subject_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    features: list[Feature] = Field(..., min_length=1)
    feature_index_version: str = Field(..., pattern='^\\d+\\.\\d+\\.\\d+$')
    estimated_mask: list[bool] | None = None
    version_stamp: VersionStamp


class FabricFingerprint(BaseModel):
    model_config = ConfigDict(
        extra='forbid',
    )
    subject_id: str = Field(..., description='ULID', pattern='^[0-9A-HJKMNP-TV-Z]{26}$')
    name: str
    headline_metrics: list[HeadlineMetric] = Field(..., max_length=6, min_length=4)
    groups: dict[
        Literal[
            'form', 'environment', 'spatial', 'access', 'socioeconomic', 'perception'
        ],
        list[MetricValue1 | MetricValue2 | MetricValue3],
    ]
    form: FormVector
    feel: FeelVector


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
