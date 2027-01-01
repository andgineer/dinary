-- Identifies the draft an income was entered in, so a repeated save stores it once.

ALTER TABLE income ADD COLUMN client_income_id TEXT;

CREATE UNIQUE INDEX income_client_income_id ON income(client_income_id);
