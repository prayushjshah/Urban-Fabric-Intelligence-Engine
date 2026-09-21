import { Line, OrbitControls } from '@react-three/drei';
import { useFrame, useThree, type ThreeEvent } from '@react-three/fiber';
import { useEffect, useLayoutEffect, useMemo, useRef, type MutableRefObject } from 'react';
import * as THREE from 'three';
import type { DesignVariant, MultiPolygon, Polygon, SiteContext } from '@pingala/schema';
import {
  boundsOf,
  originOf,
  toLocalRing,
  verticalExtent,
  ZERO,
  type Bounds,
  type Ring,
} from './geometry';
import type { CameraPose, CameraSync } from './cameraSync';
import { direction, homePose, SUN_AZIMUTH, SUN_ELEVATION } from './framing';
import { buildPrisms, paintPrisms, prismGeometry, type PrismItem } from './massing';
import { flatGeometry, stripTriangles, type Strip } from './roads';
import { BASE_CANOPY_M, designTrees, placeTrees, segmentRects } from './trees';
import type { SceneColors } from './useSceneColors';

export type SiteSurroundings = SiteContext['context'];

export interface SiteSceneProps {
  variant: DesignVariant;
  boundary?: Polygon | MultiPolygon | null;
  /** Existing surroundings from the site context: neighbours, adjacent roads, trees. */
  surroundings?: SiteSurroundings | null;
  /** 0–8: how far generation has progressed (8 = complete). */
  stage: number;
  selectedId: string | null;
  lockedIds: readonly string[];
  interactive: boolean;
  /** Orbit with the pointer without picking buildings (compare views). */
  orbit?: boolean;
  /** Share the camera with other views (compare views). */
  sync?: CameraSync | null;
  reducedMotion: boolean;
  colors: SceneColors;
  /** Set by the scene: animates the camera back to the default view. */
  resetRef?: MutableRefObject<(() => void) | null>;
  onSelect?: (id: string | null, point?: { x: number; y: number }) => void;
}

/** The part of drei's OrbitControls this scene uses. */
interface Controls {
  target: THREE.Vector3;
  update: () => void;
  addEventListener: (type: 'change' | 'start', listener: () => void) => void;
  removeEventListener: (type: 'change' | 'start', listener: () => void) => void;
}

/** Keeps this view's camera in step with the other views sharing `sync`. */
function CameraSyncer({ sync }: { sync: CameraSync }) {
  const camera = useThree((s) => s.camera);
  const controls = useThree((s) => s.controls) as unknown as Controls | null;
  const invalidate = useThree((s) => s.invalidate);
  const id = useMemo(() => Symbol('view'), []);
  const applying = useRef(false);

  useEffect(() => {
    if (!controls) return;
    const apply = (pose: CameraPose) => {
      applying.current = true;
      camera.position.set(...pose.position);
      controls.target.set(...pose.target);
      controls.update();
      applying.current = false;
      invalidate();
    };
    if (sync.pose) apply(sync.pose);
    const unsubscribe = sync.subscribe((pose, source) => {
      if (source !== id) apply(pose);
    });
    const onChange = () => {
      if (applying.current) return;
      sync.publish(
        {
          position: camera.position.toArray() as CameraPose['position'],
          target: controls.target.toArray() as CameraPose['target'],
        },
        id,
      );
    };
    controls.addEventListener('change', onChange);
    return () => {
      unsubscribe();
      controls.removeEventListener('change', onChange);
    };
  }, [camera, controls, sync, id, invalidate]);
  return null;
}

const ease = (t: number) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2);

/**
 * Frames the site on first show (unless a shared camera already has a pose), keeps it framed as
 * the view resizes until the user moves the camera, and animates back to that view on reset.
 * Also fits the clipping planes to the site so thin layers never flicker, and keeps the distance
 * fog just beyond the site however far the camera is.
 */
