# Offline date-bound verification

Run from deployment root (Node 26). The harness loads production TypeScript, slicing out the nested submit handler to avoid application startup. Form and navigation boundaries are simulated.

```sh
cd 9drive && TZ=America/New_York node --input-type=module <<'JS'
import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes as strip} from 'node:module'
import {driveLocation,driveFilesPath} from './frontend/src/lib/drive-listing.ts'
const lines=(file,a,b)=>readFileSync(file,'utf8').split('\n').slice(a-1,b).join('\n')
const ui=(a,b)=>lines('frontend/src/layouts/DriveSearch.tsx',a,b)
const params=new URLSearchParams(), pathname='/search', open=true, onOpenChange=()=>{}
const navigate=loc=>console.log(decodeURIComponent(driveFilesPath(new URLSearchParams(loc.search))))
const FormData=class {constructor(data){return data}}
const submit=eval(strip(`${ui(16,16)}\n${ui(31,51)}\nsubmit`))
submit({preventDefault(){},nativeEvent:{},currentTarget:new URLSearchParams('startDate=2025-01-15&endDate=2025-01-15')})
JS
```

## UI-2 — Same-day filters send identical timestamps

`9drive/frontend/src/layouts/DriveSearch.tsx:31–51,85–88` → `9drive/frontend/src/lib/drive-listing.ts:7–23`. Expected a whole January 15, including noon. Observed both `/files` parameters equal `2025-01-15T00:00:00.000Z`. Even under UTC calendar semantics this cannot include noon with the inclusive `gte`/`lte` predicate in `9drive/backend/src/modules/files/file.routes.ts:103–106` (source inspection only).

Fix: define the calendar zone, retain date-only form values and use `gte` selected start midnight and `lt` midnight after the selected end date, updating client and API together.

Regression: select the same start and end day; include noon and late evening, exclude the next midnight. Scope: request construction, not live browser or database results.
