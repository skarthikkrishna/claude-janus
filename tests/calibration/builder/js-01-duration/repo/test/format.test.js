import test from 'node:test';
import assert from 'node:assert/strict';
import { formatDuration } from '../duration.js';

test('formatDuration', () => {
  assert.equal(formatDuration(0), '0s');
  assert.equal(formatDuration(5400), '1h30m');
});
