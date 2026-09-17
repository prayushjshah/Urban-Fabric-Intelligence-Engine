import type { DesignIntent } from '@pingala/schema';

export interface ParamRow {
  label: string;
  value: string;
}

export interface ParamGroup {
  id: string;
  title: string;
  rows: ParamRow[];
}

const pct = (v: number | undefined) => (v == null ? '—' : `${Math.round(v * 100)}%`);
const m = (v: number | undefined) => (v == null ? '—' : `${Math.round(v * 10) / 10} m`);
const num = (v: number | undefined) => (v == null ? '—' : `${Math.round(v * 100) / 100}`);
const words = (v: string | undefined) => (v ? v.replace(/_/g, ' ') : '—');
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/**
 * "Show all parameters": the intent grouped for people, in plain words. The first three rows
 * of each group are its headline parameters (shown first); the rest sit behind "Show more".
 */
export function parameterGroups(intent: DesignIntent): ParamGroup[] {
  const { network, mobility, blocks, massing, street_edge, facade, open_space } = intent;
  return [
    {
      id: 'streets',
      title: 'Streets',
      rows: [
        { label: 'Main street width', value: m(network.row_width_by_level.arterial?.value) },
        { label: 'Local street width', value: m(network.row_width_by_level.local?.value) },
        { label: 'Lane width', value: m(network.row_width_by_level.lane?.value) },
        { label: 'Distance between junctions', value: m(network.intersection_spacing.value) },
        { label: 'Longest block edge', value: m(network.block_perimeter_max.value) },
        { label: 'How organic the layout is', value: pct(network.organicness.value) },
        { label: 'Dead ends', value: pct(network.dead_end_ratio.value) },
      ],
    },
    {
      id: 'movement',
      title: 'Movement and parking',
      rows: [
        { label: 'Car access', value: cap(words(mobility.car_access_level.value)) },
        { label: 'Pedestrian-only streets', value: pct(mobility.pedestrian_only_share.value) },
        { label: 'Parking per 100 m²', value: num(mobility.parking.ratio_per_100m2.value) },
        { label: 'Cycle network', value: cap(words(mobility.cycle_network.value)) },
        { label: 'One-way streets', value: pct(mobility.one_way_ratio.value) },
        { label: 'Transit stops', value: num(mobility.transit_stops.value) },
      ],
    },
    {
      id: 'blocks',
      title: 'Blocks and plots',
      rows: [
        { label: 'Grain', value: cap(words(blocks.grain.value)) },
        { label: 'Plot frontage', value: m(blocks.parcel_frontage.value) },
        { label: 'Courtyards', value: pct(blocks.courtyard_presence.value) },
        { label: 'Plot depth', value: m(blocks.parcel_depth.value) },
        { label: 'Irregular block shapes', value: pct(blocks.shape_irregularity.value) },
      ],
    },
    {
      id: 'massing',
      title: 'Buildings',
      rows: [
        { label: 'Built intensity (FSI)', value: num(massing.fsi_target.value) },
        { label: 'Tallest', value: m(massing.height_max.value) },
        { label: 'Ground coverage', value: pct(massing.ground_coverage.value) },
        { label: 'Lowest', value: m(massing.height_min.value) },
        { label: 'Typical height', value: m(massing.height_mean.value) },
        { label: 'Building depth', value: m(massing.building_depth.value) },
      ],
    },
    {
      id: 'street-edge',
      title: 'Street edges',
      rows: [
        { label: 'Continuous street wall', value: pct(street_edge.wall_continuity.value) },
        { label: 'Arcades', value: cap(words(street_edge.arcade.value)) },
        { label: 'Active ground floors', value: pct(street_edge.active_frontage_share.value) },
        { label: 'Setback', value: m(street_edge.setback.value) },
        { label: 'Height to street width', value: num(street_edge.hw_ratio.value) },
      ],
    },
    {
      id: 'facades',
      title: 'Facades',
      rows: [
        { label: 'Ground floor glazing', value: pct(facade.wwr_ground.value) },
        { label: 'Upper floor glazing', value: pct(facade.wwr_middle.value) },
        { label: 'Roofs', value: cap(words(facade.roof_form.value)) },
        { label: 'Bay width', value: m(facade.bay_width.value) },
        { label: 'Rhythm', value: cap(words(facade.vertical_rhythm.value)) },
      ],
    },
    {
      id: 'open-space',
      title: 'Open space',
      rows: [
        { label: 'Open space share', value: pct(open_space.ratio.value) },
        { label: 'Tree cover', value: pct(open_space.tree_cover_target.value) },
        { label: 'Walking and cycling paths', value: cap(words(open_space.nmt_network.value)) },
      ],
    },
  ];
}
