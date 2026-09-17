import { useId } from 'react';
import { RovingGroup } from './RovingGroup';

export interface SegmentOption<T extends string> {
  value: T;
  label: string;
}

export interface SegmentedControlProps<T extends string> {
  label: string;
  value: T;
  options: readonly SegmentOption<T>[];
  onChange: (value: T) => void;
  /**
   * Standalone controls manage their own roving focus (one tab stop, arrows select).
   * Set to false when several controls share a parent `RovingGroup`.
   */
  standalone?: boolean;
  disabled?: boolean;
}

/** Single-choice segmented control with radio semantics. */
export function SegmentedControl<T extends string>({
  label,
  value,
  options,
  onChange,
  standalone = true,
  disabled = false,
}: SegmentedControlProps<T>) {
  const labelId = useId();
  const segments = options.map((option) => {
    const checked = option.value === value;
    return (
      <button
        key={option.value}
        type="button"
        role="radio"
        aria-checked={checked}
        aria-disabled={disabled || undefined}
        data-roving-item=""
        className={`ds-segmented__option${checked ? ' is-checked' : ''}`}
        onClick={() => {
          if (!disabled && !checked) onChange(option.value);
        }}
      >
        {option.label}
      </button>
    );
  });

  return (
    <div className="ds-segmented">
      <span id={labelId} className="ds-segmented__label">
        {label}
      </span>
      {standalone ? (
        <RovingGroup
          role="radiogroup"
          label={label}
          aria-labelledby={labelId}
          selectOnFocus
          className="ds-segmented__track"
        >
          {segments}
        </RovingGroup>
      ) : (
        <div role="radiogroup" aria-labelledby={labelId} className="ds-segmented__track">
          {segments}
        </div>
      )}
    </div>
  );
}
