
BEGIN;

-- 1. Users table
CREATE TABLE IF NOT EXISTS users (
    user_id VARCHAR(100) PRIMARY KEY,
    email VARCHAR(255) NOT NULL UNIQUE,
    full_name VARCHAR(255) NOT NULL,
    password_hash VARCHAR(512) NOT NULL,
    role VARCHAR(50) NOT NULL DEFAULT 'OPERATOR',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- Add security columns safely.
ALTER TABLE users
ADD COLUMN IF NOT EXISTS failed_login_attempts
INTEGER NOT NULL DEFAULT 0;

ALTER TABLE users
ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ NULL;

ALTER TABLE users
ADD COLUMN IF NOT EXISTS last_login_at TIMESTAMPTZ NULL;

CREATE INDEX IF NOT EXISTS ix_users_email
ON users(email);


-- 2. User sessions table
CREATE TABLE IF NOT EXISTS user_sessions (
    session_id VARCHAR(100) PRIMARY KEY,
    user_id VARCHAR(100) NOT NULL
        REFERENCES users(user_id) ON DELETE CASCADE,
    device_name VARCHAR(150),
    user_agent TEXT,
    ip_address VARCHAR(45),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS ix_user_sessions_user_id
ON user_sessions(user_id);


-- 3. Revoked tokens table
CREATE TABLE IF NOT EXISTS revoked_tokens (
    jti VARCHAR(100) PRIMARY KEY,
    user_id VARCHAR(100) NOT NULL
        REFERENCES users(user_id),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_revoked_tokens_user_id
ON revoked_tokens(user_id);

CREATE INDEX IF NOT EXISTS ix_revoked_tokens_expires_at
ON revoked_tokens(expires_at);


-- 4. Refresh tokens table
-- Create only one canonical definition.
CREATE TABLE IF NOT EXISTS refresh_tokens (
    token_id VARCHAR(100) PRIMARY KEY,
    user_id VARCHAR(100) NOT NULL
        REFERENCES users(user_id) ON DELETE CASCADE,
    session_id VARCHAR(100)
        REFERENCES user_sessions(session_id),
    token_hash VARCHAR(128) NOT NULL UNIQUE,
    family_id VARCHAR(100) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    replaced_by VARCHAR(100)
);

-- Support databases created by the older definition.
ALTER TABLE refresh_tokens
ADD COLUMN IF NOT EXISTS session_id VARCHAR(100);

-- Add the session foreign key only if it does not
-- already exist, regardless of its constraint name.
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint c
        JOIN pg_attribute a
          ON a.attrelid = c.conrelid
         AND a.attnum = ANY(c.conkey)
        JOIN pg_class referenced_table
          ON referenced_table.oid = c.confrelid
        WHERE c.contype = 'f'
          AND c.conrelid = 'public.refresh_tokens'::regclass
          AND referenced_table.relname = 'user_sessions'
          AND a.attname = 'session_id'
    ) THEN
        ALTER TABLE refresh_tokens
        ADD CONSTRAINT fk_refresh_tokens_session_id
        FOREIGN KEY (session_id)
        REFERENCES user_sessions(session_id);
    END IF;
END
$$;

CREATE INDEX IF NOT EXISTS ix_refresh_tokens_user_id
ON refresh_tokens(user_id);

CREATE INDEX IF NOT EXISTS ix_refresh_tokens_session_id
ON refresh_tokens(session_id);

CREATE INDEX IF NOT EXISTS ix_refresh_tokens_family_id
ON refresh_tokens(family_id);

CREATE INDEX IF NOT EXISTS ix_refresh_tokens_token_hash
ON refresh_tokens(token_hash);

CREATE INDEX IF NOT EXISTS ix_refresh_tokens_expires_at
ON refresh_tokens(expires_at);


-- 5. Verify required tables.
SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
AND table_name IN (
    'users',
    'user_sessions',
    'refresh_tokens',
    'revoked_tokens'
)
ORDER BY table_name;

COMMIT;
