import test from 'node:test';
import assert from 'node:assert/strict';
import { parseDuration } from '../duration.js';

test('parseDuration', () => {
  assert.equal(parseDuration('1h30m'), 5400);
  assert.throws(() => parseDuration('soon'));
});
