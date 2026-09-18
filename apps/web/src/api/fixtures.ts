/**
 * Canonical, schema-valid fixtures from packages/schema/fixtures (Constitution II: every module
 * ships a mock that returns schema-valid fixtures). Imported at build time via the `@fixtures` alias.
 */
import type {
  CitySample,
  DesignIntent,
  DesignVariant,
  ExportBundle,
  FabricFingerprint,
  Problem,
  SiteContext,
} from '@pingala/schema';

import intentAwaitingReview from '@fixtures/DesignIntent/valid/awaiting-review.json';
import intentConfirmed from '@fixtures/DesignIntent/valid/confirmed.json';
import siteConfirmed from '@fixtures/SiteContext/valid/confirmed.json';
import siteAwaiting from '@fixtures/SiteContext/valid/awaiting-confirmation.json';
import siteConstrained from '@fixtures/SiteContext/valid/constrained.json';
import variant42 from '@fixtures/DesignVariant/valid/seed-42.json';
import variant7 from '@fixtures/DesignVariant/valid/seed-7.json';
import variant1 from '@fixtures/DesignVariant/valid/seed-1.json';
import variantPodium from '@fixtures/DesignVariant/valid/tower-on-podium.json';
import exportRhino from '@fixtures/ExportBundle/valid/rhino.json';
import exportGis from '@fixtures/ExportBundle/valid/gis.json';
import exportViolations from '@fixtures/ExportBundle/valid/violations.json';
import sampleSiena from '@fixtures/CitySample/valid/siena.json';
import samplePune from '@fixtures/CitySample/valid/pune-kasba.json';
import sampleMarrakech from '@fixtures/CitySample/valid/marrakech-medina.json';
import fpSiena from '@fixtures/FabricFingerprint/valid/siena.json';
import fpPune from '@fixtures/FabricFingerprint/valid/pune-kasba.json';
import fpKyoto from '@fixtures/FabricFingerprint/valid/kyoto-machiya.json';
import problemBoundary from '@fixtures/Problem/valid/boundary.json';

/** JSON imports widen literal unions; fixtures are validated against the schema upstream. */
const as = <T>(value: unknown): T => structuredClone(value) as T;

export const fixtures = {
  intent: {
    awaitingReview: () => as<DesignIntent>(intentAwaitingReview),
    confirmed: () => as<DesignIntent>(intentConfirmed),
  },
  site: {
    confirmed: () => as<SiteContext>(siteConfirmed),
    awaitingConfirmation: () => as<SiteContext>(siteAwaiting),
    constrained: () => as<SiteContext>(siteConstrained),
  },
  variants: () => [
    as<DesignVariant>(variant42),
    as<DesignVariant>(variant7),
    as<DesignVariant>(variant1),
  ],
  /** A tower standing on its parking podium (RFC-0007). */
  podiumVariant: () => as<DesignVariant>(variantPodium),
  exports: {
    rhino: () => as<ExportBundle>(exportRhino),
    gis: () => as<ExportBundle>(exportGis),
    violations: () => as<ExportBundle>(exportViolations),
  },
  samples: () => [
    as<CitySample>(sampleSiena),
    as<CitySample>(samplePune),
    as<CitySample>(sampleMarrakech),
  ],
  fingerprints: () => [
    as<FabricFingerprint>(fpSiena),
    as<FabricFingerprint>(fpPune),
    as<FabricFingerprint>(fpKyoto),
  ],
  problems: {
    boundary: () => as<Problem>(problemBoundary),
  },
};
