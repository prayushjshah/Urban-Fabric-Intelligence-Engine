import type { CameraPose } from './cameraSync';
import type { Bounds } from './geometry';

/**
 * The default ("home") camera: a calm three-quarter view from the south-west, looking north-east
 * across the site, framed so the whole site fits the view with a margin for the overlays.
 */

/** Degrees clockwise from north that the camera looks FROM (215° = south-south-west). */
export const HOME_AZIMUTH = 215;
/** Degrees above the horizon. */
export const HOME_ELEVATION = 36;

/**
 * Sun for the model: a pleasant default rather than an ephemeris — from the south-east, 36° up,
 * so the faces towards the camera read in two tones (south lit, west in soft shade) and shadows
 * fall to the north-west, across the view rather than hidden behind the buildings.
 */
export const SUN_AZIMUTH = 128;
export const SUN_ELEVATION = 36;

/** Unit vector (scene axes: x east, y up, z south) pointing from the target towards az/el. */
export function direction(azimuthDeg: number, elevationDeg: number): [number, number, number] {
  const az = (azimuthDeg * Math.PI) / 180;
  const el = (elevationDeg * Math.PI) / 180;
  return [Math.sin(az) * Math.cos(el), Math.sin(el), -Math.cos(az) * Math.cos(el)];
}

/**
 * Pose that frames `bounds` (local plan metres) for a camera with vertical field of view `fov`
 * (degrees) and the given aspect ratio.
 */
export function homePose(bounds: Bounds, fov: number, aspect: number, tallest = 0): CameraPose {
  const cx = (bounds.minX + bounds.maxX) / 2;
  const cy = (bounds.minY + bounds.maxY) / 2;
  const w = Math.max(40, bounds.maxX - bounds.minX);
  const d = Math.max(40, bounds.maxY - bounds.minY);
  // Footprint radius plus a little for height, so towers stay in frame.
  const radius = Math.hypot(w, d) / 2 + tallest * 0.35;
  const half = ((fov / 2) * Math.PI) / 180;
  const fitV = radius / Math.tan(half);
  const fitH = radius / (Math.tan(half) * Math.max(0.3, aspect));
  // A flat site seen from 36° up fills less of the frame than its bounding sphere.
  const distance = Math.max(fitV * 0.78, fitH * 1.08);
  const [dx, dy, dz] = direction(HOME_AZIMUTH, HOME_ELEVATION);
  // Aim a little in front of the centre so the site sits slightly high in the frame, clear of
  // the controls along the bottom of the view.
  const lead = radius * 0.1;
  const flat = Math.hypot(dx, dz) || 1;
  const target: CameraPose['target'] = [cx + (dx / flat) * lead, 0, -cy + (dz / flat) * lead];
  return {
    target,
    position: [target[0] + dx * distance, dy * distance, target[2] + dz * distance],
  };
}
