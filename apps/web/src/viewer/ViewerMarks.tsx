import { useFrame } from '@react-three/fiber';
import { useRef } from 'react';
import type * as THREE from 'three';
import type { RefObject } from 'react';
import { scaleFor } from './marks';

/**
 * Quiet map furniture over the 3D view: a north arrow that turns with the camera, a scale bar
 * for the distance at the centre of the view, and a small key for the building colours. Not
 * controls — decorative (aria-hidden); the text summary carries the same facts.
 */

export function ViewerMarks({
  marksRef,
  legend,
}: {
  marksRef: RefObject<HTMLDivElement | null>;
  legend: { key: string; label: string; color: string }[];
}) {
  return (
    <div className="viewer-marks" aria-hidden="true" ref={marksRef}>
      <span className="viewer-marks__north">
        <svg viewBox="0 0 28 28" width="28" height="28" focusable="false">
          <text
            x="14"
            y="8.4"
            textAnchor="middle"
            fontSize="8.5"
            fontWeight="600"
            fill="currentColor"
          >
            N
          </text>
          <path d="M14 10 L17.4 18 L10.6 18 Z" fill="currentColor" />
          <path
            d="M14 26.5 L17.4 18 L10.6 18 Z"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.1"
            strokeLinejoin="round"
          />
        </svg>
      </span>
      <span className="viewer-marks__scale">
        <span className="viewer-marks__bar" />
        <span className="viewer-marks__label" />
      </span>
      {legend.length > 1 ? (
        <span className="viewer-marks__legend">
          {legend.map((item) => (
            <span key={item.key} className="viewer-marks__key">
              <span className="viewer-marks__swatch" style={{ background: item.color }} />
              {item.label}
            </span>
          ))}
        </span>
      ) : null}
    </div>
  );
}

/** Inside the canvas: updates the marks each rendered frame without React re-renders. */
export function MarksUpdater({
  marksRef,
  units,
}: {
  marksRef: RefObject<HTMLDivElement | null>;
  units: 'metric' | 'imperial';
}) {
  const last = useRef({ heading: NaN, px: NaN, text: '' });
  useFrame((state) => {
    const root = marksRef.current;
    if (!root) return;
    if (!root.dataset.ready) root.dataset.ready = 'true';
    const camera = state.camera as THREE.PerspectiveCamera;
    const controls = state.controls as unknown as { target?: THREE.Vector3 } | null;
    const target = controls?.target;
    if (!target) return;
    const fx = target.x - camera.position.x;
    const fz = target.z - camera.position.z;
    // Heading of the view: 0 when looking north (-z), 90° when looking east (+x).
    const heading = Math.round((Math.atan2(fx, -fz) * 180) / Math.PI);
    const north = root.querySelector<HTMLElement>('.viewer-marks__north');
    if (heading !== last.current.heading && north) {
      north.style.transform = `rotate(${-heading}deg)`;
      last.current.heading = heading;
    }
    const distance = camera.position.distanceTo(target);
    const height = state.size.height || 1;
    const mpp = (2 * distance * Math.tan((camera.fov * Math.PI) / 360)) / height;
    const { px, text } = scaleFor(mpp, units);
    const bar = root.querySelector<HTMLElement>('.viewer-marks__bar');
    if (px !== last.current.px && bar) {
      bar.style.width = `${px}px`;
      last.current.px = px;
    }
    const label = root.querySelector<HTMLElement>('.viewer-marks__label');
    if (text !== last.current.text && label) {
      label.textContent = text;
      last.current.text = text;
    }
  });
  return null;
}
