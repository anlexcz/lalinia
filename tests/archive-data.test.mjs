import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';

const base = new URL('../data/archive/', import.meta.url);
const bytes = name => readFileSync(new URL(name, base));
const read = name => JSON.parse(bytes(name));
const manifest = read('manifest.json');

test('manifest names valid JSON, with exact byte counts and hashes', () => {
  for (const [name, entry] of Object.entries(manifest.files)) {
    const value = read(name);
    assert.equal(bytes(name).length, entry.bytes, name);
    assert.equal(createHash('sha256').update(bytes(name)).digest('hex'), entry.sha256, name);
    if (entry.layout === 'header_then_rows') {
      assert.equal(value.length - 1, entry.records, name);
      assert.deepEqual(value[0], entry.columns, name);
    }
  }
});

test('step timeline has both endpoints and matches five final table results', () => {
  const {start, end, rows, fields, team_ids} = read('timeline-changes.json');
  assert.equal(rows[0][0], 0);
  assert.equal(rows.at(-1)[0], (Date.parse(end) - Date.parse(start)) / 60_000);
  const state = new Map();
  let prev = -1;
  for (const [minute, patch] of rows) {
    assert.ok(Number.isInteger(minute) && minute > prev);
    prev = minute;
    for (const [team, ...values] of patch) {
      assert.ok(team_ids.includes(team));
      assert.equal(values.length, fields.length);
      assert.ok(values.every(Number.isInteger));
      assert.notDeepEqual(state.get(team), values);
      state.set(team, values);
    }
  }
  for (const [id, , ...scores] of read('results.json').slice(1)) {
    const vector = state.get(Number(id));
    assert.deepEqual(['tram', 'train', 'metro', 'area', 'total'].map(f => vector[fields.indexOf(f)]),
                     scores.slice(5, 10).map(Number));
  }
});

test('all ticket rows conserve inventory and match published daily and final totals', () => {
  const {rows, daily, daily_limit: limit} = read('tickets.json');
  const states = new Map();
  const events = new Map(read('events.json').slice(1).map((r, i) => [r[0], i]));
  const days = new Map();
  let time = -Infinity, pos = -1, allocations = 0, charges = 0;
  for (const [stamp, action, id, day, entries] of rows) {
    assert.ok(Date.parse(stamp) >= time);
    time = Date.parse(stamp);
    if (action === 'allocation') {
      allocations++;
      assert.equal(day, allocations);
      assert.ok(stamp.endsWith('T03:00:00+01:00'));
      assert.equal(entries.length, 5);
    }
    if (id !== null) {
      assert.ok(events.get(id) > pos);
      pos = events.get(id);
      charges++;
    }
    for (const [team, available, granted, spent, cum, expired] of entries) {
      const [oldAvailable, oldSpent, oldCum] = states.get(team) ?? [0, 0, 0];
      assert.equal(available, oldAvailable + granted - (cum-oldCum) - expired);
      assert.ok(available >= 0 && available <= limit);
      assert.equal(spent, action === 'allocation' ? 0 : oldSpent + cum-oldCum);
      if (day > 0) days.set(`${day}/${team}`, spent);
      states.set(team, [available, spent, cum]);
    }
  }
  assert.equal(charges, 1010);
  assert.equal(allocations, 14);
  assert.equal(rows.at(-1)[1], 'closure');
  assert.equal(daily.length, 70);
  for (const {game_day, team_id, spent, unused} of daily) {
    assert.equal(spent + unused, limit);
    assert.equal(days.get(`${game_day}/${team_id}`), spent);
  }
  assert.equal([...states.values()].reduce((s, v) => s + v[2], 0), 4336);
});
