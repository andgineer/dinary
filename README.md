# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/andgineer/dinary/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                           |    Stmts |     Miss |   Cover |   Missing |
|--------------------------------------------------------------- | -------: | -------: | ------: | --------: |
| src/dinary/\_\_about\_\_.py                                    |        1 |        0 |    100% |           |
| src/dinary/adapters/rates/helpers.py                           |       27 |        0 |    100% |           |
| src/dinary/adapters/rates/nbp.py                               |       37 |        0 |    100% |           |
| src/dinary/adapters/rates/nbs.py                               |       47 |        0 |    100% |           |
| src/dinary/adapters/rates/service.py                           |       43 |        1 |     98% |        32 |
| src/dinary/adapters/receipts/dispatch.py                       |       22 |        0 |    100% |           |
| src/dinary/adapters/receipts/montenegrin.py                    |       90 |        9 |     90% |84-85, 87, 94, 102, 117, 178-179, 193 |
| src/dinary/adapters/receipts/serbian.py                        |      181 |       24 |     87% |81, 90-91, 126-127, 171, 181, 184-185, 200, 226-227, 231-232, 235, 260-262, 289-295, 303-304, 306 |
| src/dinary/adapters/receipts/types.py                          |       16 |        0 |    100% |           |
| src/dinary/adapters/sheets\_client.py                          |       44 |       28 |     36% |26-35, 39, 51-60, 69-81 |
| src/dinary/api/analytics.py                                    |      160 |        0 |    100% |           |
| src/dinary/api/catalog.py                                      |       81 |        9 |     89% |68-70, 105-113, 158-169 |
| src/dinary/api/category\_templates.py                          |       33 |        0 |    100% |           |
| src/dinary/api/controllers/catalog.py                          |      136 |        0 |    100% |           |
| src/dinary/api/controllers/catalog\_writer.py                  |       33 |        1 |     97% |        17 |
| src/dinary/api/controllers/catalog\_writer\_errors.py          |       31 |        2 |     94% |     55-56 |
| src/dinary/api/controllers/catalog\_writer\_events.py          |      187 |       33 |     82% |35, 184-186, 201, 211-216, 243, 245, 247, 249, 259, 275, 311-313, 332, 339, 349-351, 378, 382-384, 391-393, 410, 423-425 |
| src/dinary/api/controllers/catalog\_writer\_groups.py          |       76 |       31 |     59% |25-29, 90-92, 105-145, 154, 171 |
| src/dinary/api/controllers/category\_templates.py              |       80 |        1 |     99% |       118 |
| src/dinary/api/controllers/correction\_ratings.py              |       36 |        2 |     94% |     39-40 |
| src/dinary/api/controllers/expense\_comments.py                |       42 |        0 |    100% |           |
| src/dinary/api/controllers/expense\_corrections.py             |       77 |        1 |     99% |        85 |
| src/dinary/api/controllers/expenses.py                         |      207 |        8 |     96% |230-231, 478-480, 493-495 |
| src/dinary/api/controllers/income.py                           |       57 |        2 |     96% |   134-135 |
| src/dinary/api/controllers/llm.py                              |       56 |        1 |     98% |        32 |
| src/dinary/api/controllers/receipt\_queue.py                   |       68 |        3 |     96% |99, 122, 197 |
| src/dinary/api/controllers/recurring.py                        |      294 |        6 |     98% |101, 134-135, 238-239, 328 |
| src/dinary/api/controllers/rules.py                            |       77 |        2 |     97% |     58-59 |
| src/dinary/api/currencies.py                                   |       33 |        0 |    100% |           |
| src/dinary/api/expense\_corrections.py                         |       15 |        0 |    100% |           |
| src/dinary/api/expenses.py                                     |       37 |        0 |    100% |           |
| src/dinary/api/http\_errors.py                                 |        9 |        0 |    100% |           |
| src/dinary/api/income.py                                       |       26 |        2 |     92% |    40, 52 |
| src/dinary/api/llm.py                                          |       19 |        0 |    100% |           |
| src/dinary/api/receipts.py                                     |       61 |        5 |     92% |   111-116 |
| src/dinary/api/recurring.py                                    |       59 |        0 |    100% |           |
| src/dinary/api/rules.py                                        |       25 |        0 |    100% |           |
| src/dinary/background/classification/examples.py               |       65 |        0 |    100% |           |
| src/dinary/background/classification/item\_normalizer.py       |       13 |        0 |    100% |           |
| src/dinary/background/classification/persist.py                |      140 |        5 |     96% |206, 265, 299, 357-358 |
| src/dinary/background/classification/receipt\_classifier.py    |       66 |        0 |    100% |           |
| src/dinary/background/classification/store\_resolver.py        |       31 |        1 |     97% |        69 |
| src/dinary/background/classification/task.py                   |      303 |       21 |     93% |89, 148-149, 155-162, 230-244, 404, 520-521, 564, 597 |
| src/dinary/background/rate\_prefetch/task.py                   |       51 |        2 |     96% |    59, 87 |
| src/dinary/background/recurrence/compute.py                    |       94 |        2 |     98% |  115, 179 |
| src/dinary/background/recurrence/labels.py                     |      127 |        1 |     99% |       175 |
| src/dinary/background/recurrence/signal.py                     |       67 |        1 |     99% |        63 |
| src/dinary/background/recurrence/task.py                       |       88 |        1 |     99% |        50 |
| src/dinary/background/sheet\_logging/income\_sheet\_logging.py |      177 |       44 |     75% |59-64, 90-91, 98-99, 107-109, 120, 153, 166-169, 177-180, 205-206, 218, 235, 241-243, 271-278, 290, 294, 318-326 |
| src/dinary/background/sheet\_logging/logging\_jobs.py          |       63 |        9 |     86% |78-79, 95-101 |
| src/dinary/background/sheet\_logging/sheet\_logging.py         |      258 |       37 |     86% |94-98, 118-119, 127, 129, 151, 229-230, 240, 245-247, 290-292, 315-316, 320-330, 439-440, 451, 455, 487-496, 517-518 |
| src/dinary/background/sheet\_logging/sheets\_write.py          |       65 |       35 |     46% |106-111, 116-119, 123-128, 143-177 |
| src/dinary/background/sheet\_logging/task.py                   |       59 |        8 |     86% | 29-42, 79 |
| src/dinary/category\_templates/loader.py                       |       65 |        0 |    100% |           |
| src/dinary/config.py                                           |       81 |        5 |     94% |31, 41, 109-111 |
| src/dinary/db/catalog.py                                       |      121 |        1 |     99% |        86 |
| src/dinary/db/category\_apply.py                               |       40 |        0 |    100% |           |
| src/dinary/db/category\_seed.py                                |       59 |        6 |     90% |141-148, 153 |
| src/dinary/db/classification\_feedback.py                      |       27 |        0 |    100% |           |
| src/dinary/db/classification\_rules.py                         |       45 |        2 |     96% |     89-90 |
| src/dinary/db/currencies.py                                    |       34 |        5 |     85% |15-16, 53-58 |
| src/dinary/db/db\_migrations.py                                |       56 |        2 |     96% |    53, 56 |
| src/dinary/db/expenses.py                                      |      130 |       12 |     91% |126, 168, 201-208, 227-233, 316, 420, 462 |
| src/dinary/db/income.py                                        |       55 |        5 |     91% |103, 117-124 |
| src/dinary/db/receipts.py                                      |       96 |        3 |     97% |   121-123 |
| src/dinary/db/recurrence\_evidence.py                          |       57 |        0 |    100% |           |
| src/dinary/db/recurrence\_hidden.py                            |       15 |        0 |    100% |           |
| src/dinary/db/recurrence\_labels.py                            |       29 |        0 |    100% |           |
| src/dinary/db/recurrence\_results.py                           |       14 |        0 |    100% |           |
| src/dinary/db/recurrence\_rules.py                             |       60 |        1 |     98% |       175 |
| src/dinary/db/sql\_loader.py                                   |       31 |        0 |    100% |           |
| src/dinary/db/storage.py                                       |      129 |        7 |     95% |63, 234-237, 245-251 |
| src/dinary/main.py                                             |      126 |        8 |     94% |52-54, 185, 191, 197, 207, 217 |
| src/dinary/recurrence/evidence.py                              |       90 |        0 |    100% |           |
| src/dinary/recurrence/hidden.py                                |       17 |        0 |    100% |           |
| src/dinary/recurrence/matching.py                              |      103 |        0 |    100% |           |
| src/dinary/recurrence/overview.py                              |       39 |        0 |    100% |           |
| src/dinary/recurrence/payments.py                              |      372 |        2 |     99% |  226, 480 |
| src/dinary/recurrence/rules.py                                 |      143 |        0 |    100% |           |
| src/dinary/recurrence/screen.py                                |      184 |        0 |    100% |           |
| src/dinary/recurrence/supplies.py                              |      144 |        0 |    100% |           |
| src/dinary/sheets/sheet\_mapping.py                            |      224 |       47 |     79% |224, 289-291, 308-309, 316-322, 369, 372-377, 391-392, 402-420, 434-462, 478, 489-494, 499-500 |
| src/dinary/sheets/sheets.py                                    |      104 |        6 |     94% |51-52, 71, 100, 118, 201 |
| src/dinary\_analytics/ai\_service.py                           |       81 |        8 |     90% |142-148, 152 |
| src/dinary\_analytics/backup.py                                |       66 |       21 |     68% |18-19, 36-37, 54-55, 69-87, 91 |
| src/dinary\_analytics/charts.py                                |       59 |        0 |    100% |           |
| src/dinary\_analytics/connection.py                            |      102 |        9 |     91% |140-143, 186-187, 215-217 |
| src/dinary\_analytics/llm.py                                   |       65 |        2 |     97% |   97, 100 |
| src/dinary\_analytics/notebooks/dashboard.py                   |      495 |      134 |     73% |44, 93, 102, 115, 132, 148-151, 165-207, 229-231, 233, 237-238, 295-365, 378, 470, 482-552, 566-578, 592-622, 636-670, 682-695, 700-702, 737-745, 756, 761-765, 770-774, 800, 816, 979, 1067, 1172, 1209-1212, 1245, 1303-1305, 1318-1319, 1324, 1363 |
| src/dinary\_analytics/paths.py                                 |       18 |        0 |    100% |           |
| src/dinary\_analytics/receipt\_replay.py                       |      113 |        2 |     98% |  102, 132 |
| src/dinary\_analytics/receipt\_replay\_metrics.py              |       99 |        1 |     99% |       191 |
| src/dinary\_analytics/receipt\_replay\_run.py                  |      212 |      109 |     49% |81-83, 87-90, 94-98, 102-108, 112-127, 133, 137, 194-201, 209-233, 275, 288-325, 329-333, 337-362, 366-387, 391 |
| src/dinary\_analytics/recurrence\_monthly\_replay.py           |      213 |        4 |     98% |138, 348, 531, 559 |
| src/dinary\_analytics/recurrence\_replay.py                    |       92 |        2 |     98% |   160-161 |
| src/dinary\_analytics/recurrence\_replay\_folds.py             |      154 |        6 |     96% |323, 343-353, 409 |
| src/dinary\_analytics/recurrence\_replay\_payments.py          |      136 |        0 |    100% |           |
| src/dinary\_analytics/recurrence\_replay\_run.py               |       88 |        9 |     90% |123, 311-317, 321 |
| src/dinary\_analytics/recurrence\_replay\_supplies.py          |      130 |        0 |    100% |           |
| src/dinary\_analytics/recurrence\_replay\_validation.py        |      217 |       11 |     95% |517-526, 589-594, 598, 623-624, 628 |
| src/dinary\_analytics/recurrence\_supply\_model.py             |       70 |        0 |    100% |           |
| src/dinary\_analytics/refresh.py                               |      100 |        2 |     98% |   50, 157 |
| src/dinary\_analytics/settings.py                              |       49 |        1 |     98% |        56 |
| src/dinary\_analytics/views.py                                 |       49 |        1 |     98% |       119 |
| **TOTAL**                                                      | **9488** |  **772** | **92%** |           |


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/andgineer/dinary/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/andgineer/dinary/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/andgineer/dinary/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/andgineer/dinary/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fandgineer%2Fdinary%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/andgineer/dinary/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.