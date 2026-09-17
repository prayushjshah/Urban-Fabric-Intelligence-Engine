import type { Polygon, Position } from '@pingala/schema';
import type { RoadInput } from '@/api/types';

/** Metres per map unit and the projected origin used for drawn sites (EPSG:32643, Pune). */
const ORIGIN: Position = [373000, 2046000];
export const MAP_SIZE = 500; // metres across

export function toPolygon(points: [number, number][]): Polygon {
  const ring = points.map(([x, y]) => [ORIGIN[0] + x, ORIGIN[1] + (MAP_SIZE - y)] as Position);
  const first = ring[0] ?? ORIGIN;
  return {
    type: 'Polygon',
    coordinates: [
      [
        first,
        ring[1] ?? first,
        ring[2] ?? first,
        ...ring.slice(3),
        first,
      ] as unknown as Polygon['coordinates'][0],
    ],
  };
}

export const ACCEPTED_EXTENSIONS = ['.dxf', '.dwg', '.3dm', '.kml', '.geojson'] as const;

export function isAcceptedFile(name: string): boolean {
  const lower = name.toLowerCase();
  return ACCEPTED_EXTENSIONS.some((ext) => lower.endsWith(ext));
}

export const EXAMPLE_BRIEFS = [
  'A medieval European town with a modern twist that still supports car traffic.',
  'A fine-grained Indian peth: shaded lanes, courtyard houses and a busy market street.',
  'A calm, walkable waterfront district with mid-rise blocks and a generous promenade.',
] as const;

const SIDES = ['north', 'south', 'east', 'west'] as const;

/**
 * Adjacent roads described in a GeoJSON boundary's properties (`adjacent_road_width_m`,
 * `adjacent_road_side`, or `road_width_m`), so a road given in the file isn't asked for again.
 * Anything unreadable simply yields no roads.
 */
export async function roadsFromFile(file: File): Promise<RoadInput[]> {
  if (!file.name.toLowerCase().endsWith('.geojson') || file.size > 5_000_000) return [];
  try {
    const data = JSON.parse(await file.text()) as {
      properties?: Record<string, unknown>;
      features?: { properties?: Record<string, unknown> }[];
    };
    const props = data.properties ?? data.features?.[0]?.properties ?? {};
    const width = Number(props.adjacent_road_width_m ?? props.road_width_m);
    if (!Number.isFinite(width) || width <= 0 || width > 200) return [];
    const side = String(props.adjacent_road_side ?? props.road_side ?? 'south').toLowerCase();
    return [
      {
        width_m: width,
        side: (SIDES as readonly string[]).includes(side) ? (side as RoadInput['side']) : 'south',
      },
    ];
  } catch {
    return [];
  }
}
