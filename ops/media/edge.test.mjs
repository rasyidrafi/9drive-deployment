import assert from 'node:assert/strict'
import { afterEach, test } from 'bun:test'
import worker from './edge.mjs'

const originalFetch = globalThis.fetch
const originalCaches = Object.getOwnPropertyDescriptor(globalThis, 'caches')
afterEach(() => {
  globalThis.fetch = originalFetch
  if (originalCaches) Object.defineProperty(globalThis, 'caches', originalCaches)
  else delete globalThis.caches
})

test('a warm edge checks access every time and never publishes internal keys', async () => {
  const entries = new Map()
  const ctx = { waitUntil: p => pending.push(p) }
  const pending = []
  globalThis.caches = { default: {
    match: async key => entries.get(key.url)?.clone(),
    put: async (key, value) => entries.set(key.url, value),
  } }
  let active = true, bodies = 0, checks = 0
  globalThis.fetch = async (_, init) => {
    const head = init?.method === 'HEAD'
    if (head) checks++
    else bodies++
    return new Response(head ? null : 'segment', { status: active ? 200 : 404,
      headers: { 'X-Rendition-Version': 'a'.repeat(64), 'Cache-Control': 'private, no-store' } })
  }
  const get = url => worker.fetch(new Request(url), {}, ctx)
  const asset = 'https://drive.example/api/files/preview/opaque/hls/480p/0001.m4s'
  assert.equal(await (await get(asset)).text(), 'segment')
  await Promise.all(pending)
  assert.equal(entries.size, 1)
  const hit = await get(asset)
  assert.equal(hit.headers.get('Cache-Control'), 'private, no-store')
  assert.equal(await hit.text(), 'segment')
  assert.equal((await get([...entries.keys()][0])).status, 404)
  active = false
  assert.equal((await get(asset)).status, 404)
  assert.equal(checks, 3)
  assert.equal(bodies, 1)
})
