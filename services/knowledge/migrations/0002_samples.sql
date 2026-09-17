-- 0002 Precedent samples: metadata used for hybrid-search filters and licence traceability.
-- region values mirror the CitySample.region enum in packages/schema (checked by a unit test).

CREATE TABLE IF NOT EXISTS knowledge.samples (
    id                  char(26) PRIMARY KEY CHECK (id ~ '^[0-9A-HJKMNP-TV-Z]{26}$'),
    key                 text NOT NULL UNIQUE,
    name                text NOT NULL CHECK (length(name) > 0),
    city                text NOT NULL,
    country             char(2) NOT NULL CHECK (country ~ '^[A-Z]{2}$'),
    region              text NOT NULL CHECK (region IN (
                            'south_asia', 'east_asia', 'southeast_asia', 'west_asia', 'africa',
                            'europe', 'north_america', 'latin_america', 'oceania')),
    climate_zone        text NOT NULL CHECK (climate_zone ~ '^[A-E][a-zA-Z]{0,2}$'),
    style_tags          text[] NOT NULL DEFAULT '{}',
    era_tags            text[] NOT NULL DEFAULT '{}',
    description         text NOT NULL DEFAULT '',
    -- Human-readable licence summary, e.g. 'ODbL-1.0 (OpenStreetMap); derived features only'.
    licence_summary     text NOT NULL CHECK (length(licence_summary) > 0),
    -- Full DatasetRecord-shaped licence records (source, licence, terms, attribution, date).
    licences            jsonb NOT NULL CHECK (jsonb_typeof(licences) = 'array' AND jsonb_array_length(licences) > 0),
    -- 'synthetic-seed' = placeholder vectors derived from tags; 'analysed' = produced by M2/M3.
    vectors_provenance  text NOT NULL CHECK (vectors_provenance IN ('synthetic-seed', 'analysed')),
    metadata            jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS samples_style_tags_gin ON knowledge.samples USING gin (style_tags);
CREATE INDEX IF NOT EXISTS samples_era_tags_gin ON knowledge.samples USING gin (era_tags);
CREATE INDEX IF NOT EXISTS samples_region_idx ON knowledge.samples (region);
CREATE INDEX IF NOT EXISTS samples_climate_idx ON knowledge.samples (climate_zone text_pattern_ops);
CREATE INDEX IF NOT EXISTS samples_country_idx ON knowledge.samples (country);
