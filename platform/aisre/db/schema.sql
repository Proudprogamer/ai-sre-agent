CREATE TABLE IF NOT EXISTS incident (
    id               BIGSERIAL PRIMARY KEY,
    symptom          TEXT NOT NULL,
    organization     TEXT,
    environment      TEXT NOT NULL DEFAULT 'production',
    detected_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    source           TEXT NOT NULL DEFAULT 'manual, dashboard',
    affected_service TEXT,
    state            TEXT NOT NULL DEFAULT 'Queued' CHECK (state IN (
        'Queued','Investigating','AwaitingPriority','Stopped','Fixing','Inconclusive',
        'AwaitingApproval','FixApproved','FixRejected','Recovered','Paused','Cancelled')),
    proposed_priority TEXT CHECK (proposed_priority IN ('P1','P2','P3','P4')),
    verified_priority TEXT CHECK (verified_priority IN ('P1','P2','P3','P4')),
    current_stage    TEXT,
    paused_reason    TEXT,
    paused_from      TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS job (
    id            BIGSERIAL PRIMARY KEY,
    incident_id   BIGINT NOT NULL REFERENCES incident(id),
    holder        TEXT,
    heartbeat_at  TIMESTAMPTZ,
    status        TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed'))
);

CREATE TABLE IF NOT EXISTS checkpoint (
    id          BIGSERIAL PRIMARY KEY,
    incident_id BIGINT NOT NULL REFERENCES incident(id),
    stage       TEXT NOT NULL,
    round       INT NOT NULL DEFAULT 1,
    result      JSONB NOT NULL DEFAULT '{}',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (incident_id, stage, round)
);

-- missing=true rows record a source that could not be queried (body stays empty)
CREATE TABLE IF NOT EXISTS evidence_item (
    id          BIGSERIAL PRIMARY KEY,
    incident_id BIGINT NOT NULL REFERENCES incident(id),
    source      TEXT NOT NULL,
    query       TEXT,
    queried_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    link        TEXT,
    body        TEXT,
    missing     BOOLEAN NOT NULL DEFAULT false,
    missing_reason TEXT
);

CREATE TABLE IF NOT EXISTS hypothesis (
    id           BIGSERIAL PRIMARY KEY,
    incident_id  BIGINT NOT NULL REFERENCES incident(id),
    statement    TEXT NOT NULL,
    supporting   BIGINT[] NOT NULL CHECK (cardinality(supporting) >= 1),
    contradicting BIGINT[] NOT NULL DEFAULT '{}',
    confidence   TEXT,
    test_plan    TEXT,
    status       TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed','testing','confirmed','refuted')),
    rank         INT,
    deciding_checks JSONB NOT NULL DEFAULT '[]',
    status_reason TEXT
);

-- at most 2 tests per incident is enforced by the worker (NFR-18)
CREATE TABLE IF NOT EXISTS hypothesis_test (
    id            BIGSERIAL PRIMARY KEY,
    incident_id   BIGINT NOT NULL REFERENCES incident(id),
    hypothesis_id BIGINT NOT NULL REFERENCES hypothesis(id),
    branch        TEXT,
    stop_reason   TEXT
);

CREATE TABLE IF NOT EXISTS attempt (
    id             BIGSERIAL PRIMARY KEY,
    test_id        BIGINT NOT NULL REFERENCES hypothesis_test(id),
    attempt_number INT NOT NULL CHECK (attempt_number BETWEEN 1 AND 3),
    commit_sha     TEXT,
    diff           TEXT,
    gate_results   JSONB NOT NULL DEFAULT '{}',
    test_output    TEXT,
    outcome_reason TEXT,
    UNIQUE (test_id, attempt_number)
);

CREATE TABLE IF NOT EXISTS decision (
    id           BIGSERIAL PRIMARY KEY,
    incident_id  BIGINT NOT NULL REFERENCES incident(id),
    checkpoint   INT CHECK (checkpoint IN (1, 2)),  -- NULL for cancel / mark recovered
    choice       TEXT NOT NULL,
    person       TEXT NOT NULL,
    decided_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    reason       TEXT,
    commit_shown TEXT,
    keep_branch  BOOLEAN
);

CREATE TABLE IF NOT EXISTS model_call (
    id          BIGSERIAL PRIMARY KEY,
    incident_id BIGINT NOT NULL REFERENCES incident(id),
    stage       TEXT NOT NULL,
    tokens      INT NOT NULL DEFAULT 0,
    duration_ms INT,
    attempts    INT NOT NULL DEFAULT 1,
    outcome     TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS timeline_entry (
    id             BIGSERIAL PRIMARY KEY,
    incident_id    BIGINT NOT NULL REFERENCES incident(id),
    at             TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor          TEXT NOT NULL,
    action         TEXT NOT NULL,
    input_summary  TEXT,
    output_summary TEXT,
    evidence_links JSONB NOT NULL DEFAULT '[]',
    stage          TEXT,
    reason         TEXT,
    status         TEXT NOT NULL
);

-- ponytail: trigger-only; the app role owns the table and could disable it. Add a non-owner app role with REVOKE UPDATE/DELETE/TRUNCATE if this leaves the builder's machine.
CREATE OR REPLACE FUNCTION timeline_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'timeline_entry is append-only: % refused', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS timeline_no_change ON timeline_entry;
CREATE TRIGGER timeline_no_change BEFORE UPDATE OR DELETE ON timeline_entry
    FOR EACH ROW EXECUTE FUNCTION timeline_append_only();
DROP TRIGGER IF EXISTS timeline_no_truncate ON timeline_entry;
CREATE TRIGGER timeline_no_truncate BEFORE TRUNCATE ON timeline_entry
    FOR EACH STATEMENT EXECUTE FUNCTION timeline_append_only();

CREATE TABLE IF NOT EXISTS notification (
    id          BIGSERIAL PRIMARY KEY,
    incident_id BIGINT NOT NULL REFERENCES incident(id),
    kind        TEXT NOT NULL,
    at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    read        BOOLEAN NOT NULL DEFAULT false
);
