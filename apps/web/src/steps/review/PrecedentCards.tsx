import * as Menu from '@radix-ui/react-dropdown-menu';
import type { DesignIntent } from '@pingala/schema';
import { RovingGroup } from '@/design-system/components';
import { FabricThumb } from '../shared/FabricThumb';

type Precedent = DesignIntent['precedents'][number];

const WEIGHTS = [
  { value: '0.15', label: 'A little' },
  { value: '0.35', label: 'Some' },
  { value: '0.7', label: 'A lot' },
] as const;

function nearestWeight(weight: number): string {
  let best: string = WEIGHTS[0].value;
  for (const w of WEIGHTS) {
    if (Math.abs(Number(w.value) - weight) < Math.abs(Number(best) - weight)) best = w.value;
  }
  return best;
}

/**
 * Top-3 precedent cards (one composite, one tab stop). Each card opens a small menu: how much
 * of its character to borrow, or remove it.
 */
export function PrecedentCards({
  precedents,
  onWeight,
  onRemove,
}: {
  precedents: DesignIntent['precedents'];
  onWeight: (sampleId: string, weight: number) => void;
  onRemove: (sampleId: string) => void;
}) {
  const top = [...precedents].sort((a, b) => b.similarity - a.similarity).slice(0, 3);
  const weak = (top[0]?.similarity ?? 0) < 0.6;

  return (
    <section className="precedents" aria-labelledby="precedents-title">
      <h2 id="precedents-title" className="section-title">
        Closest real places
      </h2>
      {weak ? (
        <p className="section-hint">No close match in the library — these are the nearest.</p>
      ) : null}
      <RovingGroup label="Closest real places" role="toolbar" className="precedent-grid">
        {top.map((p: Precedent) => (
          <Menu.Root key={p.sample_id} modal={false}>
            <Menu.Trigger className="precedent-card" data-roving-item="">
              <FabricThumb
                seed={p.sample_id}
                grain={1 - p.similarity}
                className="precedent-card__thumb"
              />
              <span className="precedent-card__body">
                <span className="precedent-card__name">{p.name ?? 'Unnamed place'}</span>
                <span className="precedent-card__meta">
                  <strong>{Math.round(p.similarity * 100)}%</strong> match
                  {p.weight > 0
                    ? ` · ${Math.round(p.weight * 100)}% of the blend`
                    : ' · not in the blend'}
                </span>
              </span>
            </Menu.Trigger>
            <Menu.Portal>
              <Menu.Content className="menu" sideOffset={6} align="start">
                <Menu.Label className="menu__label">How much to borrow</Menu.Label>
                <Menu.RadioGroup
                  value={nearestWeight(p.weight)}
                  onValueChange={(v) => onWeight(p.sample_id, Number(v))}
                >
                  {WEIGHTS.map((w) => (
                    <Menu.RadioItem
                      key={w.value}
                      value={w.value}
                      className="menu__item menu__item--radio"
                    >
                      <Menu.ItemIndicator className="menu__check">●</Menu.ItemIndicator>
                      {w.label}
                    </Menu.RadioItem>
                  ))}
                </Menu.RadioGroup>
                <Menu.Separator className="menu__separator" />
                <Menu.Item
                  className="menu__item menu__item--danger"
                  disabled={precedents.length <= 1}
                  onSelect={() => onRemove(p.sample_id)}
                >
                  Remove from the blend
                </Menu.Item>
              </Menu.Content>
            </Menu.Portal>
          </Menu.Root>
        ))}
      </RovingGroup>
    </section>
  );
}
