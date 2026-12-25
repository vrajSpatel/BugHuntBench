import test from 'node:test';
import assert from 'node:assert/strict';

import {
  addBusinessDays,
  addDays,
  daysBetween,
  daysInMonth,
  isSameDay,
  isWeekend,
  parseISODate,
  startOfMonth,
  toISODate,
} from '../src/dates.js';

test('parseISODate and toISODate round-trip', () => {
  assert.equal(toISODate(parseISODate('2026-03-09')), '2026-03-09');
  assert.equal(toISODate(addDays(parseISODate('2026-12-31'), 1)), '2027-01-01');
});

test('parseISODate rejects junk and impossible days', () => {
  assert.throws(() => parseISODate('03/09/2026'), RangeError);
  assert.throws(() => parseISODate('2026-02-30'), RangeError);
});

test('addBusinessDays skips weekends', () => {
  const friday = parseISODate('2026-03-06');
  assert.equal(toISODate(addBusinessDays(friday, 1)), '2026-03-09');
  assert.equal(toISODate(addBusinessDays(friday, 5)), '2026-03-13');
});

test('daysBetween counts calendar days', () => {
  assert.equal(daysBetween(parseISODate('2026-01-30'), parseISODate('2026-03-02')), 31);
});

test('daysInMonth handles leap years', () => {
  assert.equal(daysInMonth(2024, 2), 29);
  assert.equal(daysInMonth(2026, 2), 28);
  assert.equal(daysInMonth(2026, 12), 31);
});

test('isSameDay compares calendar dates', () => {
  assert.ok(isSameDay(new Date('2026-05-01T00:00:00Z'), new Date('2026-05-01T23:59:59Z')));
  assert.ok(!isSameDay(new Date('2026-05-01T23:59:59Z'), new Date('2026-05-02T00:00:00Z')));
});

test('startOfMonth and isWeekend', () => {
  assert.equal(toISODate(startOfMonth(parseISODate('2026-07-19'))), '2026-07-01');
  assert.ok(isWeekend(parseISODate('2026-07-19')));
  assert.ok(!isWeekend(parseISODate('2026-07-20')));
});
