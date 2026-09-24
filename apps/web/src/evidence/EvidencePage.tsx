import { useEffect, type ReactNode } from 'react';
import { Disclosure } from '@/design-system/components';
import { useDisclosure } from '@/state/disclosure';
import {
  DATA_LIMITS,
  DATA_STANDING,
  DESIGN_GAPS,
  FIXED,
  HONOURED,
  HOW_MEASURED,
  LIVE_CASES,
  ORACLE,
  SOURCE_LIST,
  STUDY_STAMP,
  type LiveCase,
} from './evidence';
import type { Figure, SourceRef, Statement } from './read';
import './evidence.css';

/**
 * Evidence (ui-disclosure.md, "Secondary areas"): what we have measured, what changed, and what we
 * do not know. Reached from one quiet link in the avatar menu; it adds nothing to any journey step.
 *
 * Every number here is read at build time out of a report committed to this repository
 * (`evidence.ts`, `read.ts`). Nothing is typed in, nothing is rounded for effect. Where we have not
 * measured something, this page says so in the report's own words rather than filling the gap.
 *
 * Disclosure: the default view is text and tables, with one control — "Show where each number comes
 * from", which reveals the file and the exact line behind every figure at once. The five before /
 * after cases each have one quiet "What holds it back" (the engine's own words). Six controls, all
 * off by default.
 */
