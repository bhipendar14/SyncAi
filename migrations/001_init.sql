CREATE TABLE documents (
    company_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    current_revision INTEGER NOT NULL CHECK (current_revision >= 1),
    operation TEXT NOT NULL CHECK (operation IN ('upsert', 'withdraw')),
    supplier TEXT,
    visibility TEXT CHECK (visibility IN ('operations', 'finance')),
    excerpt TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, document_id),
    CHECK (
        (operation = 'upsert' AND supplier IS NOT NULL AND visibility IS NOT NULL AND excerpt IS NOT NULL)
        OR
        (operation = 'withdraw' AND supplier IS NULL AND visibility IS NULL AND excerpt IS NULL)
    )
);

CREATE TABLE document_events (
    company_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    document_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision >= 1),
    operation TEXT NOT NULL CHECK (operation IN ('upsert', 'withdraw')),
    supplier TEXT,
    visibility TEXT CHECK (visibility IN ('operations', 'finance')),
    excerpt TEXT,
    payload_json JSONB NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('applied', 'stale', 'duplicate_revision')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, event_id),
    CHECK (
        (operation = 'upsert' AND supplier IS NOT NULL AND visibility IS NOT NULL AND excerpt IS NOT NULL)
        OR
        (operation = 'withdraw' AND supplier IS NULL AND visibility IS NULL AND excerpt IS NULL)
    )
);

CREATE INDEX document_events_company_document_revision_idx
    ON document_events (company_id, document_id, revision);
