// Form state of the rule sheet and its conversion to a request body.

export const EARLIEST_REMINDER_DAYS = -7;
export const LATEST_REMINDER_DAYS = 14;
export const LABEL_MAX = 80;
const TOLERANCE_RATIO = 1.5;

const cents = (value) => Math.round(value * 100) / 100;
const text = (value) => (value == null ? "" : String(value));

export function parseDecimal(value) {
  const raw = text(value).trim().replace(",", ".");
  return /^\d+(\.\d+)?$/.test(raw) ? Number(raw) : Number.NaN;
}

function parseInteger(value) {
  const raw = text(value).trim();
  return /^\d+$/.test(raw) ? Number(raw) : Number.NaN;
}

// `amountMode` null follows the kind: a payment matches a range, a supply any amount.
export function effectiveAmountMode(form) {
  return form.amountMode ?? (form.kind === "interval" ? "any" : "range");
}

export function formFromProposal(proposal, missing = []) {
  return {
    kind: missing.includes("kind") ? "" : proposal.kind,
    label: (proposal.label ?? "").slice(0, LABEL_MAX),
    day: text(proposal.day_of_month),
    everyMonths: text(proposal.every_months ?? 1),
    intervalDays: text(proposal.interval_days),
    amountMode: null,
    currency: proposal.currency,
    amount: text(proposal.amount),
    low: text(proposal.amount_low),
    high: text(proposal.amount_high),
    remind: proposal.remind_offset_days ?? 0,
  };
}

export function formFromRule(rule, fallbackCurrency) {
  return {
    kind: rule.kind,
    label: rule.label,
    day: text(rule.day_of_month ?? Number(rule.start_date.slice(8, 10))),
    everyMonths: text(rule.every_months ?? 1),
    intervalDays: text(rule.interval_days),
    amountMode: rule.currency === null ? "any" : "range",
    currency: rule.currency ?? rule.last?.totals[0]?.currency ?? fallbackCurrency,
    amount: text(rule.amount),
    low: text(rule.amount_low),
    high: text(rule.amount_high),
    remind: rule.remind_offset_days,
  };
}

// An expense that is still queued has no server proposal yet, so only its own facts are filled in.
export function formFromExpense({ date, amount, currency, category_name }) {
  const proposal = {
    label: category_name.slice(0, LABEL_MAX),
    day_of_month: Number(date.slice(8, 10)),
    currency,
    amount,
    amount_low: Math.max(0.01, cents(amount / TOLERANCE_RATIO)),
    amount_high: cents(amount * TOLERANCE_RATIO),
  };
  return formFromProposal(proposal, ["kind"]);
}

// Keeps the accepted range proportional to the usual amount when only the latter is edited.
export function rescale(bound, from, to) {
  const value = (parseDecimal(bound) * parseDecimal(to)) / parseDecimal(from);
  return value > 0 && Number.isFinite(value) ? String(Math.max(0.01, cents(value))) : bound;
}

export function reminderLabel(offset) {
  if (offset === 0) return "On the day";
  const days = `${Math.abs(offset)} day${Math.abs(offset) === 1 ? "" : "s"}`;
  return offset < 0 ? `${days} before` : `${days} after`;
}

function checkAmounts(form, errors) {
  const amounts = {};
  const fields = form.kind === "calendar" ? ["low", "amount", "high"] : ["low", "high"];
  for (const field of fields) {
    if (!text(form[field]).trim()) continue;
    const value = parseDecimal(form[field]);
    if (!(value > 0) || cents(value) !== value) {
      errors.amount = "Enter amounts above zero, with at most two decimals";
      return amounts;
    }
    amounts[field] = value;
  }
  const given = fields.map((field) => amounts[field]).filter((value) => value !== undefined);
  if (given.some((value, i) => i > 0 && value < given[i - 1])) {
    errors.amount =
      form.kind === "calendar"
        ? "The usual amount must be between From and To"
        : "From must not be above To";
  }
  return amounts;
}

function checkSchedule(form, errors) {
  if (form.kind === "calendar") {
    const day = parseInteger(form.day);
    const months = parseInteger(form.everyMonths);
    if (!(day >= 1 && day <= 31)) errors.schedule = "Enter a day from 1 to 31";
    else if (!(months >= 1 && months <= 24)) errors.schedule = "Enter 1 to 24 months";
    return { day_of_month: day, every_months: months };
  }
  const days = parseInteger(form.intervalDays);
  if (!(days >= 1 && days <= 730)) errors.schedule = "Enter 1 to 730 days";
  else if (days + form.remind < 1) errors.remind = "Remind me after the last purchase, not before it";
  return { interval_days: days };
}

/** Returns `{ errors, body }`. `body` is complete only when `errors` is empty. */
export function bodyFromForm(form) {
  const errors = {};
  if (!form.kind) return { errors: { kind: "Choose one" }, body: null };
  const label = form.label.trim();
  if (!label) errors.label = "Enter a name";
  else if (label.length > LABEL_MAX) errors.label = `Keep the name to ${LABEL_MAX} characters`;
  const body = {
    kind: form.kind,
    label,
    ...checkSchedule(form, errors),
    remind_offset_days: form.remind,
  };
  if (effectiveAmountMode(form) === "range") {
    const { amount, low, high } = checkAmounts(form, errors);
    body.currency = form.currency;
    if (amount !== undefined) body.amount = amount;
    if (low !== undefined) body.amount_low = low;
    if (high !== undefined) body.amount_high = high;
  }
  return { errors, body };
}
