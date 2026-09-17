/** The eight generation stages, in plain language (ui-disclosure.md: no jargon). */
export const GENERATION_STAGES = [
  'Laying out streets…',
  'Placing squares and landmarks…',
  'Dividing blocks into plots…',
  'Shaping buildings…',
  'Setting street edges…',
  'Detailing facades…',
  'Adding open space and paths…',
  'Allocating parking…',
] as const;

export const STAGE_COUNT = GENERATION_STAGES.length;

export function stageLabel(stage: number): string {
  const index = Math.min(Math.max(stage, 1), STAGE_COUNT) - 1;
  return GENERATION_STAGES[index] ?? GENERATION_STAGES[0];
}
