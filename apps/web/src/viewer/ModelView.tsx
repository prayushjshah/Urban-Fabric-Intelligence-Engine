import { Canvas } from '@react-three/fiber';
import { Component, useId, useMemo, useState, type KeyboardEvent, type ReactNode } from 'react';
import type { DesignVariant, MultiPolygon, Polygon } from '@pingala/schema';
import type { CameraSync } from './cameraSync';
import { describeVariant } from './geometry';
import { PlanFallback } from './PlanFallback';
import { SiteScene } from './SiteScene';
import { usePrefersReducedMotion, useSceneColors } from './useSceneColors';

export interface ModelViewProps {
  variant: DesignVariant;
  boundary?: Polygon | MultiPolygon | null;
  stage?: number;
  interactive?: boolean;
  /** Pointer orbit without building picking (compare views); keyboard users get the summary. */
  orbit?: boolean;
  /** Shared camera for side-by-side views. */
  sync?: CameraSync | null;
  selectedId?: string | null;
  lockedIds?: readonly string[];
  /** Selecting a building (click, or arrow keys + Enter). `point` is relative to the view. */
  onSelect?: (id: string | null, point?: { x: number; y: number }) => void;
  className?: string;
  label?: string;
}

function hasWebGL(): boolean {
  try {
    const canvas = document.createElement('canvas');
    return !!(canvas.getContext('webgl2') ?? canvas.getContext('webgl'));
  } catch {
    return false;
  }
}

class SceneBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { failed: boolean }
> {
  override state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  override render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

/**
 * The 3D model: extruded massing, road ribbons and open space on a calm, neutral ground.
 * Includes a text alternative, and a 2D plan when WebGL is unavailable.
 */
export function ModelView({
  variant,
  boundary,
  stage = 8,
  interactive = false,
  orbit = false,
  sync = null,
  selectedId = null,
  lockedIds = [],
  onSelect,
  className,
  label = '3D model of the design',
}: ModelViewProps) {
  const colors = useSceneColors();
  const reducedMotion = usePrefersReducedMotion();
  const [webgl] = useState(hasWebGL);
  const summaryId = useId();
  const summary = useMemo(() => describeVariant(variant), [variant]);

  const fallback = (
    <PlanFallback
      variant={variant}
      boundary={boundary ?? null}
      stage={stage}
      selectedId={selectedId}
    />
  );

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!interactive || !onSelect) return;
    const ids = variant.buildings.map((b) => b.id);
    const index = selectedId ? ids.indexOf(selectedId) : -1;
    const rect = event.currentTarget.getBoundingClientRect();
    const centre = { x: rect.width / 2, y: rect.height / 2 };
    if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
      event.preventDefault();
      onSelect(ids[(index + 1) % ids.length] ?? null);
    } else if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
      event.preventDefault();
      onSelect(ids[(index - 1 + ids.length) % ids.length] ?? null);
    } else if ((event.key === 'Enter' || event.key === ' ') && selectedId) {
      event.preventDefault();
      onSelect(selectedId, centre);
    } else if (event.key === 'Escape' && selectedId) {
      onSelect(null);
    }
  };

  const selectedIndex = selectedId ? variant.buildings.findIndex((b) => b.id === selectedId) : -1;

  return (
    <div
      className={['model-view', className].filter(Boolean).join(' ')}
      {...(interactive
        ? {
            role: 'application',
            tabIndex: 0,
            'aria-roledescription': '3D model',
            'aria-label': `${label}. Use arrow keys to pick a building and Enter for options.`,
            onKeyDown: handleKeyDown,
          }
        : { role: 'img', 'aria-label': label })}
      aria-describedby={summaryId}
    >
      <p id={summaryId} className="visually-hidden">
        {summary}
        {selectedIndex >= 0 ? ` Building ${selectedIndex + 1} selected.` : ''}
      </p>
      {webgl ? (
        <SceneBoundary fallback={fallback}>
          <Canvas
            shadows
            dpr={[1, 2]}
            frameloop="demand"
            camera={{ position: [-260, 300, 380], fov: 35, near: 1, far: 6000 }}
            onPointerMissed={() => interactive && onSelect?.(null)}
            aria-hidden="true"
          >
            <SiteScene
              variant={variant}
              boundary={boundary ?? null}
              stage={stage}
              selectedId={selectedId}
              lockedIds={lockedIds}
              interactive={interactive}
              orbit={orbit}
              sync={sync}
              reducedMotion={reducedMotion}
              colors={colors}
              {...(onSelect ? { onSelect } : {})}
            />
          </Canvas>
        </SceneBoundary>
      ) : (
        fallback
      )}
    </div>
  );
}
