import { useEffect, useState } from 'react';
import { color, resolvedTheme } from '@/design-system/tokens';
import { preferencesStore } from '@/state/preferences';

export interface SceneColors {
  scene: string;
  massing: string;
  /** Parking podiums (RFC-0007): the paved tone, so towers read apart from their base. */
  podium: string;
  road: string;
  openSpace: string;
  ground: string;
  edge: string;
  accent: string;
  locked: string;
}

function read(): SceneColors {
  const t = color[resolvedTheme()];
  return {
    scene: t.scene,
    massing: t.massing,
    podium: t.road,
    road: t.road,
    openSpace: t.openSpace,
    ground: t.surfaceSunken,
    edge: t.borderStrong,
    accent: t.accent,
    locked: t.warning,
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
