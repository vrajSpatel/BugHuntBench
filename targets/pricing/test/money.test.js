import test from 'node:test';
import assert from 'node:assert/strict';

import { formatMoney, percentOf, splitAmount, sumCents, toCents } from '../src/money.js';

test('toCents rounds to the nearest cent', () => {
  assert.equal(toCents(19.99), 1999);
  assert.equal(toCents(0.1 + 0.2), 30);
  assert.throws(() => toCents('5'), TypeError);
});

test('formatMoney', () => {
  assert.equal(formatMoney(123456), '$1,234.56');
  assert.match(formatMoney(500, 'EUR', 'de-DE'), /5,00/);
});

test('percentOf rounds to whole cents', () => {
  assert.equal(percentOf(1999, 15), 300);
  assert.equal(percentOf(1000, 12.5), 125);
});

test('splitAmount spreads leftover cents', () => {
  assert.deepEqual(splitAmount(1000, 3), [334, 333, 333]);
  assert.equal(sumCents(splitAmount(1001, 4)), 1001);
  assert.throws(() => splitAmount(100, 0), RangeError);
});
