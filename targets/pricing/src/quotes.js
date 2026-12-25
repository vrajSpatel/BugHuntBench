// Numbered quotes kept in an async key-value store: anything with get/set
// methods that return promises (memoryStore below in tests, Redis in prod).

export class QuoteBook {
  constructor(store, { prefix = 'Q' } = {}) {
    this.store = store;
    this.prefix = prefix;
    this._queue = Promise.resolve();
  }

  // Number allocation is serialized so two concurrent callers never get the
  // same number.
  nextNumber() {
    const run = this._queue.then(async () => {
      const last = (await this.store.get('quote-seq')) ?? 0;
      const next = last + 1;
      await this.store.set('quote-seq', next);
      return next;
    });
    this._queue = run.catch(() => {});
    return run;
  }

  async save(quote) {
    const number = await this.nextNumber();
    const id = `${this.prefix}-${String(number).padStart(5, '0')}`;
    await this.store.set(`quote:${id}`, { ...quote, id });
    return id;
  }

  async get(id) {
    const quote = await this.store.get(`quote:${id}`);
    if (!quote) throw new Error(`unknown quote ${id}`);
    return quote;
  }
}

export function memoryStore() {
  const data = new Map();
  const tick = () => new Promise((resolve) => setTimeout(resolve, 1));
  return {
    async get(key) {
      await tick();
      return data.get(key);
    },
    async set(key, value) {
      await tick();
      data.set(key, value);
    },
  };
}
