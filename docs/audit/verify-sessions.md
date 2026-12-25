# Sessions — offline verification

Paths relative to `9drive/`. Run from deployment root with Node 26 and the installed backend TypeScript dependency. The script transpiles production modules in memory, substitutes an empty Vite environment and injects only fixture dependencies. Assertions describe the observed defects.

## SES-2 — HTTP 503 on refresh clears local credentials

`frontend/src/lib/api.ts:37–54,220–245`, `frontend/src/lib/auth.ts:56–59`. Expected: retain the session on transient renewal failure and report the 503. Observed: two concurrent requests received 401, one refresh received 503, both callers saw 401 and all three storage entries disappeared. No real token validity, middleware or network rejection tested. Fix: throw on transient refresh failure before original-401 handling; clear only on definitive rejection of the current credentials.

```bash
node --input-type=commonjs <<'JS'
const ts = require('./9drive/backend/node_modules/typescript')
const assert = require('node:assert/strict')
function load(file, deps = {}) {
  const src = require('node:fs').readFileSync(`9drive/${file}.ts`, 'utf8')
  const js = ts.transpile(src.replaceAll('import.meta.env', '({})'), {
    module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022
  })
  const out = {}
  new Function('exports', 'require', js)(out, id => deps[id] ?? {})
  return out
}
async function run() {
  const store = new Map(), calls = []
  Object.defineProperty(globalThis, 'localStorage', {value: {
    getItem: k => store.get(k) ?? null, setItem: (k,v) => store.set(k,v),
    removeItem: k => store.delete(k)
  }})
  globalThis.fetch = async url => {
    const status = url.endsWith('/auth/refresh') ? 503 : 401
    calls.push(status)
    return Response.json({}, {status})
  }
  const auth = load('frontend/src/lib/auth')
  const {apiFetch} = load('frontend/src/lib/api', {'./auth': auth})
  auth.setAuthSession('a','r',{id:'u'})
  assert.equal(store.size, 3)
  const results = await Promise.allSettled([apiFetch('/a'), apiFetch('/b')])
  assert.deepEqual(calls, [401,401,503])
  assert.deepEqual(results.map(r => r.reason.status), [401,401])
  assert.equal(store.size, 0)
  console.log('SES-2 reproduced')

}
run().catch(e => { console.error(e); process.exitCode = 1 })
JS
```
