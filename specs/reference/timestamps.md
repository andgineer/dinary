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

The PWA takes "today" from the calendar of the device: the dates a form starts on,
and the event attached to an expense by its date, follow the local day. A form left
open past midnight moves to the new day when the user returns to the app or saves,
with the event attached by that day; the income form's month moves by the same rule.
A date or month the user picked stays, and so does the date of an existing entry being
corrected.