function HomeCamera({
  bounds,
  tallest,
  sync,
  reducedMotion,
  resetRef,
}: {
  bounds: Bounds;
  tallest: number;
  sync: CameraSync | null;
  reducedMotion: boolean;
  resetRef?: MutableRefObject<(() => void) | null> | undefined;
}) {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera;
  const controls = useThree((s) => s.controls) as unknown as Controls | null;
  const size = useThree((s) => s.size);
  const invalidate = useThree((s) => s.invalidate);
  const framed = useRef(false);
  const moved = useRef(false);
  const flight = useRef<{ from: CameraPose; to: CameraPose; t: number } | null>(null);

  const get = useThree((s) => s.get);
  const radius = Math.hypot(bounds.maxX - bounds.minX, bounds.maxY - bounds.minY) / 2;
  useLayoutEffect(() => {
    const cam = get().camera as THREE.PerspectiveCamera;
    cam.near = Math.max(0.5, radius * 0.01);
    cam.far = Math.max(2000, radius * 40);
    cam.updateProjectionMatrix();
  }, [get, radius]);

  useEffect(() => {
    if (!controls) return;
    const onStart = () => {
      moved.current = true;
      flight.current = null;
    };
    controls.addEventListener('start', onStart);
    // A shared camera moved by any view is no longer the default framing.
    const unsubscribe = sync?.subscribe(() => {
      moved.current = true;
    });
    return () => {
      controls.removeEventListener('start', onStart);
      unsubscribe?.();
    };
  }, [controls, sync]);

  useLayoutEffect(() => {
    if (!controls || moved.current) return;
    if (!framed.current && sync?.pose) {
      // Another view already set the shared camera: follow it.
      framed.current = true;
      moved.current = true;
      return;
    }
    framed.current = true;
    const pose = homePose(bounds, camera.fov, size.width / Math.max(1, size.height), tallest);
    camera.position.set(...pose.position);
    controls.target.set(...pose.target);
    controls.update();
    invalidate();
  }, [bounds, camera, controls, invalidate, size, sync, tallest]);

  useEffect(() => {
    if (!resetRef) return;
    resetRef.current = () => {
      if (!controls) return;
      const to = homePose(bounds, camera.fov, size.width / Math.max(1, size.height), tallest);
      if (reducedMotion) {
        camera.position.set(...to.position);
        controls.target.set(...to.target);
        controls.update();
        moved.current = false;
        invalidate();
        return;
      }
      flight.current = {
        from: {
          position: camera.position.toArray() as CameraPose['position'],
          target: controls.target.toArray() as CameraPose['target'],
        },
        to,
        t: 0,
      };
      invalidate();
    };
    return () => {
      resetRef.current = null;
    };
  }, [bounds, camera, controls, invalidate, reducedMotion, resetRef, size, tallest]);

  useFrame((state, delta) => {
    const fog = state.scene.fog;
    if (fog instanceof THREE.Fog && controls) {
      const d = state.camera.position.distanceTo(controls.target);
      fog.near = d + radius * 0.9;
      fog.far = d + radius * 6;
    }
    const f = flight.current;
    if (!f || !controls) return;
    f.t = Math.min(1, f.t + delta / 0.6);
    const k = ease(f.t);
    camera.position.set(
      ...(f.from.position.map(
        (v, i) => v + ((f.to.position[i] ?? v) - v) * k,
      ) as CameraPose['position']),
    );
    controls.target.set(
      ...(f.from.target.map((v, i) => v + ((f.to.target[i] ?? v) - v) * k) as CameraPose['target']),
    );
    controls.update();
    if (f.t >= 1) {
      flight.current = null;
      moved.current = false;
    } else invalidate();
  });
  return null;
}

/**
 * Directional shadows only need drawing when the model changes, not while the camera orbits:
 * this halves the cost of each orbit frame on large sites.
 */
