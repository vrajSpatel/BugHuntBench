// Exchange rates with a small in-memory cache. `fetchRate(from, to)` is
// injected so this can be tested without the network; it returns a Promise
// that resolves to a number.

export class RateService {
  constructor(fetchRate, { ttlMs = 60 * 60 * 1000, clock = () => Date.now() } = {}) {
    this.fetchRate = fetchRate;
    this.ttlMs = ttlMs;
    this.clock = clock;
    this.cache = new Map();
  }

  async getRate(from, to) {
    if (from === to) return 1;
    const key = `${from}->${to}`;
    const hit = this.cache.get(key);
    if (hit && this.clock() - hit.at < this.ttlMs) return hit.rate;

    const rate = await this.fetchRate(from, to);
    if (typeof rate !== 'number' || !(rate > 0)) {
      throw new Error(`bad rate for ${key}: ${rate}`);
    }
    this.cache.set(key, { rate, at: this.clock() });
    return rate;
  }

  async convert(cents, from, to) {
    const rate = await this.getRate(from, to);
    return Math.round(cents * rate);
  }

  // amounts: [{ cents, currency }]. Returns the total in `to`.
  async convertAll(amounts, to) {
    const converted = await Promise.all(amounts.map((a) => this.convert(a.cents, a.currency, to)));
    return converted.reduce((sum, cents) => sum + cents, 0);
  }
}
