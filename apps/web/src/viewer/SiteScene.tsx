import { Edges, OrbitControls } from '@react-three/drei';
import { useFrame, useThree, type ThreeEvent } from '@react-three/fiber';
import { useEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import type { DesignVariant, MultiPolygon, Polygon } from '@pingala/schema';
import {
  originOf,
  ribbon,
  signedArea,
  toLocalRing,
  verticalExtent,
  type Origin,
  type Ring,
} from './geometry';
import type { CameraPose, CameraSync } from './cameraSync';
import type { SceneColors } from './useSceneColors';

export interface SiteSceneProps {
  variant: DesignVariant;
  boundary?: Polygon | MultiPolygon | null;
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
  onSelect?: (id: string | null, point?: { x: number; y: number }) => void;
}

/** The part of drei's OrbitControls this scene uses. */
interface Controls {
  target: THREE.Vector3;
  update: () => void;
  addEventListener: (type: 'change', listener: () => void) => void;
  removeEventListener: (type: 'change', listener: () => void) => void;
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

function shapeFrom(ring: Ring): THREE.Shape {
  const pts = signedArea(ring) < 0 ? [...ring].reverse() : ring;
  return new THREE.Shape(pts.map(([x, y]) => new THREE.Vector2(x, y)));
}

const FLAT = new THREE.Euler(-Math.PI / 2, 0, 0);

function Building({
  id,
  shape,
  base,
  height,
  color,
  showEdges,
  edgeColor,
  reducedMotion,
  interactive,
  onSelect,
}: {
  id: string;
  shape: THREE.Shape;
  /** Metres above ground where the building starts (the top of its podium). */
  base: number;
  /** Extruded height from `base` up. */
  height: number;
  color: string;
  showEdges: boolean;
  edgeColor: string;
  reducedMotion: boolean;
  interactive: boolean;
  onSelect?: SiteSceneProps['onSelect'];
}) {
  const mesh = useRef<THREE.Mesh>(null);
  const invalidate = useThree((s) => s.invalidate);
  const geometry = useMemo(
    () => new THREE.ExtrudeGeometry(shape, { depth: 1, bevelEnabled: false }),
    [shape],
  );
  const grown = useRef(reducedMotion ? 1 : 0);

  useFrame((_, delta) => {
    const m = mesh.current;
    if (!m) return;
    if (grown.current < 1) {
      // ≤ 200 ms growth per building (motion budget)
      grown.current = Math.min(1, grown.current + delta / 0.2);
      invalidate();
    }
    m.scale.z = Math.max(0.001, height * grown.current);
  });

  return (
    <mesh
      ref={mesh}
      geometry={geometry}
      rotation={FLAT}
      position={[0, base, 0]}
      scale={[1, 1, reducedMotion ? Math.max(0.001, height) : 0.001]}
      castShadow
      receiveShadow
      userData={{ id }}
      onClick={
        interactive
          ? (e: ThreeEvent<MouseEvent>) => {
              e.stopPropagation();
              onSelect?.(id, { x: e.nativeEvent.offsetX, y: e.nativeEvent.offsetY });
            }
          : undefined
      }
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
      <meshStandardMaterial color={color} roughness={0.92} metalness={0} />
      {showEdges ? <Edges threshold={20} color={edgeColor} /> : null}
    </mesh>
  );
}

function FlatShape({ ring, y, color }: { ring: Ring; y: number; color: string }) {
  const geometry = useMemo(() => new THREE.ShapeGeometry(shapeFrom(ring)), [ring]);
  return (
    <mesh geometry={geometry} rotation={FLAT} position={[0, y, 0]} receiveShadow>
      <meshStandardMaterial color={color} roughness={1} />
    </mesh>
  );
}

function Roads({
  variant,
  origin,
  color,
}: {
  variant: DesignVariant;
  origin: Origin;
  color: string;
}) {
  const geometry = useMemo(() => {
    const flat: number[] = [];
    for (const edge of variant.network.edges) {
      flat.push(...ribbon(edge.geometry.coordinates, edge.row_width_m, origin));
    }
    const positions = new Float32Array((flat.length / 2) * 3);
    for (let i = 0, j = 0; i < flat.length; i += 2, j += 3) {
      positions[j] = flat[i] ?? 0;
      positions[j + 1] = 0.08;
      positions[j + 2] = -(flat[i + 1] ?? 0);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    g.computeVertexNormals();
    return g;
  }, [variant, origin]);
  return (
    <mesh geometry={geometry} receiveShadow>
      <meshStandardMaterial color={color} roughness={1} side={THREE.DoubleSide} />
    </mesh>
  );
}

function Trees({ rings, color }: { rings: Ring[]; color: string }) {
  const points = useMemo(() => {
    const out: [number, number][] = [];
    for (const ring of rings) {
      for (let i = 0; i < ring.length; i++) {
        const a = ring[i];
        const b = ring[(i + 1) % ring.length];
        if (!a || !b) continue;
        const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
        const n = Math.floor(len / 14);
        for (let k = 1; k < n; k++) {
          const t = k / n;
          out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
        }
      }
    }
    return out;
  }, [rings]);
  const tree = useMemo(() => new THREE.Color(color).multiplyScalar(0.78), [color]);
  return (
    <group>
      {points.map(([x, y], i) => (
        <mesh key={i} position={[x, 4.5, -y]} castShadow>
          <sphereGeometry args={[3.2, 12, 10]} />
          <meshStandardMaterial color={tree} roughness={1} />
        </mesh>
      ))}
    </group>
  );
}

export function SiteScene({
  variant,
  boundary,
  stage,
  selectedId,
  lockedIds,
  interactive,
  orbit = false,
  sync = null,
  reducedMotion,
  colors,
  onSelect,
}: SiteSceneProps) {
  const origin = useMemo(() => originOf(variant, boundary), [variant, boundary]);

  const siteRing = useMemo<Ring | null>(() => {
    if (boundary?.type === 'Polygon') return toLocalRing(boundary.coordinates[0], origin);
    return null;
  }, [boundary, origin]);

  const blocks = useMemo(
    () =>
      variant.blocks.map((b) => ({
        id: b.id,
        ring: toLocalRing(b.geometry.coordinates[0], origin),
      })),
    [variant, origin],
  );
  const openSpaces = useMemo(
    () =>
      variant.open_spaces.map((o) => ({
        id: o.id,
        ring: toLocalRing(o.geometry.coordinates[0], origin),
      })),
    [variant, origin],
  );
  const buildings = useMemo(
    () =>
      variant.buildings.map((b) => {
        // RFC-0007: a tower stands on its podium; height_m is above ground and includes the base.
        const extent = verticalExtent(b);
        return {
          id: b.id,
          base: extent.bottom,
          height: extent.depth,
          podium: b.structure === 'podium',
          shape: shapeFrom(toLocalRing(b.footprint.coordinates[0], origin)),
        };
      }),
    [variant, origin],
  );

  const extent = useMemo(() => {
    const xs = blocks.flatMap((b) => b.ring.map((p) => Math.abs(p[0])));
    const ys = blocks.flatMap((b) => b.ring.map((p) => Math.abs(p[1])));
    return Math.max(120, ...xs, ...ys);
  }, [blocks]);

  return (
    <>
      <color attach="background" args={[colors.scene]} />
      <fog attach="fog" args={[colors.scene, extent * 3, extent * 7]} />
      <hemisphereLight args={['#ffffff', colors.scene, 0.9]} />
      <directionalLight
        position={[-extent * 0.8, extent * 1.4, extent * 0.9]}
        intensity={1.6}
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-bias={-0.0004}
        shadow-camera-left={-extent * 1.4}
        shadow-camera-right={extent * 1.4}
        shadow-camera-top={extent * 1.4}
        shadow-camera-bottom={-extent * 1.4}
        shadow-camera-far={extent * 6}
      />

      <mesh rotation={FLAT} position={[0, -0.05, 0]} receiveShadow>
        <planeGeometry args={[extent * 12, extent * 12]} />
        <meshStandardMaterial color={colors.scene} roughness={1} />
      </mesh>
      {siteRing ? <FlatShape ring={siteRing} y={0} color={colors.ground} /> : null}

      {stage >= 1 ? <Roads variant={variant} origin={origin} color={colors.road} /> : null}
      {stage >= 2
        ? openSpaces.map((o) => (
            <FlatShape key={o.id} ring={o.ring} y={0.12} color={colors.openSpace} />
          ))
        : null}
      {stage >= 3
        ? blocks.map((b) => <FlatShape key={b.id} ring={b.ring} y={0.04} color={colors.ground} />)
        : null}
      {stage >= 4
        ? buildings.map((b) => (
            <Building
              key={b.id}
              id={b.id}
              shape={b.shape}
              base={b.base}
              height={b.height}
              color={
                b.id === selectedId
                  ? colors.accent
                  : lockedIds.includes(b.id)
                    ? colors.locked
                    : b.podium
                      ? colors.podium
                      : colors.massing
              }
              showEdges={stage >= 6}
              edgeColor={colors.edge}
              reducedMotion={reducedMotion}
              interactive={interactive}
              {...(onSelect ? { onSelect } : {})}
            />
          ))
        : null}
      {stage >= 7 ? <Trees rings={openSpaces.map((o) => o.ring)} color={colors.openSpace} /> : null}

      <OrbitControls
        makeDefault
        enableDamping={!reducedMotion}
        maxPolarAngle={Math.PI * 0.46}
        minDistance={extent * 0.3}
        maxDistance={extent * 5}
        enabled={interactive || orbit}
      />
      {sync ? <CameraSyncer sync={sync} /> : null}
    </>
  );
}
