# Google sync: two reproduced state changes

`9drive/backend` paths below. The replay uses the existing Google-import test's database and Drive doubles. It invokes the real Express handler functions, sync service and public metadata check. The second sync uses the same remote IDs, names, checksums, sizes and parents as the first. No concurrent request is needed.

### LIFE-4 — A successful virtual move did not survive sync

Expected: retain the selected virtual folder for unchanged physical content (`9drive/README.md:82`, `9drive/AGENTS.md:251–252`). Observed: `PATCH /files/batch` returned `moved: 1`; `folderId` changed to `virtual`, then back to `null` after sync. `src/modules/files/file.routes.ts:130–136` changes the local placement only. `src/modules/google/google.service.ts:287–318` writes the provider parent mapping back to the row. This test concerns **move**, not rename.

Preserve an explicit virtual placement separately from discovered physical parents, or make moves provider-backed where possible and reject unsupported destinations before reporting success. Regression: require the selected placement after two unchanged scans and a rename.

### LIFE-1 — An enabled share returned metadata again after trash → sync

Observed: public metadata was available, then rejected with `SHARED_FILE_NOT_FOUND` after batch trash, then available after sync without explicit restore. The retained row changed from `deleted` to `active` and `deletedAt` returned to `null`. The share fixture represents an enabled, unexpired share on a connected account throughout. The test does **not** show revoked links working or actual download of bytes.

`src/modules/files/file.routes.ts:142–155` marks local rows; `src/modules/google/google.service.ts:258,303–318` includes deleted rows and reactivates them. `src/modules/public/public.routes.ts:11–29` checks the resulting state. `9drive/AGENTS.md:252` makes Drive authoritative for physical files; whether discovery should also restore **sharing** is a product decision. Treat this as a reproduced behavior requiring that decision, not a proven violation of an explicit restore policy. If trash must persist, distinguish intentional tombstones from provider absence and test that only explicit restore reopens the share.

### Replay from the deployment root

This runs only the import fixture, compiling an instrumented copy in memory. The added assertions check the **current** behavior, not the desired regression contract. No files are patched.

```bash
cd 9drive/backend
node --require tsx/cjs - <<'JS'
const fs = require('fs'), path = require('path'), Module = require('module')
const filename = path.resolve('tests/audit-memory.ts')
let s = fs.readFileSync('tests/media-queue.test.ts','utf8')
s = s.slice(0,s.indexOf("test('")) + s.slice(s.indexOf("test('Google import"))
s = s.replace("  remote[0].name = 'renamed.jpg'", `
  const {fileRouter} = require('../src/modules/files/file.routes.js')
  const {publicRouter} = require('../src/modules/public/public.routes.js')
  const handler = (r,p,m) => r.stack.find(x=>x.route?.path===p && x.route.methods[m]).route.stack.at(-1).handle
  const row = records.get('existing')!
  replace(t, prisma.folder, 'findFirstOrThrow', async()=>({id:'virtual',userId:'owner',deletedAt:null}))
  replace(t, prisma.auditLog, 'create', async()=>({}))
  replace(t, prisma.fileShare, 'findFirst', async()=>({file:row}))
  replace(t, prisma.file, 'updateMany', async({where,data})=>{
    assert.equal(where.userId,row.userId); assert.equal(where.status,row.status)
    assert.deepEqual(where.id.in,[row.id]); Object.assign(row,data); return {count:1}
  })
  const req = {user:{id:'owner'},body:{fileIds:[row.id],folderId:'virtual'}}
  const res = {json:x=>x}, fail = e=>{throw e}
  const lookup = ()=>handler(publicRouter,'/files/:token','get')({params:{token:'fixture'}},res,e=>e.code)
  const sync = ()=>syncGoogleAppFolderFiles('account','owner')
  assert.equal((await handler(fileRouter,'/batch','patch')(req,res,fail)).moved,1)
  assert.equal(row.folderId,'virtual'); await sync(); assert.equal(row.folderId,null)
  assert.equal((await lookup()).file.id,row.id)
  assert.equal((await handler(fileRouter,'/batch','delete')(req,res,fail)).deleted,1)
  assert.equal(row.status,'deleted'); assert.equal(await lookup(),'SHARED_FILE_NOT_FOUND')
  await sync(); assert.equal(row.status,'active'); assert.equal(row.deletedAt,null)
  assert.equal((await lookup()).file.id,row.id)
  console.log('move reset; share available -> unavailable -> available')
  remote[0].name = 'renamed.jpg'`)
const m = new Module(filename); m.filename=filename; m.paths=Module._nodeModulePaths(path.dirname(filename))
m._compile(require('esbuild').transformSync(s,{loader:'ts',format:'cjs'}).code,filename)
JS
```
