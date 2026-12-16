CREATE TABLE IF NOT EXISTS accounts (
 id uuid PRIMARY KEY, email text UNIQUE NOT NULL, password_hash text NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 digest text PRIMARY KEY, owner uuid NOT NULL REFERENCES accounts(id), expires_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS monitors (
 owner uuid PRIMARY KEY REFERENCES accounts(id), next_fetch timestamptz, fetch_error text
);
CREATE TABLE IF NOT EXISTS readings (
 id uuid PRIMARY KEY, owner uuid NOT NULL REFERENCES monitors(owner), source text NOT NULL,
 simulated boolean NOT NULL, sample_id text NOT NULL, measured_at timestamptz NOT NULL,
 tds double precision NOT NULL CHECK(tds>=0),
 turbidity double precision NOT NULL CHECK(turbidity>=0), temperature double precision NOT NULL,
 status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','ready','failed')),
 report jsonb, generated_at timestamptz, model text, attempts integer NOT NULL DEFAULT 0,
 retry_at timestamptz DEFAULT now(), error text, UNIQUE(owner,source,sample_id)
);
-- Preserve values recorded by older installations while allowing new three-parameter readings.
DO $$
BEGIN
 IF EXISTS (SELECT FROM pg_attribute WHERE attrelid='readings'::regclass
            AND attname='ph' AND attnotnull AND NOT attisdropped) THEN
  ALTER TABLE readings ALTER COLUMN ph DROP NOT NULL;
 END IF;
END $$;
CREATE INDEX IF NOT EXISTS latest_measurement ON readings(owner,measured_at DESC);
CREATE INDEX IF NOT EXISTS report_history ON readings(owner,generated_at DESC) WHERE status='ready';
CREATE INDEX IF NOT EXISTS due_reports ON readings(retry_at) WHERE status='pending';

CREATE TABLE IF NOT EXISTS hourly_reports (
    id UUID PRIMARY KEY,
    owner UUID NOT NULL REFERENCES monitors(owner),
    source TEXT NOT NULL,

    window_start TIMESTAMPTZ NOT NULL,
    window_end TIMESTAMPTZ NOT NULL,

    CHECK (window_end > window_start),
    
    sample_count INTEGER NOT NULL DEFAULT 0,
    statistics JSONB,
    report JSONB,

    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (
            status IN ('pending', 'generating', 'ready', 'failed')
        ),

    model TEXT,
    generated_at TIMESTAMPTZ,
    error TEXT,

    attempts INTEGER NOT NULL DEFAULT 0,
    retry_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    claimed_at TIMESTAMPTZ,

    UNIQUE(owner, source, window_start,window_end)
);

CREATE INDEX IF NOT EXISTS hourly_report_due
ON hourly_reports(status, retry_at, window_end);

CREATE INDEX IF NOT EXISTS hourly_report_history
ON hourly_reports(owner, window_start DESC);