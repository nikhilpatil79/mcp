-- A role the MCP server connects as. It can read and nothing else.
--
-- WHY THIS EXISTS, given postgres-mcp already runs with --access-mode restricted:
-- that flag is enforced by the MCP server process, in application code. This
-- role is enforced by Postgres itself. If the server has a bug, is swapped for
-- a different one, or someone drops the flag from the config, the database
-- still refuses the write. Defence in depth: the flag is a policy, the GRANT
-- is a boundary.
--
-- The password is substituted from MCP_RO_PASSWORD at container init.

\set ro_password `echo "$MCP_RO_PASSWORD"`

CREATE ROLE mcp_ro WITH LOGIN PASSWORD :'ro_password';

-- Connect and look, but do not create.
GRANT CONNECT ON DATABASE mcplab TO mcp_ro;
GRANT USAGE ON SCHEMA public TO mcp_ro;
REVOKE CREATE ON SCHEMA public FROM mcp_ro;

-- Read every existing table and view...
GRANT SELECT ON ALL TABLES IN SCHEMA public TO mcp_ro;
-- ...and anything created later, so new tables don't silently become invisible.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO mcp_ro;

-- Sequences too: the database-health tool inspects sequence usage (how close
-- a SERIAL column is to overflowing), which needs SELECT on the sequence.
GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO mcp_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON SEQUENCES TO mcp_ro;

-- Read the statistics views that the index-tuning and health tools rely on.
GRANT pg_read_all_stats TO mcp_ro;
