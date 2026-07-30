# postgres:17 plus the two extensions the Postgres MCP server's analysis tools
# need. Without these, `analyze_workload_indexes` and `get_top_queries` return
# "extension is not available" instead of doing anything useful.
#
#   hypopg              -- hypothetical indexes. Lets the index-tuning tools ask
#                          "what would the planner do if this index existed?"
#                          without actually building it.
#   pg_stat_statements  -- ships with postgres but must be preloaded (see the
#                          `command:` in docker-compose.yml) and then CREATEd.
FROM postgres:18

RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-17-hypopg \
    && rm -rf /var/lib/apt/lists/*
