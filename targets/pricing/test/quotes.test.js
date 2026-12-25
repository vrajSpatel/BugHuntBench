import test from 'node:test';
import assert from 'node:assert/strict';

import { QuoteBook, memoryStore } from '../src/quotes.js';

test('quotes get sequential ids', async () => {
  const book = new QuoteBook(memoryStore());
  const first = await book.save({ total: 100 });
  const second = await book.save({ total: 250 });
  assert.equal(first, 'Q-00001');
  assert.equal(second, 'Q-00002');
  assert.deepEqual(await book.get(second), { total: 250, id: 'Q-00002' });
});

test('custom prefix', async () => {
  const book = new QuoteBook(memoryStore(), { prefix: 'EST' });
  assert.equal(await book.save({ total: 1 }), 'EST-00001');
});

test('unknown quote', async () => {
  const book = new QuoteBook(memoryStore());
  await assert.rejects(book.get('Q-00042'), /unknown quote/);
});