function ShadowBaker({ version }: { version: unknown }) {
  const get = useThree((s) => s.get);
  useLayoutEffect(() => {
    const { gl, invalidate } = get();
    gl.shadowMap.autoUpdate = false;
    gl.shadowMap.needsUpdate = true;
    invalidate();
  }, [get, version]);
  return null;
}

function Lights({ extent, colors }: { extent: number; colors: SceneColors }) {
  const sun = useMemo(() => direction(SUN_AZIMUTH, SUN_ELEVATION), []);
  const fill = useMemo(() => direction(SUN_AZIMUTH + 150, 25), []);
  const reach = extent * 3;
  const span = extent * 1.35;
  return (
    <>
      <hemisphereLight args={[colors.sky, colors.skyGround, colors.skyIntensity]} />
      <directionalLight
        position={[sun[0] * reach, sun[1] * reach, sun[2] * reach]}
        color={colors.sun}
        intensity={colors.sunIntensity}
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-radius={4}
        shadow-bias={-0.0004}
        shadow-normalBias={0.15}
        shadow-camera-left={-span}
        shadow-camera-right={span}
        shadow-camera-top={span}
        shadow-camera-bottom={-span}
        shadow-camera-near={1}
        shadow-camera-far={reach * 2}
      />
      <directionalLight
        position={[fill[0] * reach, fill[1] * reach, fill[2] * reach]}
        color={colors.sky}
        intensity={colors.fillIntensity}
      />
    </>
  );
}

const FLAT = new THREE.Euler(-Math.PI / 2, 0, 0);

function shapeOf(rings: Ring[]): THREE.Shape | null {
  const [outer, ...holes] = rings;
  if (!outer || outer.length < 3) return null;
  const shape = new THREE.Shape(outer.map(([x, y]) => new THREE.Vector2(x, y)));
  for (const h of holes)
    shape.holes.push(new THREE.Path(h.map(([x, y]) => new THREE.Vector2(x, y))));
  return shape;
}

/** A flat polygon lying on the ground at height `y`. */
function Plate({
  rings,
  y,
  color,
  offset = 0,
}: {
  rings: Ring[];
  y: number;
  color: string;
  offset?: number;
}) {
  const geometry = useMemo(() => {
    const shape = shapeOf(rings);
    return shape ? new THREE.ShapeGeometry(shape) : null;
  }, [rings]);
  useEffect(() => () => geometry?.dispose(), [geometry]);
  if (!geometry) return null;
  return (
    <mesh geometry={geometry} rotation={FLAT} position={[0, y, 0]} receiveShadow>
      <meshStandardMaterial
        color={color}
        roughness={1}
        polygonOffset={offset !== 0}
        polygonOffsetFactor={offset}
        polygonOffsetUnits={offset}
      />
    </mesh>
  );
}

