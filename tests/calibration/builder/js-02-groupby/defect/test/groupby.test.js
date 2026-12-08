import test from 'node:test';
import assert from 'node:assert/strict';
import { groupBy } from '../collections.js';

test('groupBy keeps key types and first-seen order', () => {
  const g = groupBy([3, 1, 2, 1], (n) => n);
  assert.deepEqual([...g.keys()], [3, 1, 2]);
  assert.deepEqual(g.get(1), [1, 1]);
});
