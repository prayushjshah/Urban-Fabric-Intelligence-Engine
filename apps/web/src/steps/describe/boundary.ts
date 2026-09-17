import type { Polygon, Position } from '@pingala/schema';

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
