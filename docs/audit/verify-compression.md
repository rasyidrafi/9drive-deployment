# Offline compression verification

From `9drive/backend` with dependencies and generated Prisma client installed:

Production `maintainCompression`, S3 adapter and quota functions; only environment loading, Prisma calls and AWS transport are stubbed. Expected below means the desired recovery or efficiency target. Paths relative to `src/modules/`.

- **CMP-4** (`compression/maintenance.ts:20–32,61–62,79–83`, `compression/s3.ts:302`, `s3/s3.service.ts:242–270`): expect one two-page scan per affected account per pass. Observed two complete scans (four LISTs, two quota writes) for two promotions on one unlimited account. Coalesce refreshes by account with a durable retry marker.

This happens in a normal batch, without failure injection. Optimize only the redundant refreshes; preserve the per-object reference checks. No live latency or billing measurements. Successful replay prints `verified`.

```sh
env -i PATH="$PATH" DATABASE_URL=mysql://fixture@localhost/fixture FRONTEND_URL=http://localhost JWT_ACCESS_SECRET=fixture-only-fixture-only-fixture-only TOKEN_ENCRYPTION_KEY=fixture-only-fixture-only-fixture-only node --import tsx --input-type=commonjs <<'JS'
const assert = require('node:assert/strict')
require('dotenv').config = ()=>({parsed:{}})
const {S3Client} = require('@aws-sdk/client-s3')
const {prisma:p} = require('./src/config/prisma.ts')
const {encryptText} = require('./src/utils/crypto.ts')
const {maintainCompression} = require('./src/modules/compression/maintenance.ts')
const account = {id:'a',userId:'u',provider:'s3',status:'connected'}
const key = encryptText('dummy')
p.connectedAccount.findFirst = async()=>account
p.s3StorageConfig.findFirstOrThrow = async()=>({bucket:'fixture',region:'us-east-1',
  accessKeyIdEncrypted:key,secretAccessKeyEncrypted:key,quotaBytes:null})
const files = ['x','y'].map(id=>({id,providerFileId:id,connectedAccountId:'a',sizeBytes:1n,checksum:'v'}))
p.file.findFirst = async({where})=>files.find(f=>f.id===where.providerFileId)??null
p.compressionJob.findMany = async()=>[]
p.compressionJob.findUnique = async({where})=>{
  const file=files.find(f=>f.id===where.id)
  return file ? {file,fileId:file.id,status:'completed',objectId:file.id} : null
}
const rows=['promote','promote'].map((state,i)=>{
  const id=['x','y'][i]
  return {id,state,jobId:id,objectId:id,userId:'u',accountId:'a',nextCheck:new Date(0),
    bytes:1n,etag:'v'}
})
const events=[]
p.compressionObject.findMany = async()=>rows.slice()
p.compressionObject.updateMany = async({where,data})=>{
  Object.assign(rows.find(r=>r.id===where.id),data); return {count:1}
}
p.compressionObject.deleteMany = async({where})=>rows.splice(rows.findIndex(r=>r.id===where.id),1)
p.storageAccount.upsert = async()=>events.push('quota')
S3Client.prototype.send = async function(c){
  const {Key,ContinuationToken:t}=c.input
  if(c.constructor.name==='HeadObjectCommand'){
    events.push('head:'+Key); return {ContentLength:1,ETag:'v'}
  }
  events.push(c.constructor.name+':'+(t??'first'))
  return {Contents:[{Size:1}],NextContinuationToken:t?undefined:'second'}
}
maintainCompression().then(()=>{
  const scan=['ListObjectsV2Command:first','ListObjectsV2Command:second','quota']
  assert.deepEqual(events,['head:x',...scan,'head:y',...scan])
  assert.equal(rows.length,0)
  console.log('verified')
})
JS
```
