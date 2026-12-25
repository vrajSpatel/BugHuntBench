import { daysBetween } from './dates.js';
import { percentOf, sumCents } from './money.js';

// `tiers` must be sorted by minQty ascending, and the first tier should
// start at 1, e.g. [{ minQty: 1, unitCents: 500 }, { minQty: 10, unitCents: 450 }].
export function unitPriceFor(quantity, tiers) {
  let price = null;
  for (const tier of tiers) {
    if (quantity >= tier.minQty) price = tier.unitCents;
  }
  if (price === null) throw new RangeError(`no tier covers quantity ${quantity}`);
  return price;
}

export function applyDiscount(cents, percent) {
  if (percent < 0 || percent > 100) throw new RangeError(`bad discount: ${percent}`);
  return cents - percentOf(cents, percent);
}

// A coupon stops working at `expiresAt`. Coupons without a date never expire.
export function isCouponValid(coupon, now = new Date()) {
  if (!coupon.expiresAt) return true;
  return now < coupon.expiresAt;
}

export function applyCoupon(cents, coupon, now = new Date()) {
  if (!coupon) return cents;
  if (!isCouponValid(coupon, now)) return cents;
  if (coupon.minSpendCents && cents < coupon.minSpendCents) return cents;
  return applyDiscount(cents, coupon.percent);
}

// Late fees accrue at `dailyRate` percent per day and are capped at 10% of
// the invoice total unless the caller passes a different cap.
export function lateFee(invoice, paidOn, { dailyRate = 0.05, capPercent = 10 } = {}) {
  const daysLate = daysBetween(invoice.dueDate, paidOn);
  if (daysLate <= 0) return 0;
  return percentOf(invoice.totalCents, Math.min(daysLate * dailyRate, capPercent));
}

// lines: [{ sku, quantity, unitCents }]. Volume tiers, when given for a SKU,
// override the line's unitCents. taxRate is a fraction (0.15 for 15%).
export function quote(lines, { tiers = {}, coupon = null, taxRate = 0, now = new Date() } = {}) {
  const lineTotals = lines.map((line) => {
    const unit = tiers[line.sku] ? unitPriceFor(line.quantity, tiers[line.sku]) : line.unitCents;
    return unit * line.quantity;
  });
  const subtotal = sumCents(lineTotals);
  const discounted = applyCoupon(subtotal, coupon, now);
  const tax = percentOf(discounted, taxRate * 100);
  return { subtotal, discount: subtotal - discounted, tax, total: discounted + tax };
}
