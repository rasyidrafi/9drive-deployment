# Drive listing — work before the first page

The default My Drive load requests `/files` without a folder filter (`9drive/frontend/src/pages/AllFilesPage.tsx:94,155–156`, `9drive/frontend/src/lib/drive-listing.ts:7–23`). The API returns every matching row in one array (`9drive/backend/src/modules/files/file.routes.ts:65–125`). `file-dto.ts:6–18` creates a thumbnail version for each. Rendering only visible tiles does not reduce this response.

### Observed on Node 26.15.1

| Matching rows | Uncompressed JSON bytes | Median handler + JSON time |
|---:|---:|---:|
| 100 | 51,681 | 2 ms |
| 10,000 | 5,226,681 | 89 ms |
| 50,000 | 26,266,681 | 419 ms |

Five timed iterations after one warm-up per size, rounded to milliseconds. The server did all of this work before returning the list. Times are local observations, not a production SLA or a claimed speedup. The repeatable result is that response size and DTO count grow with the complete library, even on initial load.

### Replay from the deployment root

The test invokes the actual route callback and DTO conversion. Only `findMany` is replaced with prebuilt owner rows. The test verifies the query shape before returning them. It measures conversion plus JSON serialization, **not** MySQL, network, React, compression or process startup. The compact fixture deliberately omits some columns; byte counts are for this fixture only.

```bash
cd 9drive/backend
env -i PATH="$PATH" DATABASE_URL=mysql://fixture@localhost/fixture FRONTEND_URL=http://localhost JWT_ACCESS_SECRET=fixture-only-fixture-only-fixture-only TOKEN_ENCRYPTION_KEY=fixture-only-fixture-only-fixture-only node --require tsx/cjs - <<'JS'
require('dotenv').config = () => ({parsed:{}})
const assert = require('node:assert/strict')
const {prisma} = require('./src/config/prisma.ts')
const {fileRouter} = require('./src/modules/files/file.routes.ts')
const get = fileRouter.stack.find(x=>x.route?.path==='/' && x.route.methods.get).route.stack.at(-1).handle
async function trial(n) {
  const rows=Array.from({length:n},(_,i)=>({id:`file-${i}`,userId:'u',provider:'google_drive',
    connectedAccountId:'a',providerFileId:`object-${i}`,checksum:null,folderId:null,folder:null,
    name:`photo-${i}.jpg`,sizeBytes:123456n,status:'active',createdAt:new Date(0),deletedAt:null,
    mimeType:'image/jpeg',connectedAccount:{id:'a',provider:'google_drive',email:'u@example.invalid'}}))
  prisma.file.findMany=async q=>{
    assert.deepEqual(q.where,{userId:'u',status:'active'}); assert.equal(q.take,undefined); return rows
  }
  let bytes; const times=[]
  for(let i=0;i<6;i++) {
    const start=performance.now()
    const json=await get({user:{id:'u'},query:{}},{json:JSON.stringify},e=>{throw e})
    if(i) times.push(performance.now()-start)
    bytes=Buffer.byteLength(json); assert.equal(JSON.parse(json).files.length,n)
  }
  console.log(n,bytes,Math.round(times.sort((a,b)=>a-b)[2]))
}
;(async()=>{for(const n of [100,10000,50000]) await trial(n)})()
JS
```

### Fix and acceptance test

Start with an opt-in paged endpoint and migrate the Drive consumer. Move sorting and filtering to the server, use a stable tie-breaker (`createdAt`, `id` for the default sort), and fetch the next page as the visible window approaches the end. Preserve total counts and whole-selection semantics explicitly. Check that a 50,000-row library converts only a page on first load and that traversal with tied timestamps returns each ID once. Measure real query plans before adding indexes.
