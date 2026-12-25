# Offline media verification

Paths below use `B = 9drive/backend/src/modules`.

### MED-1 — asynchronous source error

`B/files/file.routes.ts:490–495,515–528`. Expected a failed transfer with the process still running. After one input byte, the fixture raised `Error: fixture read`. Node reported an unhandled `error` on **Readable** and exited 1. This tests the input, not a separate archive error or production process supervision. Handle input and archive errors before piping/appending, abort all streams once, and forward the failure before headers or destroy the response after headers. Do not throw from the archive listener.

### MED-2 — incomplete ZIP

`B/files/file.routes.ts:480–486,515–525`. Expected both requested entries (`a`, `b`) or an explicit failure. With only row `a` returned, and separately with both rows but HTTP 503 for `b`, observed HTTP 200 and `[('a', b'ok')]`. Two 503s yielded HTTP 200 and `[]`. Python opened each ZIP and read every listed entry. No UI or actual deletion tested. Compare authorized rows with distinct requested IDs before streaming; fail rather than skip unavailable bodies, aborting an already-started transfer.

### Replay

From repository root, Node 26.15.1, installed backend dependencies and Python 3. Each case runs in a fresh process. Only loopback HTTP; source slices avoid loading app configuration. The ZIP route, schema, Google helpers, Express and Archiver are real. Authentication, database rows and Google responses are fixtures. The last case intentionally exits the disposable Node process with status 1.

```bash
cd 9drive/backend
for mode in missing mixed all stream; do
  echo "$mode"
  node --input-type=module - "$mode" <<'JS' || echo "exit $?"
import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import {execFileSync} from 'node:child_process'
import {Readable} from 'node:stream'
import express from 'express'
import {z} from 'zod'
import {ZipArchive} from 'archiver'
const mode = process.argv[2], fileRouter = express(), local = globalThis.fetch
function src(path,a,b) {
  return stripTypeScriptTypes(readFileSync(`src/modules/${path}.ts`,'utf8')
    .split('\n').slice(a-1,b).join('\n').replace(/^export /gm,''))
}
const route = (...args) => src('files/file.routes',...args)
const rows = ['a','b'].map(name => ({id:name,name,providerFileId:name,mimeType:'text/plain',provider:'google_drive'}))
const prisma = {file:{findMany:async()=>mode==='missing'?rows.slice(0,1):rows}}
const getAuthedGoogleClient = async()=>({getRequestHeaders:()=>({})})
function fetch(url) {
  if (mode==='stream') return new Response(new ReadableStream({start(c){
    c.enqueue(new Uint8Array([1])); setTimeout(()=>c.error(Error('fixture read')),50)
  }}))
  if (mode==='all'||mode==='mixed'&&url.includes('/b?')) return new Response(null,{status:503})
  return new Response('ok')
}
fileRouter.use(express.json(),(req,res,next)=>{req.user={id:'u'};next()})
eval([route(128,128),src('files/stream-google-file',13,32),route(478,530)].join('\n'))
const server = fileRouter.listen(0,'127.0.0.1')
await new Promise(resolve=>server.once('listening',resolve))
const base = `http://127.0.0.1:${server.address().port}`
{
  const r=await local(base+'/batch-download',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({fileIds:['a','b']})})
  console.log(r.status,execFileSync('python3',['-c',`import sys,io,zipfile
z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()))
print([(n,z.read(n)) for n in z.namelist()])`],{input:Buffer.from(await r.arrayBuffer())}).toString())
}
server.close()
JS
done
```
