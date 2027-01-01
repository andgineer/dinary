INSERT INTO income (year, month, income_date, amount, amount_original, currency_original, comment, client_income_id)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
RETURNING id, year, month, income_date, amount, amount_original, currency_original, comment
