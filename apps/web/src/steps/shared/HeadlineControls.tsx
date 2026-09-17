import type { DesignIntent } from '@pingala/schema';
import { RovingGroup, SegmentedControl } from '@/design-system/components';
import {
  DENSITY_OPTIONS,
  HEIGHT_OPTIONS,
  STREET_OPTIONS,
  headlineOf,
  type Density,
  type Height,
  type StreetCharacter,
} from './labels';

export type HeadlineKey = 'density' | 'height' | 'street_character';

/**
 * The three headline controls (Density, Height, Street character) as one composite: a single
 * tab stop, arrow keys move between options, Enter/Space chooses.
 */
export function HeadlineControls({
  intent,
  onChange,
  disabled,
}: {
  intent: DesignIntent;
  onChange: (key: HeadlineKey, value: string) => void;
  disabled?: boolean;
}) {
  const h = headlineOf(intent);
  return (
    <RovingGroup
      role="toolbar"
      label="Headline settings"
      className="headline-controls"
      aria-orientation="horizontal"
    >
      <SegmentedControl<Density>
        label="Density"
        value={h.density}
        options={DENSITY_OPTIONS}
        onChange={(v) => onChange('density', v)}
        standalone={false}
        {...(disabled ? { disabled } : {})}
      />
      <SegmentedControl<Height>
        label="Height"
        value={h.height}
        options={HEIGHT_OPTIONS}
        onChange={(v) => onChange('height', v)}
        standalone={false}
        {...(disabled ? { disabled } : {})}
      />
      <SegmentedControl<StreetCharacter>
        label="Street character"
        value={h.street}
        options={STREET_OPTIONS}
        onChange={(v) => onChange('street_character', v)}
        standalone={false}
        {...(disabled ? { disabled } : {})}
      />
    </RovingGroup>
  );
}
