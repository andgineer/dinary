# Timestamp Policy

## Store with timezone offset

All timestamps are stored with a timezone offset, converted to the user's
configured timezone before write. Preserving the offset allows a future migration
to correctly reconstruct the absolute moment in time if the user moves to a
different timezone — a timezone-naive timestamp would make that reconstruction
ambiguous or impossible.

## DST ordering trade-off

Sorting timestamps as strings works correctly within a single UTC offset. Across
a DST boundary (e.g. a +01:00 CET receipt and a +02:00 CEST receipt in the same
paginated view) ordering may be off by up to one hour. This is accepted: DST
transitions affect at most one day's ordering per year, and the cost of
normalising all stored timestamps to UTC for correct sort order outweighs the
impact of the rare edge case.

## Client-supplied timestamps

The PWA sends a full ISO 8601 timestamp with the client's local timezone offset.
The offset is the one in force on the chosen day, which differs from today's when a
clock change lies between them. The server converts the timestamp to the user's
configured timezone before storing.

The day of a manually entered expense is always the day the user chose. When the
conversion would land on another day, as it can near midnight or on a device in
another timezone, the server keeps the sent day and clock time and stores them in the
configured timezone. Moving a stored expense to another day keeps its clock time and
takes the offset of the new day. The exchange rate is looked up for that day, and the
expense list shows it as recorded, whatever the timezone of the device.

## The day of an expense

An expense belongs to the calendar day it was recorded with: the date in its stored
timestamp, read without converting the offset. Days, months and years in every total,
report, trend, sheet export, recurrence pattern and event window follow from that day,
so 00:30 on the first of a month counts in the new month although it is still the old
one in UTC. The day stays the same when the configured timezone changes later. Imported
expenses carry no offset; their date is the recorded day as it stands.

The fiscal receipt's own purchase time is kept in UTC. Its day is the day in the user's
configured timezone, which is also the day recorded for the expenses made from it.

A period that is relative to the present, such as "this month" or "the last 30 days",
starts and ends on days of the same local calendar. The server takes "today" from the
user's configured timezone. The desktop analytics app takes it from the calendar of the
machine it runs on.

Correcting a category for the last month or for this year reaches the same product's
expenses by their recorded day, not by when the receipt was scanned.

## Today on the device

The PWA takes "today" from the calendar of the device: the dates a form starts on,
and the event attached to an expense by its date, follow the local day. A form left
open past midnight moves to the new day when the user returns to the app or saves,
with the event attached by that day; the income form's month moves by the same rule.
A date or month the user picked stays, and so does the date of an existing entry being
corrected.