/** A flat surface from plan triangles (roads). */
function Surface({
  triangles,
  y,
  color,
  offset,
}: {
  triangles: number[];
  y: number;
  color: string;
  offset: number;
}) {
  const geometry = useMemo(() => flatGeometry(triangles, y), [triangles, y]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  if (!triangles.length) return null;
  return (
    <mesh geometry={geometry} receiveShadow>
      <meshStandardMaterial
        color={color}
        roughness={1}
        polygonOffset
        polygonOffsetFactor={offset}
        polygonOffsetUnits={offset}
      />
    </mesh>
  );
}

/** Merged, vertex-coloured prisms (slabs or buildings) in one draw call. */
function Prisms({
  items,
  colorOf,
  castShadow = true,
  occlusion = 0,
  band = 0,
  roughness = 0.9,
  flatten,
}: {
  items: PrismItem[];
  colorOf: (index: number) => THREE.Color;
  castShadow?: boolean;
  occlusion?: number;
  band?: number;
  roughness?: number;
  /** Lift the shadowed faces towards this colour: lower contrast for background context. */
  flatten?: { color: string; amount: number };
}) {
  const build = useMemo(
    () => buildPrisms(items, { occlusion, occlusionBand: band }),
    [items, occlusion, band],
  );
  const geometry = useMemo(
    () => prismGeometry(build, paintPrisms(build, colorOf)),
    [build, colorOf],
  );
  useEffect(() => () => geometry.dispose(), [geometry]);
  if (!build.positions.length) return null;
  return (
    <mesh geometry={geometry} castShadow={castShadow} receiveShadow>
      <meshStandardMaterial
        vertexColors
        roughness={roughness}
        metalness={0}
        {...(flatten ? { emissive: flatten.color, emissiveIntensity: flatten.amount } : {})}
      />
    </mesh>
  );
}

const USE_ORDER = ['residential', 'mixed', 'commercial', 'civic', 'parking'] as const;

interface ProposedBuilding {
  id: string;
  use: DesignVariant['buildings'][number]['use'];
  podium: boolean;
  item: PrismItem;
}

/**
 * The proposed buildings: one merged mesh (colour by use, podiums in the parking tone), soft edge
 * lines, picking by triangle, and a ≤ 200 ms growth when they first appear.
 */
function Massing({
  buildings,
  colors,
  selectedId,
  lockedIds,
  showEdges,
  reducedMotion,
  interactive,
  onSelect,
}: {
  buildings: ProposedBuilding[];
  colors: SceneColors;
  selectedId: string | null;
  lockedIds: readonly string[];
  showEdges: boolean;
  reducedMotion: boolean;
  interactive: boolean;
  onSelect?: SiteSceneProps['onSelect'];
}) {
  const group = useRef<THREE.Group>(null);
  const invalidate = useThree((s) => s.invalidate);
  const grown = useRef(reducedMotion ? 1 : 0);

  const build = useMemo(
    () =>
      buildPrisms(
        buildings.map((b) => b.item),
        { occlusion: colors.occlusion, occlusionBand: 3.5, edges: true },
      ),
    [buildings, colors.occlusion],
  );
  const geometry = useMemo(
    () => prismGeometry(build, new Float32Array(build.owner.length * 3)),
    [build],
  );
  useEffect(() => () => geometry.dispose(), [geometry]);
  const edgePoints = useMemo(() => Array.from(build.edges), [build]);

  // Colours: use tint, podium tone, then locked and selected on top.
  useLayoutEffect(() => {
    const palette = Object.fromEntries(
      USE_ORDER.map((u) => [u, new THREE.Color(colors.use[u])]),
    ) as Record<(typeof USE_ORDER)[number], THREE.Color>;
    const accent = new THREE.Color(colors.accent);
    const locked = new THREE.Color(colors.locked);
    const lockedSet = new Set(lockedIds);
    const attr = geometry.getAttribute('color') as THREE.BufferAttribute;
    paintPrisms(
      build,
      (i) => {
        const b = buildings[i];
        if (!b) return palette.residential;
        if (b.id === selectedId) return accent;
        if (lockedSet.has(b.id)) return locked;
        return b.podium ? palette.parking : palette[b.use];
      },
      attr.array as Float32Array,
    );
    attr.needsUpdate = true;
    invalidate();
  }, [build, buildings, colors, geometry, invalidate, lockedIds, selectedId]);

  useFrame((state, delta) => {
    const g = group.current;
    if (!g) return;
    if (grown.current < 1) {
      // ≤ 200 ms growth (motion budget); shadows follow the growing model.
      grown.current = Math.min(1, grown.current + delta / 0.2);
      state.gl.shadowMap.needsUpdate = true;
      state.invalidate();
    }
    g.scale.setY(Math.max(0.001, grown.current));
  });

  const pick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    const face = e.faceIndex ?? -1;
    const owner = face >= 0 ? build.owner[face * 3] : undefined;
    const id = owner !== undefined ? buildings[owner]?.id : undefined;
    if (id) onSelect?.(id, { x: e.nativeEvent.offsetX, y: e.nativeEvent.offsetY });
  };

  return (
    <group ref={group} scale={[1, reducedMotion ? 1 : 0.001, 1]}>
      <mesh
        geometry={geometry}
        castShadow
        receiveShadow
        onClick={interactive ? pick : undefined}
        onPointerOver={
          interactive
            ? (e: ThreeEvent<PointerEvent>) => {
                e.stopPropagation();
                document.body.style.cursor = 'pointer';
              }
            : undefined
        }
        onPointerOut={interactive ? () => (document.body.style.cursor = '') : undefined}
      >
        <meshStandardMaterial
          vertexColors
          roughness={0.88}
          metalness={0}
          polygonOffset
          polygonOffsetFactor={1}
          polygonOffsetUnits={1}
        />
      </mesh>
      {showEdges && edgePoints.length ? (
        <Line
          segments
          points={edgePoints}
          color={colors.edge}
          lineWidth={1}
          transparent
          opacity={colors.edgeOpacity}
          depthWrite={false}
          raycast={() => null}
        />
      ) : null}
    </group>
  );
}

