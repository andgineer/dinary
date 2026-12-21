-- Derived tables: labels and results can be rebuilt. Rules are user choices.

CREATE TABLE recurrence_labels (
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    product_group TEXT,
    type TEXT CHECK (type IN ('calendar_payment', 'supply', 'other', 'uncertain')),
    priority INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    retry_after TEXT,
    labelled_at TEXT,
    PRIMARY KEY (name, category),
    CHECK (product_group IS NULL OR type IS NOT NULL)
);

CREATE TABLE recurrence_results (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    format_version INTEGER NOT NULL,
    computed_for TEXT NOT NULL,
    published_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE recurrence_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_rule_id TEXT NOT NULL UNIQUE,
    creation_json TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    paused INTEGER NOT NULL DEFAULT 0 CHECK (paused IN (0, 1)),
    kind TEXT NOT NULL CHECK (kind IN ('calendar', 'interval')),
    label TEXT NOT NULL,
    currency TEXT,
    amount TEXT,
    amount_low TEXT,
    amount_high TEXT,
    day_of_month INTEGER,
    every_months INTEGER,
    interval_days INTEGER,
    remind_offset_days INTEGER NOT NULL DEFAULT 0,
    start_date TEXT NOT NULL,
    source_expense_id INTEGER REFERENCES expenses(id) ON DELETE SET NULL,
    source_name TEXT NOT NULL,
    source_category TEXT NOT NULL,
    group_key TEXT NOT NULL,
    expense_ids_json TEXT NOT NULL,
    -- Cycles the user marked as paid without a matching entry, as YYYY-MM of the due date.
    settled_months_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    CHECK (
        (kind = 'calendar' AND day_of_month IS NOT NULL AND every_months IS NOT NULL
         AND interval_days IS NULL)
        OR (kind = 'interval' AND interval_days IS NOT NULL
            AND day_of_month IS NULL AND every_months IS NULL)
    )
);

CREATE INDEX recurrence_rules_source_expense ON recurrence_rules(source_expense_id);
