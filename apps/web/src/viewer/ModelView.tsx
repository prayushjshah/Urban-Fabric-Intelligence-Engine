import { Canvas, useThree } from '@react-three/fiber';
import {
  Component,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react';
import * as THREE from 'three';
import type { DesignVariant, MultiPolygon, Polygon } from '@pingala/schema';
import { usePreferences } from '@/state/preferences';
import type { CameraSync } from './cameraSync';
import { describeVariant } from './geometry';
import { legendOf } from './marks';
import { PlanFallback } from './PlanFallback';
import { SiteScene, type SiteSurroundings } from './SiteScene';
import { usePrefersReducedMotion, useSceneColors } from './useSceneColors';
import { MarksUpdater, ViewerMarks } from './ViewerMarks';
import './viewer.css';


/**
 * `frameloop="demand"` paints only when something invalidates the scene, and a frame requested
 * while the tab is hidden never runs: the canvas then stays blank until the next interaction.
 * Repaint when the page wakes, and once on mount after the first animation frame.
 */
function RepaintOnWake() {
  const invalidate = useThree((state) => state.invalidate);
  useEffect(() => {
    const paint = () => invalidate();
    paint();
    const frame = requestAnimationFrame(paint);
    document.addEventListener('visibilitychange', paint);
    window.addEventListener('focus', paint);
    window.addEventListener('pageshow', paint);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener('visibilitychange', paint);
      window.removeEventListener('focus', paint);
      window.removeEventListener('pageshow', paint);
    };
  }, [invalidate]);
  return null;
}


export interface ModelViewProps {
  variant: DesignVariant;
  boundary?: Polygon | MultiPolygon | null;
  /** Existing surroundings from the site context (neighbours, adjacent roads, trees). */
  surroundings?: SiteSurroundings | null;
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
 * The 3D model, styled as an architectural massing model: soft sun and shadows, warm off-white
 * buildings tinted by use, asphalt streets, green open space and low-poly trees, with a north
 * arrow, scale bar and colour key. Double-click (or Home) returns to the default view.
 * Includes a text alternative, and a 2D plan when WebGL is unavailable.
 */
export function ModelView({
  variant,
  boundary,
  surroundings = null,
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
  const units = usePreferences((s) => s.units);
  const marks = useRef<HTMLDivElement>(null);
  const resetView = useRef<(() => void) | null>(null);
  const legend = useMemo(
    () => legendOf(variant, colors, (surroundings?.neighbours?.length ?? 0) > 0),
    [variant, colors, surroundings],
  );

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
    } else if (event.key === 'Home') {
      event.preventDefault();
      resetView.current?.();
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
            'aria-label': `${label}. Use arrow keys to pick a building, Enter for options and Home to reset the view.`,
            onKeyDown: handleKeyDown,
          }
        : { role: 'img', 'aria-label': label })}
      aria-describedby={summaryId}
      style={{ background: colors.scene }}
    >
      <p id={summaryId} className="visually-hidden">
        {summary}
        {selectedIndex >= 0 ? ` Building ${selectedIndex + 1} selected.` : ''}
      </p>
      {webgl ? (
        <SceneBoundary fallback={fallback}>
          <Canvas
            shadows={{ enabled: true, type: THREE.PCFShadowMap }}
            dpr={[1, 2]}
            frameloop="demand"
            gl={{ antialias: true, powerPreference: 'high-performance' }}
            camera={{ position: [-260, 300, 380], fov: 35, near: 1, far: 6000 }}
            onCreated={({ gl }) => {
              gl.toneMapping = THREE.NeutralToneMapping;
              gl.toneMappingExposure = 1;
            }}
            onPointerMissed={(event) => {
              if (event.type === 'dblclick') resetView.current?.();
              else if (interactive) onSelect?.(null);
            }}
            aria-hidden="true"
          >
            <RepaintOnWake />
            <SiteScene
              variant={variant}
              boundary={boundary ?? null}
              surroundings={surroundings}
              resetRef={resetView}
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
            <MarksUpdater marksRef={marks} units={units} />
          </Canvas>
          <ViewerMarks marksRef={marks} legend={legend} />
        </SceneBoundary>
      ) : (
        fallback
      )}
    </div>
  );
}
