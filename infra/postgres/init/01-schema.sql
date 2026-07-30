-- Demo schema for the MCP lab.
--
-- Deliberately shaped like a small issue tracker so that questions you ask
-- Claude have real joins, indexes, and skew to work with -- a single flat
-- table teaches you nothing about what the Postgres MCP tools can do.

CREATE TABLE authors (
    id          SERIAL PRIMARY KEY,
    login       TEXT NOT NULL UNIQUE,
    full_name   TEXT NOT NULL,
    joined_at   DATE NOT NULL
);

CREATE TABLE repositories (
    id          SERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    language    TEXT NOT NULL,
    stars       INTEGER NOT NULL DEFAULT 0,
    created_at  DATE NOT NULL
);

CREATE TABLE issues (
    id            SERIAL PRIMARY KEY,
    repository_id INTEGER NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    author_id     INTEGER NOT NULL REFERENCES authors(id),
    title         TEXT NOT NULL,
    state         TEXT NOT NULL CHECK (state IN ('open', 'closed')),
    labels        TEXT[] NOT NULL DEFAULT '{}',
    opened_at     TIMESTAMPTZ NOT NULL,
    closed_at     TIMESTAMPTZ
);

CREATE TABLE comments (
    id          SERIAL PRIMARY KEY,
    issue_id    INTEGER NOT NULL REFERENCES issues(id) ON DELETE CASCADE,
    author_id   INTEGER NOT NULL REFERENCES authors(id),
    body        TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL
);

-- One index deliberately present, one deliberately absent: the Postgres MCP
-- server can analyse index health and suggest what's missing, and it needs a
-- realistic starting point to say anything interesting.
CREATE INDEX idx_issues_repository ON issues(repository_id);
CREATE INDEX idx_comments_issue ON comments(issue_id);
-- (no index on issues.state or issues.opened_at -- ask Claude about that)

INSERT INTO authors (login, full_name, joined_at) VALUES
    ('arun',    'Arun Prakash',    '2023-01-15'),
    ('mei',     'Mei Watanabe',    '2023-03-02'),
    ('sofia',   'Sofia Ferreira',  '2023-06-21'),
    ('dan',     'Dan Osei',        '2024-02-10'),
    ('priya',   'Priya Nair',      '2024-08-05');

INSERT INTO repositories (name, language, stars, created_at) VALUES
    ('mcp-lab',        'Python',     128, '2025-11-01'),
    ('notes-ui',       'TypeScript',  46, '2025-12-12'),
    ('pg-tuner',       'Rust',       901, '2024-05-30'),
    ('docs-site',      'MDX',          7, '2026-01-20');

INSERT INTO issues (repository_id, author_id, title, state, labels, opened_at, closed_at) VALUES
    (1, 1, 'Server hangs when a tool prints to stdout',        'closed', '{bug,protocol}',     '2026-01-04 09:12+00', '2026-01-06 14:02+00'),
    (1, 2, 'Add resource templates to the walkthrough',        'closed', '{docs}',             '2026-01-11 11:40+00', '2026-01-19 08:15+00'),
    (1, 3, 'Tool descriptions are too terse for the model',    'open',   '{enhancement}',      '2026-02-02 16:30+00', NULL),
    (1, 4, 'Structured output loses the tags array',           'open',   '{bug}',              '2026-03-14 10:05+00', NULL),
    (2, 2, 'Dark mode flickers on first paint',                'open',   '{bug,ui}',           '2026-02-20 13:22+00', NULL),
    (2, 5, 'Keyboard nav skips the sidebar',                   'closed', '{a11y}',             '2026-03-01 07:45+00', '2026-03-09 17:30+00'),
    (3, 1, 'Suggest partial indexes for skewed columns',       'open',   '{enhancement,perf}', '2025-09-18 12:00+00', NULL),
    (3, 3, 'EXPLAIN parser breaks on parallel plans',          'closed', '{bug}',              '2025-10-02 15:10+00', '2025-10-28 09:00+00'),
    (3, 4, 'Reduce memory on large pg_stat snapshots',         'open',   '{perf}',             '2026-04-11 08:20+00', NULL),
    (4, 5, 'Broken anchor links in the concepts page',         'open',   '{docs}',             '2026-05-03 19:55+00', NULL);

INSERT INTO comments (issue_id, author_id, body, created_at) VALUES
    (1, 2, 'Reproduced -- a stray print corrupts the JSON-RPC stream.', '2026-01-04 10:01+00'),
    (1, 1, 'Fixed by routing all logging to stderr.',                   '2026-01-06 13:58+00'),
    (3, 1, 'Agreed. Descriptions should say when to call, not just what.', '2026-02-03 09:15+00'),
    (3, 5, 'Happy to take this one.',                                   '2026-02-05 11:20+00'),
    (4, 2, 'Only reproduces when tags is empty.',                       '2026-03-15 14:40+00'),
    (7, 3, 'Partial indexes would help the state column a lot.',        '2025-09-19 08:30+00'),
    (7, 4, 'Benchmarks attached in the linked gist.',                   '2025-09-25 16:05+00'),
    (9, 1, 'Streaming the snapshot instead of buffering fixes it.',     '2026-04-12 10:10+00');

-- The index-tuning tools refuse to run against stale statistics
-- ("The database needs to be analyzed first"), so prime them at seed time.
ANALYZE;

-- A view, so you can see whether the MCP server's schema tools distinguish
-- views from tables.
CREATE VIEW open_issue_counts AS
SELECT r.name AS repository,
       COUNT(*) FILTER (WHERE i.state = 'open')   AS open_issues,
       COUNT(*) FILTER (WHERE i.state = 'closed') AS closed_issues
FROM repositories r
LEFT JOIN issues i ON i.repository_id = r.id
GROUP BY r.name
ORDER BY open_issues DESC;
