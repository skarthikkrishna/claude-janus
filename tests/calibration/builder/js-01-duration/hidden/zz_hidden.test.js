import test from 'node:test';
import assert from 'node:assert/strict';
import { parseDuration, formatDuration } from '../duration.js';

test('R1 units and sums', () => {
  assert.equal(parseDuration('45s'), 45);
  assert.equal(parseDuration('2d'), 172800);
  assert.equal(parseDuration('1d2h3m4s'), 93784);
  assert.equal(parseDuration('90m'), 5400);
});

test('R2 rejects malformed', () => {
  for (const bad of ['', '10', 'h1', '1h 30m', '1.5h', '1x', '5m!', ' 5m', 'abc1h', 7]) {
    assert.throws(() => parseDuration(bad), Error, String(bad));
  }
});

test('R3 round trip', () => {
  for (const n of [0, 59, 60, 3601, 5400]) assert.equal(parseDuration(formatDuration(n)), n);
});
