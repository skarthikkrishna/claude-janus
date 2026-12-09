import test from 'node:test';
import assert from 'node:assert/strict';
import { retry } from '../async.js';

test('R1 calls fn with the attempt number and returns its value', async () => {
  const seen = [];
  const v = await retry(async (i) => { seen.push(i); if (i < 2) throw new Error('no'); return i * 10; }, { delayMs: 1 });
  assert.equal(v, 20);
  assert.deepEqual(seen, [1, 2]);
});

test('R2 at most `attempts` calls, then the last error', async () => {
  let n = 0;
  await assert.rejects(retry(async () => { n++; throw new Error(`e${n}`); }, { attempts: 4, delayMs: 1 }), /e4/);
  assert.equal(n, 4);
});

test('R3 backoff waits delayMs, then times factor', async () => {
  const t0 = Date.now();
  let n = 0;
  await assert.rejects(retry(async () => { n++; throw new Error('z'); }, { attempts: 3, delayMs: 40, factor: 3 }));
  const took = Date.now() - t0;
  assert.ok(took >= 150 && took < 400, `took ${took} ms`);
});

test('R4 shouldRetry false stops at once', async () => {
  let n = 0;
  await assert.rejects(retry(async () => { n++; throw new TypeError('fatal'); }, { attempts: 5, delayMs: 1, shouldRetry: (e) => !(e instanceof TypeError) }), TypeError);
  assert.equal(n, 1);
});

test('R5 bad attempts is a RangeError before any call', async () => {
  let n = 0;
  for (const attempts of [0, -1, 1.5]) {
    await assert.rejects(retry(async () => { n++; }, { attempts }), RangeError);
  }
  assert.equal(n, 0);
});
