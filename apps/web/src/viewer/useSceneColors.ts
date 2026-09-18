import { useEffect, useState } from 'react';
import type { DesignVariant } from '@pingala/schema';
import { color, resolvedTheme } from '@/design-system/tokens';
import { preferencesStore } from '@/state/preferences';

export type BuildingUse = DesignVariant['buildings'][number]['use'];

/**
 * Colours for the 3D model — an architectural massing model: warm off-white buildings with a
 * subtle use tint, a quiet stone ground, asphalt roads and soft greens. Light is a daylit card
 * model; dark is a navy night version. Use tints sit on the blue–orange axis of the brand palette
 * (Cream Gelato, Citrus Zest, Sea Breeze, Amalfi Tile) and step in lightness, so they stay apart
 * for the common colour-vision deficiencies; the key and the text summary carry the same facts.
 */
export interface SceneColors {
  theme: 'light' | 'dark';
  /** Sky / background and fog. */
  scene: string;
  /** Ground beyond the site. */
  ground: string;
  /** The site plate inside the boundary. */
  site: string;
  /** Raised street blocks (kerb height). */
  block: string;
  /** Parcel lines on the blocks. */
  parcel: string;
  /** Footpaths: the full right of way. */
  paving: string;
  /** Carriageway. */
  road: string;
  openSpace: string;
  /** Paved open space (plaza, square). */
  plaza: string;
  water: string;
  canopy: string;
  trunk: string;
  /** Existing surrounding buildings. */
  context: string;
  /** Proposed buildings by use; `parking` is also the podium tone. */
  use: Record<BuildingUse, string>;
  /** Building edge lines. */
  edge: string;
  edgeOpacity: number;
  /** Site boundary line. */
  boundary: string;
  /** Selected building. */
  accent: string;
  /** Locked building. */
  locked: string;
  sun: string;
  sunIntensity: number;
  sky: string;
  skyGround: string;
  skyIntensity: number;
  /** Soft fill from the side away from the sun, so shaded faces keep their form. */
  fillIntensity: number;
  /** Ground-contact darkening at the foot of walls (0 = none). */
  occlusion: number;
}

function read(): SceneColors {
  const theme = resolvedTheme();
  const t = color[theme];
  if (theme === 'dark') {
    return {
      theme,
      scene: '#121A28',
      ground: '#162031',
      site: '#1A2437',
      block: '#212C41',
      parcel: '#34425A',
      paving: '#222D41',
      road: '#0D131D',
      openSpace: '#2F4A3B',
      plaza: '#34473D',
      water: '#28486C',
      canopy: '#3C6A50',
      trunk: '#4A4038',
      context: '#39445A',
      use: {
        residential: '#ECE5D5',
        mixed: '#E2C9A2',
        commercial: '#B9CFE6',
        civic: '#9DB4DB',
        parking: '#8C929D',
      },
      edge: '#0A0F18',
      edgeOpacity: 0.55,
      boundary: t.accent,
      accent: t.accent,
      locked: t.warning,
      sun: '#EEF1F8',
      sunIntensity: 2.3,
      sky: '#9DA9C2',
      skyGround: '#26324A',
      skyIntensity: 1.7,
      fillIntensity: 0.7,
      occlusion: 0.35,
    };
  }
  return {
    theme,
    scene: '#F1EFEA',
    ground: '#E2DFD8',
    site: '#E9E6DF',
    block: '#F0EDE7',
    parcel: '#D2CDC2',
    paving: '#D9D5CC',
    road: '#A6A9AE',
    openSpace: '#BCD0AC',
    plaza: '#D3DCC5',
    water: '#A8CBEB',
    canopy: '#8DAD7F',
    trunk: '#8A7A66',
    context: '#D8D6D1',
    use: {
      residential: '#FCFAF5',
      mixed: '#F3E1C4',
      commercial: '#D6E6F7',
      civic: '#BFD0EE',
      parking: '#D3D0C8',
    },
    edge: '#5E584C',
    edgeOpacity: 0.32,
    boundary: t.accent,
    accent: t.accent,
    locked: t.warning,
    sun: '#FFF8EE',
    sunIntensity: 3.1,
    sky: '#F3F6FB',
    skyGround: '#D6D1C6',
    skyIntensity: 1.55,
    fillIntensity: 0.5,
    occlusion: 0.3,
  };
}

/** Theme-aware colours for the WebGL scene (which cannot read CSS variables). */
export function useSceneColors(): SceneColors {
  const [colors, setColors] = useState(read);
  useEffect(() => {
    const update = () => setColors(read());
    const media = window.matchMedia?.('(prefers-color-scheme: dark)');
    media?.addEventListener?.('change', update);
    const unsubscribe = preferencesStore.subscribe(update);
    return () => {
      media?.removeEventListener?.('change', update);
      unsubscribe();
    };
  }, []);
  return colors;
}

export function usePrefersReducedMotion(): boolean {
  const query = '(prefers-reduced-motion: reduce)';
  const [reduced, setReduced] = useState(
    () => typeof window !== 'undefined' && window.matchMedia?.(query).matches === true,
  );
  useEffect(() => {
    const media = window.matchMedia?.(query);
    if (!media) return;
    const update = () => setReduced(media.matches);
    media.addEventListener('change', update);
    return () => media.removeEventListener('change', update);
  }, []);
  return reduced;
}
