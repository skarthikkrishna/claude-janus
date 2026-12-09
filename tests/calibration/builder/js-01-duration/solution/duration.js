// Duration helpers for the scheduler config.

export function formatDuration(seconds) {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = seconds % 60;
  return [h && `${h}h`, m && `${m}m`, (s || (!h && !m)) && `${s}s`].filter(Boolean).join('');
}

const UNITS = { d: 86400, h: 3600, m: 60, s: 1 };

export function parseDuration(text) {
  if (typeof text !== 'string' || !/^(\d+[dhms])+$/.test(text)) {
    throw new Error(`invalid duration: ${text}`);
  }
  let total = 0;
  for (const [, n, unit] of text.matchAll(/(\d+)([dhms])/g)) {
    total += Number(n) * UNITS[unit];
  }
  return total;
}
