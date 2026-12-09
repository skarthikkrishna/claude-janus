// Collection helpers for report building.

export function chunk(items, size) {
  const out = [];
  for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
  return out;
}

// groupBy(items, keyFn) -> Map from key to the items with that key, in input order.
export function groupBy(items, keyFn) {
  const groups = new Map();
  for (const item of items) {
    const key = String(keyFn(item));
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(item);
  }
  return groups;
}
