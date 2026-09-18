/**
 * Shared camera for side-by-side 3D views (US4 compare): orbiting one view moves the others.
 * Views on the same site share a local origin, so one pose fits all of them.
 */

export interface CameraPose {
  position: [number, number, number];
  target: [number, number, number];
}

type Listener = (pose: CameraPose, source: symbol) => void;

export interface CameraSync {
  /** The latest pose, for views that mount after the others moved. */
  readonly pose: CameraPose | null;
  publish(pose: CameraPose, source: symbol): void;
  subscribe(listener: Listener): () => void;
}

export function createCameraSync(): CameraSync {
  const listeners = new Set<Listener>();
  let pose: CameraPose | null = null;
  return {
    get pose() {
      return pose;
    },
    publish(next, source) {
      pose = next;
      listeners.forEach((listener) => listener(next, source));
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
  };
}
