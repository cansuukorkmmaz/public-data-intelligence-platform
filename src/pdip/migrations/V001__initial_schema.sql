-- V001: raw landing zone and operational metadata.
--
-- raw.*  : records exactly as received from each source (JSONB), one row per natural key.
--          payload_hash lets re-ingestion skip unchanged records and detect revisions.
-- ops.*  : pipeline run log, incremental watermarks and quarantined (invalid) records.

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS ops;

-- ---------------------------------------------------------------------------------
-- Operational tables
-- ---------------------------------------------------------------------------------
CREATE TABLE ops.pipeline_runs (
    run_id              uuid        PRIMARY KEY,
    source              text        NOT NULL,
    status              text        NOT NULL CHECK (status IN ('running', 'success', 'failed')),
    started_at          timestamptz NOT NULL DEFAULT now(),
    finished_at         timestamptz,
    window_start        timestamptz,
    window_end          timestamptz,
    records_fetched     integer     NOT NULL DEFAULT 0,
    records_valid       integer     NOT NULL DEFAULT 0,
    records_quarantined integer     NOT NULL DEFAULT 0,
    records_inserted    integer     NOT NULL DEFAULT 0,
    records_updated     integer     NOT NULL DEFAULT 0,
    error_message       text
);
CREATE INDEX pipeline_runs_source_started_idx ON ops.pipeline_runs (source, started_at DESC);

CREATE TABLE ops.watermarks (
    source      text        PRIMARY KEY,
    value       timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE ops.quarantine (
    id              bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id          uuid        NOT NULL REFERENCES ops.pipeline_runs (run_id),
    source          text        NOT NULL,
    record          jsonb       NOT NULL,
    errors          jsonb       NOT NULL,
    quarantined_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX quarantine_source_idx ON ops.quarantine (source, quarantined_at DESC);

-- ---------------------------------------------------------------------------------
-- Raw landing tables (identical shape for every source)
-- ---------------------------------------------------------------------------------
CREATE TABLE raw.earthquakes (
    record_key      text        PRIMARY KEY,
    payload         jsonb       NOT NULL,
    payload_hash    text        NOT NULL,
    first_seen_at   timestamptz NOT NULL DEFAULT now(),
    last_changed_at timestamptz NOT NULL DEFAULT now(),
    run_id          uuid        NOT NULL REFERENCES ops.pipeline_runs (run_id)
);

CREATE TABLE raw.weather_daily (LIKE raw.earthquakes INCLUDING ALL);
ALTER TABLE raw.weather_daily
    ADD FOREIGN KEY (run_id) REFERENCES ops.pipeline_runs (run_id);

CREATE TABLE raw.fx_rates (LIKE raw.earthquakes INCLUDING ALL);
ALTER TABLE raw.fx_rates
    ADD FOREIGN KEY (run_id) REFERENCES ops.pipeline_runs (run_id);

CREATE INDEX earthquakes_last_changed_idx   ON raw.earthquakes   (last_changed_at);
CREATE INDEX weather_daily_last_changed_idx ON raw.weather_daily (last_changed_at);
CREATE INDEX fx_rates_last_changed_idx      ON raw.fx_rates      (last_changed_at);
