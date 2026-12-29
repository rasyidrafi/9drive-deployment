// Bun. Offline matcher and clustering reference. No API, provider, or database calls.
import assert from 'node:assert/strict'
import { readFileSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { loadProfileCatalog } from '../../9drive/backend/src/modules/ai/profile-catalog.ts'
import { withPeoplePolicy } from '../../9drive/backend/src/modules/ai/people/policy.ts'
import { applyAction } from '../../9drive/backend/src/modules/ai/people/actions.ts'
import { match } from '../../9drive/backend/src/modules/ai/people/match.ts'
import { linkage } from '../../9drive/backend/src/modules/ai/people/linkage.ts'
import { linkagePlan, applyLinkage } from '../../9drive/backend/src/modules/ai/people/linkage-book.ts'
import { faceProfileId as space } from '../../9drive/backend/tests/ai/face-fixture.ts'

await loadProfileCatalog()
const dir = process.env.PEOPLE_EVAL_DIR ?? `${homedir()}/.cache/9drive-people-eval`
const data = JSON.parse(readFileSync(`${dir}/oracle.json`, 'utf8'))
const buf = readFileSync(`${dir}/x.bin`)
const raw = new Float32Array(buf.buffer, buf.byteOffset, buf.length / 4)
const id = (i) => i.toString(16).padStart(64, '0')
const person = (i) => `00000000-0000-4000-8000-${i.toString().padStart(12, '0')}`
const signal = new AbortController().signal
const vectors = new Map()
function add(book, index, a = null) {
  const key = id(index)
  if (!vectors.has(key)) vectors.set(key, Array.from(raw.subarray(index * 512, index * 512 + 512)))
  const pid = a === null ? null : person(a)
  if (pid) book.people[pid] = { id: pid, hidden: false, name: null, coverId: null }
  book.faces[key] = {
    id: key,
    fileId: `file${index}`,
    resultId: `result${index}`,
    space,
    frames: [0],
    slot: 0,
    quality: data.quality[index],
    personId: pid,
    confirmed: pid !== null,
    rejected: [],
    skipped: false,
    suggestion: null,
  }
}
function initial(groups) {
  const book = { people: {}, faces: {} }
  groups.forEach((faces, a) => faces.forEach((i) => add(book, i, a)))
  return book
}
function group(book) {
  const plan = linkagePlan(book, { profileId: space, vectors })
  return applyLinkage(book, { plan, joins: linkage(plan.request, signal) })
}
function existing(book, i) {
  const target = id(i)
  const candidates = new Set(Object.keys(book.faces))
  return match(book, { target, complete: true, vectors, candidates }).faces[target].personId
}
function check() {
  const base = initial(data.gallery)
  let checked = 0
  // Stratify to include accepted unknowns. No probe is part of the gallery.
  for (const key of [0, 1, 2]) {
    const rows = data.probes
      .map((_, i) => i)
      .filter((i) => (data.known[i] ? 0 : data.v3[i] >= 0 ? 1 : 2) === key)
    for (let j = 0; j < Math.min(48, rows.length); j++) {
      const pos = rows[Math.floor((j * rows.length) / Math.min(48, rows.length))]
      const i = data.probes[pos]
      const b = { people: base.people, faces: { ...base.faces } }
      add(b, i)
      const pred = group(b).faces[id(i)].personId
      const exp = (x) => (x < 0 ? null : person(x))
      if (pred !== exp(data.v3[pos]) || existing(b, i) !== exp(data.bounded[pos])) throw Error('Replay drift')
      checked++
    }
  }
  return { checked, mismatches: 0 }
}
function undoImpact() {
  let stuck = 0,
    remaining = 0
  const B = person(10000)
  const base = initial(data.full)
  for (const [x, y, a] of data.inject) {
    const book = {
      people: { ...base.people, [B]: { id: B, hidden: false, name: null, coverId: null } },
      faces: { ...base.faces },
    }
    add(book, x)
    add(book, y)
    const active = new Set(Object.keys(book.faces))
    const move = (b, pid) => applyAction(b, { action: { type: 'move', personId: pid, ids: [id(x)] }, active })
    const wrong = group(move(book, person(a)))
    assert.ok(wrong.faces[id(y)].personId === person(a))
    const fixed = move(wrong, B)
    if (fixed.faces[id(y)].personId === person(a)) stuck++
    if (existing(fixed, y) === person(a)) remaining++
  }
  return {
    impacted: data.inject.length,
    immediately_still_wrong: stuck,
    after_bounded_still_in_target: remaining,
  }
}
function coldStart(chunks, seed) {
  const rows = data.cold.flat()
  for (let i = rows.length - 1; i > 0; i--) {
    seed = (Math.imul(1664525, seed) + 1013904223) >>> 0
    const j = seed % (i + 1)
    ;[rows[i], rows[j]] = [rows[j], rows[i]]
  }
  let book = initial([])
  for (let j = 0; j < chunks; j++) {
    for (const i of rows.slice(
      Math.floor((rows.length * j) / chunks),
      Math.floor((rows.length * (j + 1)) / chunks),
    ))
      add(book, i)
    book = group(book)
  }
  const truth = new Map(),
    pred = new Map(),
    sizes = new Map(),
    matrix = new Map()
  const inc = (map, k) => map.set(k, (map.get(k) ?? 0) + 1)
  let unassigned = 0
  data.cold.forEach((faces, a) =>
    faces.forEach((i) => {
      const p = book.faces[id(i)].personId
      if (!p) unassigned++
      const k = p ?? id(i)
      truth.set(i, a)
      pred.set(i, k)
      inc(sizes, k)
      inc(matrix, `${a}:${k}`)
    }),
  )
  let precision = 0,
    recall = 0
  for (const i of rows) {
    const common = matrix.get(`${truth.get(i)}:${pred.get(i)}`)
    precision += common / sizes.get(pred.get(i))
    recall += common / data.cold[truth.get(i)].length
  }
  const pairs = (counts) => Array.from(counts).reduce((s, n) => s + (n * (n - 1)) / 2, 0)
  const tp = pairs(matrix.values())
  return {
    chunks,
    n: rows.length,
    unassigned,
    tp,
    fp: pairs(sizes.values()) - tp,
    fn: pairs(data.cold.map((g) => g.length)) - tp,
    b3p: precision / rows.length,
    b3r: recall / rows.length,
  }
}
withPeoplePolicy(space, () => {
  const result = {
    oracle: check(),
    manual: undoImpact(),
    cold: [coldStart(1, 1), ...[1, 2, 3, 4, 5].map((seed) => coldStart(6, seed))],
  }
  writeFileSync(new URL('results/oracle.json', import.meta.url), JSON.stringify(result, null, 2) + '\n')
  console.log(result.oracle, result.manual, result.cold[0])
})
