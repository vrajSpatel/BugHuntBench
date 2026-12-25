import test from 'node:test';
import assert from 'node:assert/strict';

import { applyCoupon, applyDiscount, lateFee, quote, unitPriceFor } from '../src/pricing.js';

const tiers = [
  { minQty: 1, unitCents: 500 },
  { minQty: 10, unitCents: 450 },
  { minQty: 100, unitCents: 400 },
];

test('unitPriceFor picks the highest tier reached', () => {
  assert.equal(unitPriceFor(1, tiers), 500);
  assert.equal(unitPriceFor(9, tiers), 500);
  assert.equal(unitPriceFor(10, tiers), 450);
  assert.equal(unitPriceFor(250, tiers), 400);
  assert.throws(() => unitPriceFor(0, tiers), RangeError);
});

test('applyDiscount', () => {
  assert.equal(applyDiscount(2000, 25), 1500);
  assert.throws(() => applyDiscount(2000, 120), RangeError);
});

test('applyCoupon respects expiry and minimum spend', () => {
  const now = new Date('2026-06-01T12:00:00Z');
  const coupon = { percent: 10, expiresAt: new Date('2026-06-30T00:00:00Z'), minSpendCents: 5000 };
  assert.equal(applyCoupon(10000, coupon, now), 9000);
  assert.equal(applyCoupon(4000, coupon, now), 4000);
  assert.equal(applyCoupon(10000, { ...coupon, expiresAt: new Date('2026-05-01T00:00:00Z') }, now), 10000);
});

test('lateFee accrues per day late', () => {
  const invoice = { totalCents: 100000, dueDate: new Date('2026-01-31T00:00:00Z') };
  assert.equal(lateFee(invoice, new Date('2026-02-10T00:00:00Z')), 500);
  assert.equal(lateFee(invoice, new Date('2026-01-20T00:00:00Z')), 0);
});

test('quote applies tiers and tax', () => {
  const result = quote(
    [
      { sku: 'BOX', quantity: 12, unitCents: 0 },
      { sku: 'TAPE', quantity: 2, unitCents: 350 },
    ],
    { tiers: { BOX: tiers }, taxRate: 0.15 },
  );
  // 12 * 450 + 2 * 350 = 6100, plus 15% tax
  assert.deepEqual(result, { subtotal: 6100, discount: 0, tax: 915, total: 7015 });
});

test('quote with a coupon', () => {
  const now = new Date('2026-06-01T00:00:00Z');
  const result = quote([{ sku: 'TAPE', quantity: 20, unitCents: 350 }], {
    coupon: { percent: 20 },
    now,
  });
  assert.deepEqual(result, { subtotal: 7000, discount: 1400, tax: 0, total: 5600 });
});
