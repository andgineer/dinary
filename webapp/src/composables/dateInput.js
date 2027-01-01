// A cleared date or month input holds "". Browsers without a month picker show a text field.

export function isDayEntered(value) {
  return /^\d{4}-\d{2}-\d{2}$/.test(value);
}

export function isMonthEntered(value) {
  return /^\d{4}-(0[1-9]|1[0-2])$/.test(value);
}

/** Why an income's month or received date cannot be saved, or null. */
export function incomeDatesError(month, day) {
  if (!isMonthEntered(month)) return "Enter a valid month";
  return isDayEntered(day) ? null : "Enter a valid date";
}
