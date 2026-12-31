-- Läuft bei jedem Start, deshalb durchgehend IF NOT EXISTS.
CREATE TABLE IF NOT EXISTS questions (
    id             TEXT PRIMARY KEY,
    category       TEXT NOT NULL,
    difficulty     INTEGER NOT NULL,
    kind           TEXT NOT NULL DEFAULT 'number',
    question       TEXT NOT NULL,
    answer         REAL NOT NULL,
    unit           TEXT NOT NULL DEFAULT '',
    hint1          TEXT NOT NULL,
    hint2          TEXT NOT NULL,
    note           TEXT NOT NULL DEFAULT '',
    source         TEXT NOT NULL DEFAULT '',
    as_of          TEXT,
    active         INTEGER NOT NULL DEFAULT 1,
    flagged        INTEGER NOT NULL DEFAULT 0,
    -- Prüfsumme der mitgelieferten Fassung. NULL heißt: im Browser geändert,
    -- ein Update der Fragendateien lässt die Zeile dann in Ruhe.
    seed_hash      TEXT,
    play_count     INTEGER NOT NULL DEFAULT 0,
    last_played_at REAL
);

CREATE TABLE IF NOT EXISTS games (
    code       TEXT PRIMARY KEY,
    state      TEXT NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    name  TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
