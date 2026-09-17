import type { ReviewItem } from '@/api/types';

/**
 * An item needs a validator's decision only when it carries a warning or high flag. Info flags
 * (for example "estimated") are context shown on the card; they never block "Mark layer
 * reviewed" (mirrors `BLOCKING` in services/datahub review.py).
 */
export function needsDecision(item: Pick<ReviewItem, 'flags'>): boolean {
  return item.flags.some((f) => f.severity !== 'info');
}
