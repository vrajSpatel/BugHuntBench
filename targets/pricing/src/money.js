// Money is always integer cents. Floats only show up at the edges
// (parsing user input, formatting for display).

export function toCents(amount) {
  if (typeof amount !== 'number' || !Number.isFinite(amount)) {
    throw new TypeError(`not a number: ${amount}`);
  }
  return Math.round(amount * 100);
}

export function formatMoney(cents, currency = 'USD', locale = 'en-US') {
  return new Intl.NumberFormat(locale, { style: 'currency', currency }).format(cents / 100);
}

// `percent` may be fractional (12.5 means 12.5%). Rounds to the nearest cent.
export function percentOf(cents, percent) {
  return Math.round((cents * percent) / 100);
}

// Split an amount into `parts` installments that add up exactly to the total.
// Leftover cents go to the first installments.
export function splitAmount(cents, parts) {
  if (!Number.isInteger(parts) || parts < 1) throw new RangeError('parts must be a positive integer');
  const base = Math.floor(cents / parts);
  const remainder = cents - base * parts;
  return Array.from({ length: parts }, (_, i) => base + (i < remainder ? 1 : 0));
}

export function sumCents(values) {
  return values.reduce((total, value) => total + value, 0);
}
