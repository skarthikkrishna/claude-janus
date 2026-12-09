import test from 'node:test';
import assert from 'node:assert/strict';
import { retry } from '../async.js';

test('retry succeeds on the third attempt', async () => {
  let n = 0;
  const v = await retry(async () => { n++; if (n < 3) throw new Error('x'); return 'ok'; }, { delayMs: 1 });
  assert.equal(v, 'ok');
  assert.equal(n, 3);
});