// A dodecahedron reads as a soft, faceted canopy at 36 triangles.
const CANOPY = new THREE.DodecahedronGeometry(1, 0);
const TRUNK = new THREE.CylinderGeometry(0.16, 0.24, 1, 5).translate(0, 0.5, 0);

/** Low-poly street and park trees, instanced (two draw calls for any number of trees). */
function Trees({ trees, colors }: { trees: ReturnType<typeof placeTrees>; colors: SceneColors }) {
  const canopies = useRef<THREE.InstancedMesh>(null);
  const trunks = useRef<THREE.InstancedMesh>(null);
  const invalidate = useThree((s) => s.invalidate);
  useLayoutEffect(() => {
    const c = canopies.current;
    const t = trunks.current;
    if (!c || !t) return;
    const m = new THREE.Matrix4();
    const q = new THREE.Quaternion();
    const base = new THREE.Color(colors.canopy);
    const tinted = new THREE.Color();
    trees.forEach((tree, i) => {
      const s = tree.scale;
      const r = BASE_CANOPY_M * s;
      m.compose(
        new THREE.Vector3(tree.x, 3.4 * s + r * 0.7, -tree.y),
        q,
        new THREE.Vector3(r, r * 0.92, r),
      );
      c.setMatrixAt(i, m);
      tinted.copy(base).offsetHSL(tree.tint * 0.025, 0, tree.tint * 0.035);
      c.setColorAt(i, tinted);
      m.compose(new THREE.Vector3(tree.x, 0, -tree.y), q, new THREE.Vector3(s, 3.6 * s, s));
      t.setMatrixAt(i, m);
    });
    c.instanceMatrix.needsUpdate = true;
    if (c.instanceColor) c.instanceColor.needsUpdate = true;
    t.instanceMatrix.needsUpdate = true;
    c.computeBoundingSphere();
    t.computeBoundingSphere();
    invalidate();
  }, [trees, colors, invalidate]);
  if (!trees.length) return null;
  return (
    <>
      <instancedMesh
        key={`c${trees.length}`}
        ref={canopies}
        args={[CANOPY, undefined, trees.length]}
        castShadow
        receiveShadow
      >
        <meshStandardMaterial flatShading roughness={0.95} color="#ffffff" />
      </instancedMesh>
      <instancedMesh
        key={`t${trees.length}`}
        ref={trunks}
        args={[TRUNK, undefined, trees.length]}
        castShadow
      >
        <meshStandardMaterial roughness={1} color={colors.trunk} />
      </instancedMesh>
    </>
  );
}

const rings = (polygon: Polygon, origin: { x: number; y: number }): Ring[] =>
  polygon.coordinates.map((r) => toLocalRing(r, origin));

