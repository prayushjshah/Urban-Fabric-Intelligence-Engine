/**
 * The committed reports the evidence view reads. Each one is bundled as text, so the page shows
 * the report's own numbers and can show the line it read them from.
 *
 * Adding a source here is the only way to put a number on the evidence view.
 */
import attestationMd from '@reports/data/validation-attestation.md?raw';
import valuesReadme from '@reports/research/user-values-bind/README.md?raw';
import baselineMd from '@reports/rnd/conformance-baseline.md?raw';
import iterationMd from '@reports/rnd/conformance-iteration-2026-09-23.md?raw';
import type { RawSource } from './read';

export const ITERATION: RawSource = {
  path: 'docs/rnd/conformance-iteration-2026-09-23.md',
  text: iterationMd,
  what: 'The fix-and-measure run of 2026-09-23: 500 scenarios, 500 edits, what passed and what did not.',
};

export const BASELINE: RawSource = {
  path: 'docs/rnd/conformance-baseline.md',
  text: baselineMd,
  what: 'The baseline the run above is measured against, and how the 500 scenarios were built.',
};

export const VALUES: RawSource = {
  path: 'docs/research/user-values-bind/README.md',
  text: valuesReadme,
  what: 'Four failures the owner found in the live app, what changed, and the plans before and after.',
};

export const ATTESTATION: RawSource = {
  path: 'docs/data/validation-attestation.md',
  text: attestationMd,
  what: "The owner's dated attestation about the collected datasets, and what it does not cover.",
};

export const SOURCES: RawSource[] = [ITERATION, BASELINE, VALUES, ATTESTATION];