export function EvidencePage() {
  const [showSources, setShowSources] = useDisclosure('evidence.sources');

  useEffect(() => {
    document.title = 'Evidence · Pingala';
  }, []);

  return (
    <main className="surface surface--evidence" data-surface="" aria-labelledby="evidence-title">
      <div className="evidence">
        <header className="evidence__head">
          <h1 id="evidence-title">What we have measured</h1>
          <p className="evidence__lede">
            Every number on this page is read out of a report committed to this repository, and says
            which file it came from. The runs are on the real engine, over {scenarioCount()}{' '}
            scenarios and {STUDY_STAMP.runs} recorded designs. Where we have not measured something,
            it says so.
          </p>
          <label className="evidence__toggle">
            <input
              type="checkbox"
              checked={showSources}
              onChange={(event) => setShowSources(event.target.checked)}
            />
            Show where each number comes from
          </label>
        </header>

        <Section
          id="honoured"
          title="Does a design honour what the person stated?"
          note="A “hard check” is something the brief or the chat edit states — an FSI, a height cap, an open-space share — plus Pingala's own safety floors. Held out means the fifth of the scenarios no fix was tuned on."
        >
          <FigureTable
            rows={HONOURED}
            beforeHead="Before this work"
            valueHead="Now"
            showSources={showSources}
          />
        </Section>

        <Section
          id="fixed"
          title="What was broken, and what it does now"
          note="The four failures the owner found in the live app, and the checks aimed at them."
        >
          <FigureTable rows={FIXED} beforeHead="Before" valueHead="Now" showSources={showSources} />
          <ol className="cases">
            {LIVE_CASES.map((item) => (
              <Case key={item.title} item={item} showSources={showSources} />
            ))}
          </ol>
          <p className="evidence__note">
            Kernel {STUDY_STAMP.kernel}, seed {STUDY_STAMP.seed}. The same intent and the same site,
            run on the old engine and on this one; {STUDY_STAMP.runs} runs in all.
          </p>
        </Section>

        <Section
          id="unknown"
          title="What we do not know"
          note="These are measured too, and they are not good numbers. They are here because a reader deserves them."
        >
          <FigureTable
            rows={ORACLE}
            beforeHead="Before"
            valueHead="Now"
            showSources={showSources}
          />
          <p className="evidence__note">
            The oracle is a reference answer for things nobody stated — how walkable a “medieval
            street” should feel, what block size a feel word implies. About half the time the engine
            lands inside its tolerance band. That is the state of the parts that rest on judgement
            rather than on a stated value, and it has not moved.
          </p>
          <Statements title="Gaps found in the designs" items={DESIGN_GAPS} />
        </Section>

        <Section
          id="data"
          title="Where the data stands"
          note="The datasets are validated for use — a dated owner decision, not a per-item review in our own workflow. What is measured, what is modelled and what does not exist are separate questions, and are answered separately."
        >
          <Statements title="What the attestation does not cover" items={DATA_LIMITS} />
          <Statements title="Where it applies" items={DATA_STANDING} />
        </Section>

        <Section id="method" title="How the run was set up">
          <FigureTable
            rows={HOW_MEASURED}
            beforeHead={null}
            valueHead="As recorded"
            showSources={showSources}
          />
        </Section>

        <section className="evidence__section" aria-labelledby="sources-title">
          <h2 id="sources-title">Where these numbers come from</h2>
          <ul className="sources">
            {SOURCE_LIST.map((source) => (
              <li key={source.path}>
                <Path path={source.path} />
                <span className="muted"> {source.what}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </main>
  );
}

/** The scenario count, as the setup table words it ("500 (tiers: …)" → "500"). */
function scenarioCount(): string {
  const row = HOW_MEASURED.find((item) => item.label === 'Scenarios');
  return row ? (/^\d[\d,]*/.exec(row.value)?.[0] ?? row.value) : 'the recorded';
}

function Section({
  id,
  title,
  note,
  children,
}: {
  id: string;
  title: string;
  note?: string;
  children: ReactNode;
}) {
  return (
    <section className="evidence__section" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>{title}</h2>
      {note ? <p className="evidence__note">{note}</p> : null}
      {children}
    </section>
  );
}

function FigureTable({
  rows,
  beforeHead,
  valueHead,
  showSources,
}: {
  rows: Figure[];
  beforeHead: string | null;
  valueHead: string;
  showSources: boolean;
}) {
  if (!rows.length) {
    // A report can be edited; a row that is gone is said to be gone, never remembered.
    return <p className="evidence__note">These rows are not in the reports any more.</p>;
  }
  return (
    <table className="figures">
      <thead>
        <tr>
          <th scope="col">What was measured</th>
          {beforeHead ? <th scope="col">{beforeHead}</th> : null}
          <th scope="col">{valueHead}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.label}>
            <th scope="row">
              {row.label}
              {showSources ? <Source source={row.source} /> : null}
            </th>
            {beforeHead ? <td className="figures__before">{row.before ?? '—'}</td> : null}
            <td className="figures__value">{row.value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** The file and the exact line a figure was read from. */
function Source({ source }: { source: SourceRef }) {
  return (
    <span className="source">
      <Path path={source.path} />
      <code className="source__line">{source.line}</code>
    </span>
  );
}

function Path({ path }: { path: string }) {
  return <code className="path">{path}</code>;
}

function Case({ item, showSources }: { item: LiveCase; showSources: boolean }) {
  return (
    <li className="case">
      <h3 className="case__title">{item.title}</h3>
      <dl className="case__rows">
        <dt>Asked for</dt>
        <dd>{item.asked}</dd>
        <dt>Before</dt>
        <dd className="case__before">{item.before}</dd>
        <dt>Now</dt>
        <dd className="case__after">{item.after}</dd>
      </dl>
      {item.note ? (
        <Disclosure id={`evidence.case.${item.title}`} label="What holds it back">
          <p className="case__note">{item.note}</p>
        </Disclosure>
      ) : null}
      {showSources ? (
        <p className="case__source">
          <Source source={item.source} />
        </p>
      ) : null}
    </li>
  );
}

/**
 * Points read out of a report, in the report's own words. The file is named once for the list
 * rather than on every line: it is the same file, and repeating it would be noise.
 */
function Statements({ title, items }: { title: string; items: Statement[] }) {
  if (!items.length) return null;
  const paths = [...new Set(items.map((item) => item.source.path))];
  return (
    <>
      <h3 className="evidence__subtitle">{title}</h3>
      <ul className="statements">
        {items.map((item) => (
          <li key={item.headline}>
            <span className="statements__headline">{item.headline}</span>
            {item.detail ? <span className="muted"> {item.detail}</span> : null}
          </li>
        ))}
      </ul>
      <p className="statements__source muted">
        Read from{' '}
        {paths.map((path, i) => (
          <span key={path}>
            {i ? ', ' : ''}
            <Path path={path} />
          </span>
        ))}
      </p>
    </>
  );
}

export default EvidencePage;