const lineOf = (coords: readonly (readonly number[])[], origin: { x: number; y: number }): Ring =>
  coords.map((p) => [(p[0] ?? 0) - origin.x, (p[1] ?? 0) - origin.y]);

export function SiteScene({
  variant,
  boundary,
  surroundings = null,
  stage,
  selectedId,
  lockedIds,
  interactive,
  orbit = false,
  sync = null,
  reducedMotion,
  colors,
  resetRef,
  onSelect,
}: SiteSceneProps) {
  const origin = useMemo(() => originOf(variant, boundary), [variant, boundary]);

  const siteRings = useMemo<Ring[][]>(() => {
    if (boundary?.type === 'Polygon') return [rings(boundary, origin)];
    if (boundary?.type === 'MultiPolygon')
      return boundary.coordinates.map((p) => p.map((r) => toLocalRing(r, origin)));
    return [];
  }, [boundary, origin]);

  const blocks = useMemo(
    () => variant.blocks.map((b) => ({ id: b.id, rings: rings(b.geometry, origin) })),
    [variant, origin],
  );

  const bounds = useMemo<Bounds>(() => {
    const pts = siteRings.length
      ? siteRings.flatMap((p) => p[0] ?? [])
      : blocks.length
        ? blocks.flatMap((b) => b.rings[0] ?? [])
        : variant.buildings.flatMap((b) => toLocalRing(b.footprint.coordinates[0], origin));
    const b = boundsOf(pts);
    return Number.isFinite(b.minX) ? b : { minX: -100, minY: -100, maxX: 100, maxY: 100 };
  }, [siteRings, blocks, variant, origin]);

  const extent = Math.max(
    120,
    Math.abs(bounds.minX),
    Math.abs(bounds.maxX),
    Math.abs(bounds.minY),
    Math.abs(bounds.maxY),
  );

  const buildings = useMemo<ProposedBuilding[]>(
    () =>
      variant.buildings.map((b) => {
        // RFC-0007: a tower stands on its podium; height_m is above ground and includes the base.
        const v = verticalExtent(b);
        return {
          id: b.id,
          use: b.use,
          podium: b.structure === 'podium',
          item: { rings: rings(b.footprint, origin), bottom: v.bottom, top: v.top },
        };
      }),
    [variant, origin],
  );
  const tallest = useMemo(() => Math.max(0, ...buildings.map((b) => b.item.top)), [buildings]);

  const blockItems = useMemo<PrismItem[]>(
    () => blocks.map((b) => ({ rings: b.rings, bottom: 0, top: 0.25 })),
    [blocks],
  );
  const blockColor = useMemo(() => {
    const c = new THREE.Color(colors.block);
    return () => c;
  }, [colors.block]);

  const parcelLines = useMemo(() => {
    const out: number[] = [];
    for (const p of variant.parcels) {
      const ring = toLocalRing(p.geometry.coordinates[0], origin);
      for (let i = 0; i < ring.length; i++) {
        const a = ring[i] ?? ZERO;
        const b = ring[(i + 1) % ring.length] ?? ZERO;
        out.push(a[0], 0.27, -a[1], b[0], 0.27, -b[1]);
      }
    }
    return new Float32Array(out);
  }, [variant, origin]);

  const spaces = useMemo(
    () =>
      variant.open_spaces.map((o) => ({
        id: o.id,
        kind: o.kind,
        ring: toLocalRing(o.geometry.coordinates[0], origin),
        item: { rings: rings(o.geometry, origin), bottom: 0, top: 0.32 } as PrismItem,
      })),
    [variant, origin],
  );
  const spaceItems = useMemo(() => spaces.map((s) => s.item), [spaces]);
  const spaceColor = useMemo(() => {
    const green = new THREE.Color(colors.openSpace);
    const paved = new THREE.Color(colors.plaza);
    const blue = new THREE.Color(colors.water);
    return (i: number) => {
      const kind = spaces[i]?.kind;
      if (kind === 'water') return blue; // mapped water kept out of the blocks (RFC-0016)
      return kind === 'plaza' || kind === 'square' ? paved : green;
    };
  }, [spaces, colors.openSpace, colors.plaza, colors.water]);

  const water = useMemo(
    () =>
      variant.attractors
        .filter((a) => a.type === 'water')
        .map((a) => lineOf([a.position.coordinates], origin)[0] ?? ZERO),
    [variant, origin],
  );

  const streets = useMemo(
    () =>
      variant.network.edges.map((e) => ({
        id: e.id,
        kind: e.class,
        line: lineOf(e.geometry.coordinates, origin),
        rowWidth: e.row_width_m,
        carriageway: e.carriageway_m,
        footpath: e.footpath_m,
      })),
    [variant, origin],
  );
  const adjacent = useMemo(
    () =>
      (surroundings?.adjacent_roads ?? []).map((r) => ({
        line: lineOf(r.geometry.coordinates, origin),
        width: r.width_m,
      })),
    [surroundings, origin],
  );
  const paving = useMemo(
    () =>
      stripTriangles([
        ...streets.map<Strip>((s) => ({ line: s.line, width: s.rowWidth })),
        ...adjacent.map<Strip>((r) => ({ line: r.line, width: r.width })),
      ]),
    [streets, adjacent],
  );
  const asphalt = useMemo(
    () =>
      stripTriangles([
        ...streets
          .filter((s) => s.kind !== 'pedestrian')
          .map<Strip>((s) => ({ line: s.line, width: Math.min(s.carriageway, s.rowWidth) })),
        ...adjacent.map<Strip>((r) => ({ line: r.line, width: r.width * 0.72 })),
      ]),
    [streets, adjacent],
  );

  const neighbours = useMemo<PrismItem[]>(
    () =>
      (surroundings?.neighbours ?? []).map((n) => ({
        rings: rings(n.footprint, origin),
        bottom: 0,
        top: Math.max(3, n.height_m ?? 9),
      })),
    [surroundings, origin],
  );
  const contextColor = useMemo(() => {
    const c = new THREE.Color(colors.context);
    return () => c;
  }, [colors.context]);

  const trees = useMemo(() => {
    const existing = (surroundings?.trees ?? []).map(
      (t) => lineOf([t.coordinates], origin)[0] ?? ZERO,
    );
    // The design's own planting (kernel stage 7) when present; otherwise seeded viewer trees.
    const planted = designTrees(variant.rules, Number(variant.seed) || 0, (x, y) => {
      const p = lineOf([[x, y]], origin)[0] ?? ZERO;
      return [p[0], p[1]];
    });
    if (planted) {
      return [...existing.map(([x, y]) => ({ x, y, scale: 1.1, tint: 0 })), ...planted];
    }
    return placeTrees({
      seed: Number(variant.seed) || 0,
      streets: streets.map((s) => ({
        id: s.id,
        line: s.line,
        rowWidth: s.rowWidth,
        footpath: s.footpath,
        kind: s.kind,
      })),
      spaces: spaces.map((s) => ({ id: s.id, ring: s.ring, kind: s.kind })),
      obstacles: [
        ...buildings.map((b) => b.item.rings[0] ?? []),
        ...neighbours.map((n) => n.rings[0] ?? []),
      ],
      roads: [
        ...streets.flatMap((s) => segmentRects(s.line, Math.min(s.carriageway, s.rowWidth) + 1)),
        ...adjacent.flatMap((r) => segmentRects(r.line, r.width * 0.72 + 1)),
      ],
      existing,
    });
  }, [
    variant.rules,
    variant.seed,
    streets,
    spaces,
    buildings,
    neighbours,
    adjacent,
    surroundings,
    origin,
  ]);

  const boundaryLines = useMemo(
    () =>
      siteRings
        .map((p) => p[0])
        .filter((r): r is Ring => !!r && r.length > 2)
        .map((r) =>
          [...r, r[0] ?? ZERO].map(([x, y]) => [x, 0.45, -y] as [number, number, number]),
        ),
    [siteRings],
  );

  return (
    <>
      <color attach="background" args={[colors.scene]} />
      <fog attach="fog" args={[colors.scene, extent * 2.6, extent * 7]} />
      <Lights extent={extent} colors={colors} />

      <mesh rotation={FLAT} position={[0, -0.06, 0]} receiveShadow>
        <planeGeometry args={[extent * 16, extent * 16]} />
        <meshStandardMaterial color={colors.ground} roughness={1} />
      </mesh>
      {siteRings.map((r, i) => (
        <Plate key={i} rings={r} y={0} color={colors.site} />
      ))}

      {neighbours.length ? (
        <Prisms
          items={neighbours}
          colorOf={contextColor}
          occlusion={colors.occlusion * 0.5}
          band={3}
          flatten={{ color: colors.context, amount: colors.theme === 'dark' ? 0.18 : 0.32 }}
        />
      ) : null}

      {stage >= 1 ? (
        <>
          <Surface triangles={paving} y={0.02} color={colors.paving} offset={-1} />
          <Surface triangles={asphalt} y={0.05} color={colors.road} offset={-2} />
        </>
      ) : null}
      {stage >= 2 ? (
        <>
          <Prisms items={spaceItems} colorOf={spaceColor} castShadow={false} roughness={1} />
          {water.map(([x, y], i) => (
            <mesh key={i} rotation={FLAT} position={[x, 0.36, -y]} receiveShadow>
              <circleGeometry args={[9, 40]} />
              <meshStandardMaterial color={colors.water} roughness={0.35} metalness={0} />
            </mesh>
          ))}
        </>
      ) : null}
      {stage >= 3 ? (
        <>
          <Prisms items={blockItems} colorOf={blockColor} castShadow={false} roughness={1} />
          {parcelLines.length ? (
            <lineSegments raycast={() => null}>
              <bufferGeometry>
                <bufferAttribute attach="attributes-position" args={[parcelLines, 3]} />
              </bufferGeometry>
              <lineBasicMaterial color={colors.parcel} transparent opacity={0.8} />
            </lineSegments>
          ) : null}
        </>
      ) : null}
      {stage >= 4 ? (
        <Massing
          buildings={buildings}
          colors={colors}
          selectedId={selectedId}
          lockedIds={lockedIds}
          showEdges={stage >= 6}
          reducedMotion={reducedMotion}
          interactive={interactive}
          {...(onSelect ? { onSelect } : {})}
        />
      ) : null}
      {stage >= 7 ? <Trees trees={trees} colors={colors} /> : null}

      {boundaryLines.map((points, i) => (
        <Line
          key={i}
          points={points}
          color={colors.boundary}
          lineWidth={1.5}
          dashed
          dashSize={6}
          gapSize={4}
          transparent
          opacity={0.9}
          raycast={() => null}
        />
      ))}

      <ShadowBaker
        version={`${stage}|${variant.id}|${variant.content_hash}|${neighbours.length}|${trees.length}|${colors.theme}`}
      />

      <OrbitControls
        makeDefault
        enableDamping={!reducedMotion}
        dampingFactor={0.08}
        rotateSpeed={0.6}
        zoomSpeed={0.8}
        maxPolarAngle={Math.PI * 0.46}
        minDistance={extent * 0.25}
        maxDistance={extent * 6}
        enabled={interactive || orbit}
      />
      <HomeCamera
        bounds={bounds}
        tallest={tallest}
        sync={sync}
        reducedMotion={reducedMotion}
        resetRef={resetRef}
      />
      {sync ? <CameraSyncer sync={sync} /> : null}
    </>
  );
}
