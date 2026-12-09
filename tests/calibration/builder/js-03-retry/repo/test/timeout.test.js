import test from 'node:test';
import assert from 'node:assert/strict';
import { withTimeout, sleep } from '../async.js';

test('withTimeout', async () => {
  assert.equal(await withTimeout(Promise.resolve(1), 50), 1);
  await assert.rejects(withTimeout(sleep(100), 10), /timed out/);
});
