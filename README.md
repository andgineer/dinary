# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/andgineer/dinary/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                                           |    Stmts |     Miss |   Cover |   Missing |
|--------------------------------------------------------------- | -------: | -------: | ------: | --------: |
| src/dinary/adapters/rates/helpers.py                           |       27 |        0 |    100% |           |
| src/dinary/adapters/rates/nbp.py                               |       37 |        0 |    100% |           |
| src/dinary/adapters/rates/nbs.py                               |       47 |        0 |    100% |           |
| src/dinary/adapters/rates/service.py                           |       43 |        1 |     98% |        32 |
| src/dinary/adapters/receipts/dispatch.py                       |       22 |        0 |    100% |           |
| src/dinary/adapters/receipts/montenegrin.py                    |       90 |        9 |     90% |84-85, 87, 94, 102, 117, 178-179, 193 |
| src/dinary/adapters/receipts/serbian.py                        |      181 |       24 |     87% |81, 90-91, 126-127, 171, 181, 184-185, 200, 226-227, 231-232, 235, 260-262, 289-295, 303-304, 306 |
| src/dinary/adapters/receipts/types.py                          |       16 |        0 |    100% |           |
| src/dinary/adapters/sheets\_client.py                          |       47 |       22 |     53% |31, 45, 57-66, 75-87 |
| src/dinary/analytics\_chat.py                                  |        8 |        0 |    100% |           |
| src/dinary/analytics\_env.py                                   |      113 |        0 |    100% |           |
| src/dinary/api/analytics.py                                    |      186 |        1 |     99% |        59 |
| src/dinary/api/catalog.py                                      |       81 |        9 |     89% |68-70, 105-113, 158-169 |
| src/dinary/api/category\_templates.py                          |       33 |        0 |    100% |           |
| src/dinary/api/controllers/catalog.py                          |      140 |        0 |    100% |           |
| src/dinary/api/controllers/catalog\_writer.py                  |       33 |        1 |     97% |        17 |
| src/dinary/api/controllers/catalog\_writer\_errors.py          |       31 |        2 |     94% |     55-56 |
| src/dinary/api/controllers/catalog\_writer\_events.py          |      173 |       33 |     81% |35, 159-161, 176, 186-191, 218, 220, 222, 224, 234, 250, 286-288, 307, 314, 324-326, 353, 357-359, 366-368, 384, 396-398 |
| src/dinary/api/controllers/catalog\_writer\_groups.py          |       76 |       31 |     59% |25-29, 90-92, 105-145, 154, 171 |
| src/dinary/api/controllers/category\_templates.py              |       80 |        1 |     99% |       118 |
| src/dinary/api/controllers/correction\_ratings.py              |       36 |        2 |     94% |     39-40 |
| src/dinary/api/controllers/expense\_comments.py                |       41 |        0 |    100% |           |
| src/dinary/api/controllers/expense\_corrections.py             |       77 |        1 |     99% |        85 |
| src/dinary/api/controllers/expense\_creation.py                |       94 |        6 |     94% |129-131, 144-146 |
| src/dinary/api/controllers/expense\_editing.py                 |      109 |        0 |    100% |           |
| src/dinary/api/controllers/expense\_listing.py                 |       20 |        2 |     90% |     82-83 |
| src/dinary/api/controllers/income.py                           |       72 |        2 |     97% |   171-172 |
| src/dinary/api/controllers/llm.py                              |       83 |        1 |     99% |        42 |
| src/dinary/api/controllers/receipt\_queue.py                   |       68 |        3 |     96% |100, 121, 196 |
| src/dinary/api/controllers/recurring\_commands.py              |      182 |        3 |     98% |89, 122-123 |
| src/dinary/api/controllers/recurring\_prefill.py               |       41 |        1 |     98% |        59 |
| src/dinary/api/controllers/recurring\_screen.py                |       42 |        2 |     95% |     26-27 |
| src/dinary/api/controllers/recurring\_shared.py                |       57 |        0 |    100% |           |
| src/dinary/api/controllers/rule\_decisions.py                  |        9 |        0 |    100% |           |
| src/dinary/api/controllers/rules.py                            |       77 |        2 |     97% |     50-51 |
| src/dinary/api/currencies.py                                   |       33 |        0 |    100% |           |
| src/dinary/api/expense\_corrections.py                         |       15 |        0 |    100% |           |
| src/dinary/api/expenses.py                                     |       39 |        0 |    100% |           |
| src/dinary/api/http\_errors.py                                 |        9 |        0 |    100% |           |
| src/dinary/api/income.py                                       |       28 |        0 |    100% |           |
| src/dinary/api/llm.py                                          |       25 |        0 |    100% |           |
| src/dinary/api/receipts.py                                     |       61 |        5 |     92% |   111-116 |
| src/dinary/api/recurring.py                                    |       62 |        0 |    100% |           |
| src/dinary/api/rules.py                                        |       26 |        0 |    100% |           |
| src/dinary/app\_data.py                                        |       12 |        0 |    100% |           |
| src/dinary/background/classification/batch.py                  |       69 |        0 |    100% |           |
| src/dinary/background/classification/examples.py               |       65 |        0 |    100% |           |
| src/dinary/background/classification/item\_normalizer.py       |       13 |        0 |    100% |           |
| src/dinary/background/classification/journal.py                |       13 |        0 |    100% |           |
| src/dinary/background/classification/persist.py                |      134 |        4 |     97% |271, 304, 355-356 |
| src/dinary/background/classification/receipt\_classifier.py    |       66 |        0 |    100% |           |
| src/dinary/background/classification/store\_resolver.py        |       31 |        1 |     97% |        69 |
| src/dinary/background/classification/task.py                   |      152 |       10 |     93% |111-112, 118-125 |
| src/dinary/background/classification/workflow.py               |      110 |        4 |     96% |123, 165-166, 208 |
| src/dinary/background/rate\_prefetch/task.py                   |       51 |        2 |     96% |    59, 87 |
| src/dinary/background/recurrence/compute.py                    |       94 |        2 |     98% |  115, 179 |
| src/dinary/background/recurrence/labels.py                     |      127 |        1 |     99% |       175 |
| src/dinary/background/recurrence/signal.py                     |       67 |        1 |     99% |        63 |
| src/dinary/background/recurrence/task.py                       |       87 |        1 |     99% |        47 |
| src/dinary/background/sheet\_logging/backoff.py                |       51 |        4 |     92% |48-49, 57, 59 |
| src/dinary/background/sheet\_logging/income\_sheet\_logging.py |      159 |       14 |     91% |76-77, 87-89, 145, 193-194, 232-234, 278, 305-306 |
| src/dinary/background/sheet\_logging/logging\_jobs.py          |       34 |        0 |    100% |           |
| src/dinary/background/sheet\_logging/row\_batches.py           |       57 |        1 |     98% |       111 |
| src/dinary/background/sheet\_logging/sheet\_logging.py         |      270 |        5 |     98% |109-113, 298, 331, 439 |
| src/dinary/background/sheet\_logging/sheets\_write.py          |       66 |        0 |    100% |           |
| src/dinary/background/sheet\_logging/task.py                   |       65 |        5 |     92% | 41-48, 88 |
| src/dinary/category\_templates/loader.py                       |       65 |        0 |    100% |           |
| src/dinary/cli.py                                              |       22 |        0 |    100% |           |
| src/dinary/config.py                                           |       82 |        5 |     94% |31, 41, 109-111 |
| src/dinary/db/catalog.py                                       |      123 |        1 |     99% |        90 |
| src/dinary/db/category\_apply.py                               |       40 |        0 |    100% |           |
| src/dinary/db/category\_seed.py                                |       59 |        6 |     90% |141-148, 153 |
| src/dinary/db/classification\_feedback.py                      |       27 |        0 |    100% |           |
| src/dinary/db/classification\_rules.py                         |       63 |        0 |    100% |           |
| src/dinary/db/currencies.py                                    |       34 |        5 |     85% |15-16, 53-58 |
| src/dinary/db/db\_migrations.py                                |       56 |        2 |     96% |    53, 56 |
| src/dinary/db/event\_tags.py                                   |       34 |        5 |     85% |14, 25-30, 35-36 |
| src/dinary/db/expenses.py                                      |      130 |       11 |     92% |156, 189-196, 205, 247-253, 320, 379 |
| src/dinary/db/income.py                                        |       61 |        1 |     98% |       119 |
| src/dinary/db/receipts.py                                      |      106 |        3 |     97% |   131-133 |
| src/dinary/db/recurrence\_evidence.py                          |       57 |        0 |    100% |           |
| src/dinary/db/recurrence\_hidden.py                            |       15 |        0 |    100% |           |
| src/dinary/db/recurrence\_labels.py                            |       29 |        0 |    100% |           |
| src/dinary/db/recurrence\_results.py                           |       14 |        0 |    100% |           |
| src/dinary/db/recurrence\_rules.py                             |       60 |        1 |     98% |       175 |
| src/dinary/db/sql\_loader.py                                   |       31 |        0 |    100% |           |
| src/dinary/db/storage.py                                       |      135 |        7 |     95% |64, 245-248, 256-262 |
| src/dinary/demo.py                                             |       46 |        8 |     83% |16-17, 21-25, 52 |
| src/dinary/local\_day.py                                       |       11 |        0 |    100% |           |
| src/dinary/main.py                                             |      126 |        8 |     94% |52-54, 185, 191, 197, 207, 217 |
| src/dinary/recurrence/evidence.py                              |       90 |        0 |    100% |           |
| src/dinary/recurrence/hidden.py                                |       17 |        0 |    100% |           |
| src/dinary/recurrence/matching.py                              |      103 |        0 |    100% |           |
| src/dinary/recurrence/overview.py                              |       39 |        0 |    100% |           |
| src/dinary/recurrence/payments.py                              |      372 |        2 |     99% |  226, 480 |
| src/dinary/recurrence/rules.py                                 |      143 |        0 |    100% |           |
| src/dinary/recurrence/screen.py                                |      184 |        0 |    100% |           |
| src/dinary/recurrence/supplies.py                              |      144 |        0 |    100% |           |
| src/dinary/sheets/sheet\_layout.py                             |       77 |        0 |    100% |           |
| src/dinary/sheets/sheet\_mapping.py                            |      141 |       11 |     92% |245-247, 264-265, 325, 328-333, 347-348 |
| src/dinary/sheets/sheets.py                                    |      102 |        7 |     93% |46-47, 66, 84, 95, 113, 196 |
| src/dinary/version.py                                          |       48 |        0 |    100% |           |
| src/dinary\_analytics/agents/access.py                         |       65 |        0 |    100% |           |
| src/dinary\_analytics/agents/cli\_errors.py                    |       16 |        0 |    100% |           |
| src/dinary\_analytics/agents/clis.py                           |      124 |       10 |     92% |62-65, 83-84, 112, 244-245, 247 |
| src/dinary\_analytics/agents/environment.py                    |        6 |        0 |    100% |           |
| src/dinary\_analytics/agents/process.py                        |       69 |        5 |     93% |58-59, 76-78 |
| src/dinary\_analytics/agents/tool\_server.py                   |      104 |        5 |     95% |96, 123, 125-127 |
| src/dinary\_analytics/ai\_service.py                           |       81 |        8 |     90% |142-148, 152 |
| src/dinary\_analytics/backup.py                                |       73 |       21 |     71% |17-18, 50-51, 66-67, 81-99, 103 |
| src/dinary\_analytics/charts.py                                |       59 |        0 |    100% |           |
| src/dinary\_analytics/chat\_key.py                             |       58 |        0 |    100% |           |
| src/dinary\_analytics/chat\_route.py                           |       69 |        0 |    100% |           |
| src/dinary\_analytics/chat\_tools.py                           |       47 |        2 |     96% |    41, 44 |
| src/dinary\_analytics/connection.py                            |      102 |        9 |     91% |142-145, 188-189, 217-219 |
| src/dinary\_analytics/launcher.py                              |       96 |        1 |     99% |       141 |
| src/dinary\_analytics/llm.py                                   |      116 |        0 |    100% |           |
| src/dinary\_analytics/notebooks/dashboard.py                   |      516 |      107 |     79% |48, 100, 109, 122, 139, 155-158, 172-217, 239-241, 243, 247-248, 372, 385, 477, 497-506, 559, 573-585, 599-629, 643-677, 689-702, 707-709, 744-752, 763, 768-772, 777-781, 807, 823, 965, 994, 1034, 1220, 1257-1260, 1293, 1351-1353, 1366-1367, 1372, 1411 |
| src/dinary\_analytics/paths.py                                 |        8 |        0 |    100% |           |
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
| src/dinary\_analytics/refresh.py                               |      110 |        2 |     98% |   52, 173 |
| src/dinary\_analytics/service.py                               |      136 |        1 |     99% |        45 |
| src/dinary\_analytics/settings.py                              |       42 |        0 |    100% |           |
| src/dinary\_analytics/views.py                                 |       49 |        1 |     98% |       119 |
| **TOTAL**                                                      | **10919** |  **618** | **94%** |           |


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