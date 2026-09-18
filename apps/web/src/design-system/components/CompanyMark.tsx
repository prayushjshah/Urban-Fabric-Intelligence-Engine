import type { CSSProperties } from 'react';
import monogramUrl from '@/assets/brand/ulm-monogram-solid.svg';
import wordmarkUrl from '@/assets/brand/urbanlm-wordmark-solid.svg';

/** viewBox width / height of the traced marks (see scripts/brand/build_brand.py). */
const ASPECT = { wordmark: 2017 / 539, monogram: 881 / 490 } as const;
const SOURCE = { wordmark: wordmarkUrl, monogram: monogramUrl } as const;

export interface CompanyMarkProps {
  /** "wordmark" = UrbanLM, "monogram" = ULM. */
  variant?: keyof typeof ASPECT;
  /** Rendered cap height in px. Keep ≥ 12 (wordmark) / 16 (monogram); see BRAND.md. */
  height?: number;
  className?: string;
}

/**
 * The UrbanLM company mark (the maker of Pingala). Quiet, never interactive: it takes the current
 * text colour through a CSS mask, so it is ink-on-light and cream-on-dark without separate files.
 */
export function CompanyMark({ variant = 'wordmark', height = 14, className }: CompanyMarkProps) {
  const style = {
    '--mark-url': `url("${SOURCE[variant]}")`,
    width: `${Math.round(height * ASPECT[variant])}px`,
    height: `${height}px`,
  } as CSSProperties;
  return (
    <span
      role="img"
      aria-label={variant === 'wordmark' ? 'UrbanLM' : 'ULM'}
      className={className ? `ds-company-mark ${className}` : 'ds-company-mark'}
      style={style}
    />
  );
}
