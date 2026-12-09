import test from 'node:test';
import assert from 'node:assert/strict';
import { matchRoute, createRouter } from '../router.js';

test('R1 named params', () => {
  assert.deepEqual(matchRoute('/u/:uid/posts/:pid', '/u/7/posts/abc'), { uid: '7', pid: 'abc' });
  assert.deepEqual(matchRoute('/health', '/health'), {});
});

test('R2 segment counts and literals must match', () => {
  assert.equal(matchRoute('/u/:id', '/u/1/x'), null);
  assert.equal(matchRoute('/u/:id', '/v/1'), null);
  assert.equal(matchRoute('/u/:id', '/u/'), null);
  assert.equal(matchRoute('/health', '/health/'), null);
});

test('R3 params are URI-decoded', () => {
  assert.deepEqual(matchRoute('/f/:name', '/f/a%20b%2Fc'), { name: 'a b/c' });
});

test('R4 router returns the first matching route with params', () => {
  const r = createRouter();
  r.add('GET', '/u/me', 'me');
  r.add('GET', '/u/:id', 'byId');
  assert.deepEqual(r.find('GET', '/u/me'), { handler: 'me', params: {} });
  assert.deepEqual(r.find('GET', '/u/9'), { handler: 'byId', params: { id: '9' } });
});
