import type { ReviewLayer } from '../types';

/** Reviewable layers in stepper order: Streets, Buildings, Land use & plan, Code & area type. */
export const LAYERS: readonly ReviewLayer[] = ['streets', 'buildings', 'land_use', 'code'];

export const LAYER_LABELS: Record<ReviewLayer, string> = {
  streets: 'Streets',
  buildings: 'Buildings',
  land_use: 'Land use & plan',
  code: 'Code & area type',
};
