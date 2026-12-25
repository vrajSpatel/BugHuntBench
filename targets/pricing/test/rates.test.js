import test from 'node:test';
import assert from 'node:assert/strict';

import { RateService } from '../src/rates.js';

test('convert uses the fetched rate and caches it', async () => {
  let calls = 0;
  const rates = new RateService(async () => {
    calls += 1;
    return 0.73;
  });
  assert.equal(await rates.convert(10000, 'CAD', 'USD'), 7300);
  assert.equal(await rates.convert(500, 'CAD', 'USD'), 365);
  assert.equal(calls, 1);
});

test('same currency needs no lookup', async () => {
  const rates = new RateService(async () => {
    throw new Error('should not be called');
  });
  assert.equal(await rates.convert(1234, 'EUR', 'EUR'), 1234);
});

test('cached rates expire after the ttl', async () => {
  let now = 0;
  let calls = 0;
  const rates = new RateService(
    async () => {
      calls += 1;
      return 1.1;
    },
    { ttlMs: 1000, clock: () => now },
  );
  await rates.getRate('USD', 'CAD');
  now = 999;
  await rates.getRate('USD', 'CAD');
  now = 1500;
  await rates.getRate('USD', 'CAD');
  assert.equal(calls, 2);
});

test('bad rates are rejected', async () => {
  const rates = new RateService(async () => 0);
  await assert.rejects(rates.getRate('USD', 'XYZ'), /bad rate/);
});

test('convertAll sums converted amounts', async () => {
  const table = { 'CAD->USD': 0.75, 'EUR->USD': 1.1 };
  const rates = new RateService(async (from, to) => table[`${from}->${to}`]);
  const total = await rates.convertAll(
    [
      { cents: 1000, currency: 'CAD' },
      { cents: 1000, currency: 'EUR' },
      { cents: 1000, currency: 'USD' },
    ],
    'USD',
  );
  assert.equal(total, 750 + 1100 + 1000);
});
