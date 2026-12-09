import test from 'node:test';
import assert from 'node:assert/strict';
import { matchRoute } from '../router.js';

test('params', () => {
  assert.deepEqual(matchRoute('/users/:id', '/users/42'), { id: '42' });
  assert.equal(matchRoute('/users/:id', '/users'), null);
});
