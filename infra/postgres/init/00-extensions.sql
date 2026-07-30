-- Runs first (files execute in filename order), so the extensions exist before
-- the schema and role scripts.
--
-- pg_stat_statements also needs `shared_preload_libraries=pg_stat_statements`,
-- which is set in docker-compose.yml -- CREATE EXTENSION alone is not enough
-- for this one, because it hooks the executor at server start.

CREATE EXTENSION IF NOT EXISTS hypopg;
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
