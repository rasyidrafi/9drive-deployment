// Only in-memory action costs; no database, jobs, or inference. Not an API benchmark.
import assert from 'node:assert/strict'
import { writeFileSync } from 'node:fs'
import { applyAction } from '../../9drive/backend/src/modules/ai/people/actions.ts'
import { loadProfileCatalog } from '../../9drive/backend/src/modules/ai/profile-catalog.ts'
import { withPeoplePolicy } from '../../9drive/backend/src/modules/ai/people/policy.ts'
import { representatives } from '../../9drive/backend/src/modules/ai/people/representatives.ts'
import { faceProfileId as space } from '../../9drive/backend/tests/ai/face-fixture.ts'
await loadProfileCatalog()
const A = crypto.randomUUID(),
  B = crypto.randomUUID(),
  id = (i) => i.toString(16).padStart(64, '0'),
  target = id(0)
const person = (id) => ({ id, name: null, coverId: null, hidden: false })
const people = { [A]: person(A), [B]: person(B) }
const action = { type: 'move', ids: [target], personId: B }
function time(fn) {
  const ms = []
  for (let i = 0; i < 36; i++) {
    const start = performance.now()
    const ok = fn()
    const delta = performance.now() - start
    assert.ok(ok)
    if (i >= 5) ms.push(delta)
  }
  ms.sort((a, b) => a - b)
  return [ms[15], ms[29]].map((t) => Number(t.toFixed(5)))
}
withPeoplePolicy(space, () => {
  const results = []
  for (const n of [1000, 10000, 100000]) {
    const faces = {},
      list = []
    for (let i = 0; i < n; i++) {
      const k = id(i)
      const face = {
        id: k,
        fileId: `file${i}`,
        resultId: `r${i}`,
        space,
        frames: [0],
        slot: 0,
        personId: A,
        quality: 0.5 + (0.5 * ((i * 10103) % 12919)) / 12919,
        confirmed: true,
        skipped: false,
        rejected: [],
        suggestion: null,
      }
      faces[k] = face
      list.push(face)
    }
    const book = { faces, people },
      active = new Set(Object.keys(faces))
    const slim = { faces: { [target]: faces[target] }, people }
    const full = () => applyAction(book, { action, active }).faces[target]
    const local = () => applyAction(slim, { action, active }).faces[target]
    assert.deepEqual(full(), local())
    const old = time(() => full().personId === B)
    const reduced = time(() => local().personId === B)
    const refs = time(() => representatives(list, A).positive.length === 12)
    results.push({ n, full_ms: old, subset_ms: reduced, select_ms: refs })
    let current = slim
    for (let i = 0; i < 1000; i++) {
      const personId = i % 2 === 0 ? B : A
      current = applyAction(current, { active, action: { ...action, personId } })
      assert.equal(current.faces[target].personId, personId)
      assert.deepEqual(current.faces[target].rejected, [personId === A ? B : A])
    }
  }
  console.log(results)
  writeFileSync(
    new URL('results/cost.json', import.meta.url),
    JSON.stringify({ bun: Bun.version, round_trip_moves: 1000, results }, null, 2) + '\n',
  )
})
