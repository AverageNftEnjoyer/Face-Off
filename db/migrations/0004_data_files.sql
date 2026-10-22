-- 0004: every data file in Postgres (db/datastore.py, db/datasync.py). Neon is the record for
-- data/: the refreshes pull the files they work on, push back the ones that changed, and git
-- holds no data any more (images in data/raw/media/ excepted: they stay in the repo).
--
-- data_files: one row per file, keyed by its path under data/ (posix, e.g. `matches.json`,
--   `raw/pages/<key>.json`, `archive/<report>.json`). `body` is the file gzip-compressed;
--   `sha256` and `size` describe the uncompressed bytes, so a reader checks what it got and a
--   writer compares without downloading. A write names the sha256 it read (compare and set):
--   two runs never overwrite each other's file unseen.

CREATE TABLE data_files (
    path       text PRIMARY KEY CHECK (path <> '' AND path !~ '(^/|\\|\.\./|^\.\.$)'),
    sha256     text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    size       bigint NOT NULL CHECK (size >= 0),
    body       bytea NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    updated_by text NOT NULL DEFAULT ''
);
CREATE INDEX data_files_updated ON data_files (updated_at);
