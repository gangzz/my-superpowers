-- Apply once to a dedicated test database. The runtime needs DML only.
CREATE SCHEMA feishu_auth;
CREATE TABLE feishu_auth.attempt (
 state_hash bytea PRIMARY KEY, binding_hash bytea NOT NULL,
 app_id text NOT NULL, tenant_key text NOT NULL, purpose text NOT NULL,
 parent_hash bytea NOT NULL, expires_at timestamptz NOT NULL
);
CREATE INDEX attempt_cleanup ON feishu_auth.attempt(expires_at);
CREATE TABLE feishu_auth.session (
 sid_hash bytea PRIMARY KEY, app_id text NOT NULL, tenant_key text NOT NULL,
 open_id text NOT NULL, last_seen timestamptz NOT NULL, hard_end timestamptz NOT NULL
);
CREATE INDEX session_actor ON feishu_auth.session(app_id,tenant_key,open_id);
