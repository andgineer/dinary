-- Products the user never wants suggested. A user choice, unlike the derived tables.

CREATE TABLE recurrence_hidden (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_category TEXT NOT NULL,
    group_key TEXT NOT NULL,
    expense_ids_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
