SELECT
    COALESCE(SUM(CASE WHEN strftime('%Y-%m', local_day(datetime)) = strftime('%Y-%m', :today)
                      THEN amount ELSE 0 END), 0) AS this_month,
    COALESCE(SUM(CASE WHEN strftime('%Y-%m', local_day(datetime))
                           = strftime('%Y-%m', :today, 'start of month', '-1 month')
                      THEN amount ELSE 0 END), 0) AS last_month,
    COALESCE(SUM(CASE WHEN strftime('%Y', local_day(datetime)) = strftime('%Y', :today)
                      THEN amount ELSE 0 END), 0) AS ytd_expenses
FROM expenses
