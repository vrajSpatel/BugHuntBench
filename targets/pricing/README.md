# pricekit

Date and pricing helpers for quotes and invoices. No dependencies, tests use
the built-in `node:test` runner (`npm test`, Node 20+).

- `dates.js`: ISO date parsing/formatting, business days, month lengths. All UTC.
- `money.js`: integer-cent helpers, formatting, installment splitting.
- `pricing.js`: volume tiers, discounts, coupons, late fees, `quote()`.
- `rates.js`: exchange rates with a TTL cache around an injected fetcher.
- `quotes.js`: numbered quotes stored in an async key-value store.

```js
import { quote } from 'pricekit';

quote([{ sku: 'TAPE', quantity: 2, unitCents: 350 }], { taxRate: 0.15 });
// { subtotal: 700, discount: 0, tax: 105, total: 805 }
```
