import test from 'node:test';
import assert from 'node:assert/strict';
import { groupBy } from '../collections.js';

test('R1 keys keep their type', () => {
  const g = groupBy([1, '1', true, 'true', null], (x) => x);
  assert.equal(g.size, 5);
  assert.deepEqual(g.get(1), [1]);
  assert.deepEqual(g.get('1'), ['1']);
  const obj = {};
  assert.deepEqual(groupBy([obj], () => obj).get(obj), [obj]);
});

test('R2 first-seen key order, items in input order', () => {
  const g = groupBy(['b1', 'a1', '10', 'b2', '2'], (s) => (/^\d/.test(s) ? Number(s) : s[0]));
  assert.deepEqual([...g.keys()], ['b', 'a', 10, 2]);
  assert.deepEqual(g.get('b'), ['b1', 'b2']);
});

test('R3 input untouched and empty input', () => {
  const items = [{ k: 1 }];
  groupBy(items, (x) => x.k);
  assert.deepEqual(items, [{ k: 1 }]);
  assert.equal(groupBy([], (x) => x).size, 0);
});
