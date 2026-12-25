// Calendar helpers. Everything here works on UTC dates so results are the
// same on a laptop in Halifax and on a CI box running in UTC.

export const MS_PER_DAY = 24 * 60 * 60 * 1000;

export function parseISODate(text) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
  if (!match) throw new RangeError(`not an ISO date: ${text}`);
  const [year, month, day] = match.slice(1).map(Number);
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.getUTCMonth() !== month - 1) throw new RangeError(`no such day: ${text}`);
  return date;
}

export function toISODate(date) {
  const y = date.getUTCFullYear();
  const m = String(date.getUTCMonth() + 1).padStart(2, '0');
  const d = String(date.getUTCDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function addDays(date, days) {
  return new Date(date.getTime() + days * MS_PER_DAY);
}

export function isWeekend(date) {
  const day = date.getUTCDay();
  return day === 0 || day === 6;
}

export function addBusinessDays(date, days) {
  let current = date;
  let added = 0;
  while (added < days) {
    current = addDays(current, 1);
    if (!isWeekend(current)) added += 1;
  }
  return current;
}

export function daysBetween(start, end) {
  return Math.round((end.getTime() - start.getTime()) / MS_PER_DAY);
}

export function daysInMonth(year, month) {
  // month is 1-12. Day 0 of the following month is the last day of this one.
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

export function isSameDay(a, b) {
  return toISODate(a) === toISODate(b);
}

export function startOfMonth(date) {
  return new Date(Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), 1));
}
