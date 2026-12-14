CREATE TABLE classification_batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_id INTEGER NOT NULL REFERENCES receipts(id) ON DELETE CASCADE,
    store_id INTEGER REFERENCES stores(id) ON DELETE SET NULL,
    selected_at TEXT NOT NULL,
    review_cutoff_id INTEGER NOT NULL,
    decided_at TEXT NOT NULL,
    inputs_json TEXT NOT NULL,
    model_name TEXT,
    call_id TEXT
);

CREATE TABLE classification_predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES classification_batches(id) ON DELETE CASCADE,
    item_id INTEGER REFERENCES receipt_items(id) ON DELETE SET NULL,
    classified_item_id INTEGER NOT NULL,
    expense_id INTEGER REFERENCES expenses(id) ON DELETE SET NULL,
    rule_id INTEGER REFERENCES classification_rules(id) ON DELETE SET NULL,
    chain_id INTEGER REFERENCES shop_chains(id) ON DELETE SET NULL,
    product TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('inference', 'exact', 'fallback')),
    category_id INTEGER NOT NULL,
    alternatives_json TEXT NOT NULL,
    confidence INTEGER NOT NULL
);

CREATE INDEX classification_batches_receipt ON classification_batches(receipt_id);
CREATE INDEX classification_predictions_batch ON classification_predictions(batch_id);
CREATE INDEX classification_predictions_item ON classification_predictions(item_id);
CREATE INDEX classification_predictions_expense ON classification_predictions(expense_id);
CREATE INDEX classification_predictions_rule ON classification_predictions(rule_id);

CREATE TABLE classification_rule_origins (
    rule_id INTEGER PRIMARY KEY REFERENCES classification_rules(id) ON DELETE CASCADE,
    prediction_id INTEGER NOT NULL REFERENCES classification_predictions(id) ON DELETE CASCADE
);

CREATE INDEX classification_rule_origins_prediction ON classification_rule_origins(prediction_id);

CREATE TABLE classification_reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_id INTEGER REFERENCES receipts(id) ON DELETE CASCADE,
    prediction_id INTEGER REFERENCES classification_predictions(id) ON DELETE CASCADE,
    rule_id INTEGER REFERENCES classification_rules(id) ON DELETE SET NULL,
    chain_id INTEGER REFERENCES shop_chains(id) ON DELETE SET NULL,
    product TEXT NOT NULL,
    previous_category_id INTEGER NOT NULL,
    chosen_category_id INTEGER NOT NULL,
    reviewed_at TEXT NOT NULL,
    action TEXT NOT NULL CHECK (action IN ('approve', 'bulk', 'correct', 'expense_edit')),
    scope TEXT NOT NULL,
    target TEXT NOT NULL CHECK (target IN ('rule', 'expense'))
);

CREATE INDEX classification_reviews_receipt ON classification_reviews(receipt_id);
CREATE INDEX classification_reviews_prediction ON classification_reviews(prediction_id);
CREATE INDEX classification_reviews_rule ON classification_reviews(rule_id);
