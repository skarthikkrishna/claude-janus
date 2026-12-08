import test from 'node:test';
import assert from 'node:assert/strict';
import { createRouter } from '../router.js';

test('exact route', () => {
  const r = createRouter();
  r.add('GET', '/health', 'h');
  assert.deepEqual(r.find('GET', '/health'), { handler: 'h', params: {} });
  assert.equal(r.find('POST', '/health'), null);
});
