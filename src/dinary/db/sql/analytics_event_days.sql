SELECT
    local_day(e.datetime)  AS day,
    SUM(e.amount)          AS total
FROM expenses e
WHERE e.event_id = :event_id
GROUP BY day
ORDER BY day DESC
LIMIT :days
