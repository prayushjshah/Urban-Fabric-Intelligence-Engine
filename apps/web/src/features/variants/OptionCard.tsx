import { useQuery } from '@tanstack/react-query';
import type { KeyboardEvent } from 'react';
import type { MultiPolygon } from '@pingala/schema';
import { api, type OptionSummary, type Polygon } from '@/api';
import { PlanFallback } from '@/viewer/PlanFallback';
import { beyondBaseline, optionName, rulesText, score, SUB_SCORES, intensityText } from './format';

/** Small figure-ground plan of an option (decorative; the card's name carries the facts). */
function OptionThumb({
  variantId,
  boundary,
}: {
  variantId: string;
  boundary: Polygon | MultiPolygon | null;
}) {
  const variant = useQuery({
    queryKey: ['variant', variantId],
    queryFn: () => api.getVariant(variantId),
    staleTime: Infinity,
  });
  return (
    <div className="option-card__thumb" aria-hidden="true">
      {variant.data ? (
        <PlanFallback variant={variant.data} boundary={boundary} stage={8} selectedId={null} />
      ) : null}
    </div>
  );
}

/**
 * One option in the gallery listbox: overall score, three sub-scores, the headline facts and
 * whether it keeps every rule. Selecting toggles it for Compare / Use.
 */
export function OptionCard({
  option,
  selected,
  current,
  thumbnail,
  boundary,
  onToggle,
}: {
  option: OptionSummary;
  selected: boolean;
  current: boolean;
  thumbnail: boolean;
  boundary: Polygon | MultiPolygon | null;
  onToggle: () => void;
}) {
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === ' ' || event.key === 'Enter') {
      event.preventDefault();
      onToggle();
    }
  };
  return (
    <div
      role="option"
      aria-selected={selected}
      aria-label={optionName(option, current)}
      data-roving-item=""
      data-option-id={option.variant_id}
      tabIndex={-1}
      className={[
        'option-card',
        thumbnail ? 'option-card--full' : 'option-card--compact',
        selected ? 'is-selected' : '',
        option.passed ? '' : 'is-breaking',
      ]
        .filter(Boolean)
        .join(' ')}
      onClick={onToggle}
      onKeyDown={onKeyDown}
    >
      {thumbnail ? <OptionThumb variantId={option.variant_id} boundary={boundary} /> : null}
      <div className="option-card__body" aria-hidden="true">
        <div className="option-card__head">
          <span className="option-card__check" />
          <span className="option-card__name">{option.label}</span>
          {current ? <span className="option-card__tag">Current</span> : null}
          {!option.passed ? (
            <span className="option-card__tag option-card__tag--warning">{rulesText(option)}</span>
          ) : beyondBaseline(option) ? (
            // Explore mode: reported against the code, not applied (a note, not a failure)
            <span className="option-card__tag option-card__tag--baseline">{rulesText(option)}</span>
          ) : null}
          <span className="option-card__overall">
            <span className="option-card__score">{score(option.scores.overall)}</span>
            <span className="option-card__score-label">overall</span>
          </span>
        </div>
        <div className="option-card__meters">
          {SUB_SCORES.map((s) => (
            <div key={s.key} className="option-card__meter">
              <span className="option-card__meter-label">{s.label}</span>
              <span className="option-card__bar">
                <span style={{ width: `${score(option.scores[s.key])}%` }} />
              </span>
              <span className="option-card__meter-value">{score(option.scores[s.key])}</span>
            </div>
          ))}
        </div>
        <p className="option-card__facts">
          {intensityText(option)} · Open space {score(option.open_space_ratio)}%
        </p>
      </div>
    </div>
  );
}
