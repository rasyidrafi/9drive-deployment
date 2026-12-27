# 9Drive · Rencana arsitektur AI lintas generasi model

**Status: proposal implementasi, bukan perubahan runtime.** Berlaku untuk checkout deployment `81a1ed6`, submodule `9drive` `1fbf64ba` beserta perubahan lokal UI Settings. Menggantikan rekomendasi rollout `report.md` untuk konteks **belum ada data riil**. Dokumen pertama tetap berguna sebagai audit pipeline A. Semua tanggal dan nama orang dalam contoh bersifat ilustratif.

**Rekomendasi:** satu profil default per pemilik per task yang membutuhkan model tertentu; banyak profil historis tetap dapat dibaca. Inferensi, vektor dan clustering terpisah. Pengguna dapat menautkan cluster ke satu identitas miliknya. Pergantian model mengubah tujuan unggahan baru, bukan isi album lama. Tidak perlu migrasi biometrik A → S, menyamakan dimensi, menyalin label, atau menjalankan dua model bersamaan.

**Konsekuensi keputusan greenfield:** bangun satu skema akhir dan satu jalur eksekusi. Tidak ada importer data dummy, dual-write, parser alternatif, fallback profil A, UI lama tersembunyi, atau layanan migrasi yang tersisa. Ini berbeda dari kewajiban produk setelah rilis: **data yang dibuat dengan sistem baru wajib tetap terbaca ketika modelnya pensiun**. Membaca hasil historis adalah fitur inti, bukan compatibility layer untuk kode pra-rilis.

## 1. Perilaku yang harus bisa didemonstrasikan

| Kejadian | Keadaan yang terlihat | Operasi yang tidak terjadi |
|---|---|---|
| 1 Jan 2026, owner memilih Face A | Foto pertama dianalisis A. Pengguna memberi nama cluster A7 → identitas P1 “Rizky”. | Nama tidak masuk ke model atau payload indeks. |
| 6 Mar 2028, beralih ke S | UI menunjukkan S untuk unggahan baru; A tetap ada beserta foto dan kurasi. | Tidak ada reprocessing, reset, pemindahan cluster atau penghapusan koleksi. |
| Foto diunggah sebelum switch, baru dijadwalkan sesudahnya | Tetap A menurut waktu upload di database. Jika worker A hilang, tampilkan tertunda beserta pilihan pembatalan. | Tidak dilempar ke S. |
| S membentuk S3 | Tampil sebagai kelompok tersendiri dengan label S. Saat diberi nama, pengguna boleh memilih P1 atau membuat P2 yang juga bernama Rizky. | Kesamaan ejaan, tanggal, slot atau vektor bukan persetujuan link. |
| Pengguna menautkan S3 → P1 | Satu kartu Rizky di **Semua**; A7 dan S3 tetap dua kelompok di **Per model**. Foto yang sama di kedua profil dihitung sekali. | Link tidak menambah positive evidence atau menggabungkan centroid. |
| Worker A dihapus; S rusak; pengguna memasang lagi A | Riwayat A dan S tetap ada. A dapat dipilih kembali jika spesifikasinya identik dan diizinkan. | Tidak membuat A2 hanya karena tanggal aktivasi berbeda. |
| Unlink S3 | S3 terpisah kembali; P1 dan A7 tidak berubah. | Tidak menghapus media atau mengulang inference. |

**Uji angka:** A7 memuat file `{1,2,3}`, S3 `{3,4}`. Sebelum link: dua entitas. Setelah link: satu P1, **4 file unik**, dua profil, tab A berisi 3, tab S berisi 2. File 3 menyimpan kedua provenance. Trash file 3 → 3 file; restore → 4; hapus hasil A saja → 2. Foto berbeda dengan byte identik tetap dua file jika `fileId` berbeda; dedup untuk tampilan bukan aturan independensi bukti matcher.

### Batas rilis pertama

- **Masuk:** `face.analysis` dan `image.embedding` sebagai task terikat profil; riwayat, pemilihan per owner, pekerjaan manual per profil, isolasi indeks, People lintas profil dengan link manual, filter, penghapusan dan recovery. Tetap privat untuk **owner-admin aktif** seperti sekarang, bukan pembukaan akses ke seluruh akun atau share.
- **Tetap ada, bukan dirombak menjadi pinned:** OCR, caption, classification, object detection. Catat model eksekusi dan versi hasil; pertahankan routing any-model dan semantics satu hasil aktif per task/file. Versioning seluruh output task terbuka adalah kebutuhan produk lain.
- **Tidak masuk:** marketplace model, upload bobot lewat UI, automatic cross-model recognition, identitas lintas owner, impor album lama, text-to-image search, audio transcription, pelatihan model, eksekusi model riil kedua tanpa evaluasi. Video adalah input Face, bukan task embedding video baru.
- **Tidak perlu keputusan untuk mulai fondasi.** Usulan default dan keputusan yang memang memerlukan persetujuan menjelang rilis ada di §12.

## 2. Temuan langsung dari kode

Audit statis, bukan observasi produksi. Path relatif terhadap `9drive/` kecuali diberi awalan `root:`. `AI/` = `backend/src/modules/ai/`, `UI/` = `frontend/src/modules/ai/`, `SDK/` = `worker/nine_drive_worker/`, `DB` = `backend/prisma/schema.prisma`. Nomor baris mengacu snapshot audit. Tidak menjalankan layanan, model, tes aplikasi, migrasi, deployment, restore, atau membaca data privat. Tidak ada kesimpulan benchmark dari kode.

### 2.1 Apa yang sudah bisa digunakan dan di mana asumsi satu model masih hidup

| Area dan bukti | Temuan → tindakan |
|---|---|
| `AI/tasks.ts:39–109`, `face-pipeline.ts`, `automation-policy.ts:5–19` | Empat task terbuka memakai model kosong saat antre; face dan image embedding pinned. Schema grant, policy dan hasil Face mengunci A. Pisahkan parsing struktur, izin profil, dan validasi hasil terhadap job. Jangan membuat Face any-model. |
| `AI/automation-policy.ts:37–68`, `automation-service.ts:58–190`, `DB:638–715` | Sudah ada grant historis dan interval `(effectiveAfter, effectiveUntil]`. `changed` menutup window, `stopped` mencabut pekerjaan; reconciler memakai `uploadedAt`, `SKIP LOCKED`, penanda per file dan dedup. **Gunakan ini**, jangan tambah tabel rentang tanggal kedua. Penanda file bukan mekanisme backfill. |
| `AI/admin-enqueue.ts:16–116`, `admin-job-actions.ts:48–155` | Manual pinned memerlukan worker dan grant exact. Retry/reprocess saat ini memeriksa A, mengosongkan hasil, mereset eksekusi dan menghapus cache preview per file. Delete memakai tombstone agar scheduler tak membuat ulang. Bedakan switch, tambah profil, retry dan replace. |
| `AI/job-claim.ts:376–425`, `job.routes.ts:27`, `job-service.ts:111–214`, `input-service.ts:176,243` | Claim menyimpan binding eksekusi. Complete diparse sebelum job diketahui; kemudian task, frame, taxonomy dan idempotensi dicek. Perlu validasi kedua kontekstual untuk profil, termasuk hasil nol wajah; jangan infer profil dari isi array. |
| `DB:667–715`, `AI/job-service.ts:181–202`, `people-source-work.ts:69–83` | Unique `(fileId,task,modelId,modelRevision)` memungkinkan dua job untuk satu foto sekarang. Namun `ai_jobs.result` sekaligus payload aktif dan keadaan antrean; `updatedAt` adalah versi sumber People. Perubahan status/reprocess dapat menghilangkan keputusan. Pisahkan umur job dari hasil yang dipublikasikan. |
| `backend/prisma/migrations/20261226000000_worker_protocol`, `20261227000000_ai_upload_automation`, `20261230000000_ai_job_execution_model` | Kolom model pada jobs/execution memakai `utf8mb4_bin`; migration grant automation memakai default tabel `utf8mb4_unicode_ci`. Kontrak case-sensitive; gunakan ID profil dan uniqueness binary pada tuple, jangan bergantung default collation. |
| `AI/provision.ts:26–53`, `builtins.routes.ts:20,46,84–89`, `SDK/builtins.py:46,77`, `root:ops/builtins/install.py:27–39,85–99` | Provision menolak dua worker setask, managed key `local:<task>`, toggle berdasarkan task, backend mengambil grant pertama, installer mengharapkan satu Face dan memetakan kredensial menurut task. **Dropdown saja tidak bisa menyediakan dua built-in Face.** |
| `contracts/worker/v2/{AI.md,openapi.json}`, `SDK/client.py:189,309,342,396,416`, `faces.py:7`, `aggregation.py`, `worker/examples/real_models/` | Tuple dan 512-D adalah kontrak lintas bahasa. Client, adapter, penggabungan frame dan fixture harus berubah bersama. `sdk/{python,typescript}` juga mengenal namespace/task native; jangan menganggap keduanya adalah validator Python Face. |
| `AI/vector/points.ts:6–126`, `vector-source.ts:10–65`, `vector-search.ts:71–160` | Ada exact space, koleksi per tuple+dimensi, fingerprint, point per job/slot, owner filter dan validasi ulang hit. Saat ini maksimum 32 space, embedding gambar maks. 2048 komponen. Pakai prinsipnya; ubah pengenal sumber dari job mutable ke hasil. |
| `AI/vector-sync.ts:22–130`, `vector.routes.ts:26–70` | **Risiko kehilangan indeks:** `removeRetiredCollections()` bisa `store.drop()` bila collection di checkpoint tidak ada di config. Selain itu `pendingWork` memakai selisih dengan wanted. Menghapus satu fungsi saja belum cukup. Status memastikan semua koleksi ada, bukan kesehatan per profil. |
| `AI/people/config.ts:8–22`, `people-source-work.ts:35–68`, `people-sync.ts:122–163` | Tepat satu Face diterima. `currentJobs` meliputi semua Face owner, `ingestRows` bisa melempar `Unsupported People pipeline`, `hasIncompleteIndex` memblokir satu owner. Profil analysis-only atau indeks S gagal tidak boleh menahan A. |
| `AI/people/sync-matching.ts:216,321`, `people-retrieval-rows.ts:9–47`, `people/work.ts:14–79` | Sebagian query sudah `(userId,space)` tetapi batch memakai `config.spaces[0]`. Decision key berisi seluruh daftar koleksi, sweep dan antrean owner-wide. Reorder katalog tidak boleh mengubah keputusan. |
| `DB:757–900`, `AI/people-repository.ts:25–178`, `people-sync.ts:45–120` | Source dan face memiliki `space`, sedangkan `AiPerson`, state, operasi, pertanyaan dan banyak relasi tidak. Inventory dan commit merge dapat memuat seluruh owner. Menambah filter di ANN saja tidak mengisolasi edit, undo atau merge. |
| `AI/people/sync-observations.ts:12–58`, `people/policy.ts`, `people-remote{,-engine}.ts` | Kualitas dihitung dari sinyal, observation ID dari job/fingerprint/waktu/slot, evidence memakai digest frame dan waktu. Remote grouping mengirim Book dan vektor; parser memeriksa komponen finite, bukan kontrak per profil. Policy A tak boleh diwariskan ke S. |
| `AI/people.routes.ts:37–149`, `people/views.ts:17–106` | Health cukup melihat worker Face apa pun. Reset menghapus semua People owner. List/search memuat inventory, sort dan paginate di memori. Sudah dedup per file di satu album; perlu dedup lintas cluster **sebelum** pagination. Pertahankan POST untuk nama. |
| `AI/index.ts:33–66`, `people-thumbnail-access.ts:22–65`, `people-thumbnail-cache.ts:123–185`, `canonical-preview.ts:52–107` | Mount People bergantung config vector. Pembacaan thumbnail mengecek versi job dan space terkonfigurasi. Preview kanonik berdasarkan file/version/proof/digest, bukan milik model. Mematikan worker tidak boleh menutup akses historis; cache tidak boleh menjadi bukti izin. |
| `AI/admin-results.ts:12–99`, `UI/file-image-task-state.ts:60–86`, `settings-ml-{policy-state,backfill-model}.ts` | Backend mengembalikan beberapa job tetapi menyimpulkan status dari `jobs[0]`. FE mengelompokkan deteksi objek dan wajah, pilihan backfill dicari via task dan toggle Face mengisi preset. Dua profil dapat terlihat sebagai duplikat atau status yang salah. |
| `backend/src/modules/{compression/dependencies,workers/activity,workers/readiness}.ts`, `AI/{label-search,cloud-scheduler}.ts` | Selain jalur utama ada penjaga kompresi berdasarkan keberadaan job, aktivitas worker, readiness `people.grouping` → Face, SQL pencarian label, cloud classification memakai result schema. Audit seluruh konsumen saat memindahkan payload; jangan merusak task terbuka atau proteksi file. |

### 2.2 Riset pembanding dan batas penerapannya

Lima sumber publik berikut dibaca melalui ekstraksi halaman. Bukan verifikasi perilaku versi dependency yang terpasang, dan bukan klaim akurasi 9Drive.

1. [Shen dkk., CVPR 2020, Towards Backward-Compatible Representation Learning](https://openaccess.thecvf.com/content_CVPR_2020/html/Shen_Towards_Backward-Compatible_Representation_Learning_CVPR_2020_paper.html): kompatibilitas representasi lintas model perlu dirancang dan diuji khusus. Dimensi sama bukan bukti; dimensi berbeda juga bukan dalil bahwa metode kompatibilitas mustahil. Untuk produk ini jangan bandingkan A/S.
2. [Qdrant, Collections](https://qdrant.tech/documentation/concepts/collections/): dimensi dan metrik adalah kontrak ruang vektor; named vectors memungkinkan beberapa representasi satu point. Pilih **koleksi per profil**, bukan per owner atau per tanggal, sebab wajah/track dan jumlah slot bisa berbeda antarprofil, lifecycle indeks pun independen. Filter owner tetap wajib.
3. [Immich, Facial Recognition](https://docs.immich.app/features/facial-recognition/): threshold terlalu permisif bisa menghasilkan kelompok sulit diperbaiki; lebih baik meninjau duplikat daripada salah gabung. Ambil trade-off produknya, bukan angka threshold atau asumsi bahwa Immich memakai skema ini.
4. [NIST FRTE 1:N](https://pages.nist.gov/frvt/html/frvt1N.html): evaluasi identifikasi perlu mengukur pencarian dengan dan tanpa pasangan (FNIR/FPIR). Untuk album tambahkan kualitas cluster, salah gabung, fragmentasi dan beban review. Jangan memakai ambang benchmark NIST sebagai target aplikasi.
5. [Elastic, Reciprocal Rank Fusion](https://www.elastic.co/guide/en/elasticsearch/reference/current/rrf.html): fusi peringkat dapat menggabungkan daftar dengan skala berbeda. Tidak membuat ruang vektor kompatibel. Pada partisi waktu yang hampir terpisah, rank 1 di partisi kecil belum tentu relevan; file terindeks dua kali bisa mendapat bonus. Karena itu bukan default rilis ini.

## 3. Desain target: pisahkan model, hasil, dan identitas

```text
Registry tepercaya ── profil immutable ──────┬── kemampuan worker / routing
                                            ├── space indeks (opsional)
Owner + task ── window automation ──────────┤
                                            ▼
File ── job per kunci ── hasil terpublikasi per kunci ── titik indeks turunan
                               │
                         hanya Face
                               ▼
                     observation ── cluster lokal ── identityId opsional
                         A/7 ────────────────────────┐
                         S/3 ────────────────────────┴── P1 “Rizky”
```

**Arah dependensi:** matcher menerima bukti di satu profil. Layanan identitas boleh membaca keanggotaan cluster dari beberapa profil setelah otorisasi, bukan vektornya. Tidak ada aliran balik dari nama/link menjadi bukti kemiripan. Larangan konflik kurasi diperiksa di server saat menerapkan keputusan. Frontend menampilkan proyeksi, tidak membangun relasi dengan `groupBy(name)`.

### 3.1 Empat identitas versi, jangan disatukan

| Identitas | Berubah ketika | Dampak |
|---|---|---|
| `profileId` ↔ `(task, modelId, modelRevision)` exact | Bobot, detector, alignment, sampling, transformasi, tracking, normalisasi, definisi kualitas atau semantik output berubah | Profil dan space baru. Revisi yang sama tidak boleh menunjuk artefak lain. Label tampilan/host tidak mengubah ID. |
| `resultId` + `sourceVersion` | Eksekusi baru berhasil dipublikasikan; versi konten membuktikan sumber | Slot hanya bermakna di dalam satu result. Rename file/metadata nonkonten bukan alasan otomatis mengganti hasil. |
| `matcherVersion + policyVersion` | Threshold, strategi retrieval atau pengelompokan berubah tanpa mengubah output inferensi | Evaluasi ulang scope itu saja; tidak mengganti profil, tidak menjalankan model ulang. |
| `revision` owner + `scopeEpoch` | Edit/publikasi terlihat pengguna; reset, blokir atau perubahan aturan scope | Cegah stale write dan stale remote commit. Bukan identitas model atau versi file. |

**Format data persisten:** tentukan satu representasi kanonik per keluarga task. Face berisi track, box, frame reference, sinyal quality, embedding, provenance input terbatas; gambar berisi embedding. Adapter menerjemahkan implementasi model ke kontrak itu. Pembaca memakai metadata **yang tersimpan**, tanpa memuat ONNX, plugin atau bobot lama. Jika kelak format benar-benar berubah, rencanakan migrasi data kanonik tersendiri; jangan menyimpan blob arbitrer yang hanya dapat dibuka plugin lama.

### 3.2 Registry dan otorisasi

- Simpan manifest profil yang direview sebagai data deklaratif, satu sumber untuk validasi lintas bahasa dan fixture. Sinkronkan saat provisioning ke katalog persisten MySQL; API dan indexer tidak menulis ulang registry setiap startup. Tuple unik case-sensitive, `profileId` stabil dan tidak didaur ulang. Tolak konflik digest spesifikasi pada tuple yang sudah ada. Metadata historis tidak boleh hilang saat manifest aktif dipangkas.
- Manifest minimal: task, nama/revisi, contract family, input rendition, sampling dan batas, spesifikasi artefak terverifikasi, dimension/norm/metric, format hasil, adapter key terdaftar, dukungan foto/video, kebijakan People yang disetujui jika ada. Batas global server tetap membatasi profil. Tidak ada arbitrary import, URL model, path executable, atau nama koleksi dari request. Validasi lisensi bobot terpisah dari source.
- **Pisahkan tiga hal:** fakta immutable di katalog; kemampuan operasional deployment (boleh schedule, worker terpasang/online/routing, index provisioned, policy approved); pilihan owner (default, consent dan status scope). Read permission tidak disimpulkan dari worker online. Katalog yang hilang dari satu replica = kesalahan konfigurasi, bukan perintah hapus.
- Face hanya pipeline yang didaftarkan. Untuk image embedding pertahankan kemampuan memakai encoder eksternal: registrasi descriptor oleh operator dengan dimensi dan kontrak tervalidasi, bukan string bebas tanpa ukuran di Settings. Ini perubahan UX yang disengaja. Profil analysis-only dapat digunakan tanpa Qdrant; tampilkan bahwa hasilnya tidak otomatis masuk People. Jangan mengaktifkannya sebagai default Face saat People aktif tanpa konfirmasi eksplisit atas gap tersebut.
- **Default adalah properti window owner/task, bukan enum global.** Historical berarti bukan default; masih boleh menyelesaikan backlog berizin, diinspeksi, dikurasi, dicari dari vektor tersimpan dan dijalankan manual jika tersedia. Archived = larang pekerjaan baru, hentikan auto-grouping, tetap baca dan kurasi manual. Pelepasan indeks adalah aksi terpisah. Jika default dicabut, tampilkan blocked sampai diganti, tanpa fallback.

## 4. Skema database akhir yang disarankan

Nama proposal, bukan tabel yang sudah ada. Pertahankan pola ID dan tipe Prisma repo. Pilih **FK langsung nullable dari cluster ke identity** daripada tabel link plus kolom identitas ganda: satu cluster paling banyak punya satu identity, perubahan tercatat dalam operation. Identity tidak harus dibuat untuk ribuan cluster tanpa nama.

| Entitas | Kunci, data dan constraint utama |
|---|---|
| `AiProfile` | `id`, unique binary `(task,modelId,modelRevision)`, unique `(task,id)` untuk FK; `specDigest`, `contract`, `dimension`, metadata input/output dan artefak, display label. Tidak ada blob bobot. Tidak boleh delete jika dirujuk. |
| `AiAutomationPolicy` + `AiAutomationGrant` | Satu versi policy per owner untuk CAS; windows `(userId,task,effectiveAfter,effectiveUntil,profileId?)`. Profile wajib untuk pinned, null untuk open. Simpan satu pilihan tersimpan per task di policy bila toggle off; satu-satunya sumber izin auto adalah window efektif + consent. Jangan menyimpan `isDefault` di tiga tempat. |
| `AiOwnerProfile` | PK `(userId,profileId)`, disposition `available/archived/erasing`, `scopeEpoch`, pilihan retensi indeks, waktu perubahan. Dibuat saat dipilih/digunakan, bukan cartesian product semua user × model. Tanpa persetujuan tambahan implisit. |
| `AiJob` | Satu baris pekerjaan per `(fileId,task,queueKey)`; `queueKey` deterministik `open` atau ID profil, **non-null**. `profileId` nullable untuk open, FK task+profil, validasi kesesuaian key (generated/constraint SQL sesuai dukungan Prisma/MySQL). Jangan pakai nullable unique saja: MySQL menerima beberapa NULL. Simpan lease, attempt, exact execution grant, intent, pending input proof, target sourceVersion, baseResultId untuk replace. |
| `AiResult` | Hasil kanonik yang sudah dipublikasikan. `id`, unique `jobId`, owner/file/task/profile, execution model/revision nyata, versi taxonomy bila relevan, `sourceVersion`, frame proof, payload, completedAt. FK komposit ke job owner/file/task dan validasi profil exact. Satu hasil live per job; **bukan** satu per file saja. Payload immutable selama umur `resultId`. |
| `AiVectorEntry` | Checkpoint per `resultId`, owner, profile, collection, fingerprint, status, points, waktu. Pending intent ditulis sebelum I/O. Harus bisa bertahan setelah sumber dihapus untuk menyelesaikan cleanup; jangan cascade yang menghilangkan satu-satunya alamat point. Tidak menyimpan vektor kedua di tabel ini. |
| `AiPeopleState` | Hanya owner gate `enabled`, monotonic `revision` dan kebijakan tingkat owner. Pertahankan satu writer per owner pada awal untuk transaksi edit dan link. |
| `AiPeopleScope` | PK `(userId,profileId)` FK owner profile, `workKey,cursor,failed,lastSyncAt`, status grouping. Hanya untuk Face; gunakan epoch dari owner profile. Tidak ada `spaces[0]`, cursor atau failed bersama. |
| `AiPeopleSource` | `(userId,profileId,resultId,fileId)` → hasil Face yang sama persis, `available`. Unik per result termasuk bila `faces=[]`, sehingga ingest kosong selesai sekali. Space koleksi bukan PK bisnis. |
| `AiPeopleFace` | `id`, FK source komposit, unique `(resultId,slot)`, `(userId,profileId,id)` untuk referensi. `clusterId?`, evidence, quality, confirmed, core, skipped, suggestion/alternative hanya dalam scope. Jangan menyimpan embedding duplikat. |
| `AiCluster` **menggantikan `AiPerson`** | `id`, `(userId,profileId,id)` unique, provisional, `identityId?`, keadaan lokal yang diperlukan. FK `(userId,identityId)` → identity. Index `(userId,identityId,profileId,id)`. Tidak ada nama lokal kedua. |
| `PeopleIdentity` | `(userId,id)`, name nullable, hidden, manualCoverFaceId opsional. Duplicate names legal. Cover wajib wajah aktif dari cluster anggota; validasi relasi di transaksi, hapus referensi saat tidak valid. Favorit bukan syarat rilis ini. |
| Rejection, veto, question, work, thumbnail | Semua referensi lokal memakai `(userId,profileId,…)`. Pertanyaan/pasangan disimpan urutan kanonik. Thumbnail terikat face/result dan proof. Work unique per wajah serta index `(userId,profileId,readyAt,faceId)`; claim cocokkan epoch dan versi. |
| `AiPeopleOperation` | Owner + revision + kind + daftar referensi scope/entitas dan inverse minimal yang aman. Satu riwayat owner agar link tidak terpisah dari undo. Hindari vektor, gambar dan payload hasil. Bersihkan inverse pada erase, bukan hanya menyembunyikannya di UI. |

**Pilihan desain untuk P1:** boleh lebih dari satu cluster dari profil sama terhubung ke P1, berguna bila orang terfragmentasi. Ini bukan mekanisme menghindari veto. Untuk rilis pertama UI menawarkan link lintas profil; kasus cluster lain dari profil yang sudah ada pada P1 masuk review manual lokal lebih dahulu. Periksa semua cluster pada profil bersangkutan, tolak jika ada keep-separate, rejection yang bertentangan atau indikasi co-visible yang belum diselesaikan. Jangan menganggap face dari dua profil pada file sama sebagai bukti co-visible ataupun kesamaan.

### 4.1 Mengapa memisahkan hasil dan job sekarang?

Saat ini retry/reprocess mengubah baris sumber. Jika task A sudah selesai lalu dijalankan ulang dengan A yang sama, **kegagalan worker seharusnya tidak menghapus foto dari People**. Pemisahan satu-ke-satu menambah join tetapi menghindari snapshot lama, dual storage permanen dan state model yang rapuh. `AiJob` menyatakan proses terakhir; `AiResult` menyatakan apa yang boleh dibaca sekarang. Tidak perlu menyimpan seluruh attempt history atau semua embedding lama dalam profil yang sama.

1. Untuk profil berbeda, buat job berbeda. Reprocess A dengan S **bukan update** job A. Manual backfill skip hasil yang sudah ada dan tombstone. Retry hanya job gagal dengan profil sama. Menonaktifkan profil tidak mengubah payload.
2. Untuk replace A, tampilkan dampak pada kurasi dan minta konfirmasi tersendiri untuk hasil yang sudah memiliki keputusan. Simpan `baseResultId` dan revision kurasi saat otorisasi; blokir bulk replace hasil terkurasi di versi awal. Job baru membaca versi konten yang sama. Selama queued/leased/failed hasil terpublikasi sebelumnya tetap terlihat jika masih sah. Pending frame digests tidak menimpa proof hasil lama.
3. Saat completion, lock sumber dan job, baca ulang consent, epoch, binding, target, base result dan kurasi. Jika berubah, batalkan publikasi dan minta review. Jika payload kanonik dan proof identik, pertahankan `resultId` agar tidak memutus kurasi. Jika berbeda dan sudah disetujui, tulis cleanup intent untuk result lama, invalidasi dependensi lokal yang terdampak, ganti baris result dengan ID baru dan selesaikan job **dalam satu transaksi**. Tidak ada pemetaan ulang berdasarkan slot. Gagal di tengah → rollback MySQL. Qdrant di luar transaksi.
4. Completion identik pada lease/attempt yang sama harus idempotent bahkan saat hasil kosong; completion berbeda ditolak. Erase selama replace membatalkan lease dan men-tombstone job sebelum data dapat muncul kembali. Versi konten berubah → hasil lama tidak eligible, bukan fallback ke media pengganti.
5. Pindahkan **semua** pembaca dari `j.result`, `j.status='completed'` dan timestamp job ke hasil live + proof, termasuk SQL label, status/detail file, import point, thumbnail, People dan cloud path. Hilangkan kolom payload lama setelah jalur baru menjadi satu-satunya. Metadata antrean tetap dibaca dari job. Jangan mengubah `File` menjadi sistem versioning baru; gunakan identitas konten/proof yang sudah dipakai preview dan validasi konsistensinya untuk tiap jenis provider.

## 5. Control plane dan data plane

### 5.1 Penggantian default: transaksi kecil, bukan batch migrasi

```text
switch(owner dari sesi, task, profileId, expectedPolicyVersion)
  lock policy owner; validasi versi, role, task, profil dan consent terkini
  jika sama: no-op; jika arsip/erasing/tidak diizinkan: tolak
  T = waktu UTC database dengan presisi yang sama dengan uploadedAt
  tutup window lama di T; buka window baru sesudah T bila automation efektif
  perbarui pilihan + versi; commit; kembalikan T dan jumlah backlog per profil
  tidak menulis file, result, cluster, indeks, link, worker grant atau backfill
```

- Gunakan transaksi `replacePolicy`/`lockPolicy`, bukan endpoint kedua yang mengubah default sendiri. Terapkan compare-and-swap agar tab lama tidak mengembalikan model tanpa diketahui. Jika dua switch berbeda mendapat milidetik yang sama, serialisasikan dan tolak konflik kedua untuk retry pada tick baru; tidak ada interval ambigu. `uploadedAt == T` tetap A. Upload pertama tepat waktu opt-in tidak memperoleh izin baru. Tanggal capture/EXIF dan jam browser tidak dipakai.
- Window lama tetap dapat ditemukan reconciler setelah switch. Jangan pakai `policy.currentProfileId` saja saat claim job A. Pengguna boleh menyelesaikan atau membatalkan sisa A. Archive mensyaratkan default dipindah/dimatikan, antrean dan upload belum direkonsiliasi dibereskan atau dibatalkan eksplisit; catat suppress agar worker yang dipasang lagi tidak menghidupkan backlog yang dibatalkan.
- Bedakan **ubah model**, **stop automation**, **revoke consent**, **erase**. Stop menutup kemampuan menjadwalkan ulang pekerjaan otomatis yang dicabut; video punya flag dan consent terpisah. Switch tidak mengubah consent. Validasi akses/izin kerja di enqueue, claim, sebelum dan sesudah input, renew, complete, indexing dan commit grouping; manual menggunakan otorisasi manual yang sesuai, bukan otomatis bergantung toggle upload.
- Backfill eksplisit: `profileId`, target worker exact, filter file, cursor stabil, cutoff snapshot, `missing-only`, consent foto/video, progress queued/skipped/failed, cancel/resume idempotent. Gunakan batas 100 file per batch saat ini. Cursor mengikat pemilik, profil, mode dan filter; mengganti dropdown tidak meneruskan cursor A ke S. Jangan mengubah `ai_automation_processed_at` untuk memproses ulang file lama.

### 5.2 Satu kontrak AI dan worker yang dapat diperbarui

- Namespace transport `/worker/v2/ai` merupakan bagian discovery bersama (`backend/src/modules/workers/v2.discovery.ts`, `backend/src/app.ts`); **jangan fork seluruh media/compression/processing**. Usulan: pertahankan versi transport bersama, wajibkan satu revision baru kontrak AI pada registration/heartbeat dan satu `schemaVersion` AI baru pada claim/complete, terbitkan di discovery dan OpenAPI. Worker lama gagal eksplisit sebelum menerima job. Tidak ada parser ganda. Jika aturan repo belum mengizinkan breaking change, selesaikan persetujuan kebijakan §10.1 dulu.
- Enroll exact `(task,modelId,modelRevision)` dari katalog, cek capability digest terhadap profil server. Worker boleh mengiklankan kemampuan, tidak menentukan validator, policy atau dimensi. Cek artefak terkelola dan fixture; grant bukan bukti bahwa perangkat eksternal menjalankan bobot yang benar. Worker multi-grant memakai lookup tuple utuh, bukan `find(task)`. Task terbuka tetap memilih grant konkret saat claim. Jalur retry, routing, capacity dan worker readiness memakai predicate yang sama.
- Body dibatasi sebelum deserialisasi mahal. Parse envelope strict → verifikasi lease → resolve spec job → validasi kontrak lengkap → frame references dan proof → commit. Batas A: hingga 16 wakil, 0–3 frame index yang benar-benar dikirim, 512 finite L2 ±0,001 dan lima quality signals. Profil lain wajib mendefinisikan dimensi tepat dan memenuhi cap global; jangan sekadar mengganti `.length(512)` dengan `.max(2048)`. Embedding gambar juga exact terhadap profil. Test array kosong, NaN/infinite, zero norm, slot campuran, video dan payload terlalu besar. `cloud-scheduler.ts` tetap memakai validator classification/taxonomy yang sempit.
- SDK Python: registry handler per tuple; preprocessing, sampling dan aggregation terikat manifest. Pindahkan konstanta A ke modul preset/adapter A, bukan `if A else ...` di kode umum. Ganti mapping installer menjadi managed instance per profil dengan identitas stabil, provisioning, toggle, service/resource budget dan kredensial independen. Untuk host kecil boleh hanya menginstal S; jangan menyalakan semua model historis. Tidak ada pemaksaan dua proses berat serentak.
- Perbarui serentak `contracts/worker/v2/{AI.md,PROTOCOL.md,openapi.json}`, `AI/{worker-auth,enrollment,job-claim,job.routes,job-service,input-rendition,frame-face-selection,provision,builtins.routes}.ts`, client/runner Python, real-model examples, `root:ops/builtins/`, tes discovery/native dan dokumentasi worker. `root:nginx/9drive.conf.example` punya aturan khusus upload output **processing**; jangan mengubah ingress keluarga lain hanya untuk AI.

## 6. Indexing, historical read dan pencarian

### 6.1 Katalog persisten, bukan lifecycle berdasarkan selisih config

**MySQL menyimpan fakta hasil dan kurasi; Qdrant adalah indeks turunan.** Satu koleksi per space profil tervalidasi, dipakai bersama oleh owner dengan filter wajib. `profileId` tidak sama dengan nama fisik koleksi. Gunakan derivasi deterministik server dari tuple, dimensi dan kontrak metrik. Satu versi profil memiliki satu space pada rilis awal. Jangan membuat koleksi per user, window, switch, atau policy matcher.

1. Ganti `AI_VECTOR_SPACES` sebagai daftar otoritatif yang juga memicu penghapusan dengan registry profil + intent provisioning indeks eksplisit. Satu sumber kebenaran; hapus parser env lama, validator startup ganda dan contoh config lama dalam perubahan yang sama. `compose.ai-qdrant.yml`, `compose.indexing.yml`, `AI/vector/{config,indexer,points}.ts`, `docs/vector-index.md`, setup dan fixture e2e harus sepakat. Pertahankan AI, vector dan People sebagai kemampuan opsional.
2. `vector-source.ts` menghitung **desired** dari hasil eligible × izin owner × intent profil, bukan daftar model yang sedang terpasang. Bedakan `not configured`, `retained`, `pending`, `indexed`, `failed`, `cleanup pending`, `offline` dan `unknown config`. Missing config/manifest atau replica beda versi: hentikan write yang ambigu, beri alert; **jangan** simpulkan pengguna menghapus profil. A gagal tidak menghentikan provisioning atau sync S.
3. Point ID deterministik `(resultId,slot)` dengan payload owner, profile, result, file, slot, fingerprint. Simpan pending intent sebelum pengiriman; `replace` idempotent. Setelah I/O, CAS terhadap result/epoch/intent terkini; bila stale, jadwalkan kompensasi delete. Lease indexer tetap bounded, tidak menahan transaksi MySQL selama I/O. Cleanup harus bisa mengalamatkan point lama tanpa `AiJob` atau registry runtime aktif. Hapus per owner/result, bukan seluruh koleksi.
4. Hapus `removeRetiredCollections` dan jalur cleanup implisit perbedaan konfigurasi. Drop global hanya melalui operasi operator tersendiri dengan validasi semua owner, result, outstanding cleanup dan replica. Tidak perlu tombol drop global pada rilis ini. Audit `syncJob`, `pendingWork`, `progress` dan reconciliation dedicated maupun inline untuk invariant sama.
5. Koleksi hilang → mark checkpoint profil pending dan rebuild dari hasil sah tanpa worker inference; indeks kosong yang masih bernama sama juga harus bisa ditandai untuk rebuild eksplisit. Verifikasi health + coverage dan spot-check fingerprint, bukan sekadar `collections().includes`. Sediakan retry satu profil, limit batch, backoff dan fair scheduling. Uji crash tepat sebelum dan sesudah I/O, lease expiry dan dua replica. Tidak menandai erase selesai saat Qdrant offline.

### 6.2 Matriks kemampuan

Asumsikan akun, media dan izin sesuai. **Tidak tersedia secara teknis** berbeda dari **izin dicabut**.

| Situasi | Hasil tersimpan dan album | Similarity dari hasil | Inferensi baru / grouping otomatis |
|---|---|---|---|
| Worker A di-uninstall, indeks A sehat | Ya | Ya, vektor tersimpan cukup | Inferensi tidak; grouping masih mungkin bila policy aktif dan engine tersedia. |
| A archived, indeks A dilepas eksplisit | Ya, termasuk link manual | Tidak sampai diindeks ulang | Tidak. |
| Qdrant outage, akses masih sah | Ya, dari MySQL; crop bila proof dan media tersedia | Tampilkan unavailable, bukan kosong | Inferensi independen dapat lanjut; grouping yang memerlukan indeks menunggu. |
| Indexing biometrik dicabut | Jangan tampilkan People/crop atau gunakan bukti; hasil Face mengikuti aturan akses analisis tersendiri | Tidak | Hentikan grouping, antrekan cleanup indeks. Jangan menafsirkan revoke sebagai archive. |
| People disabled | Keputusan disimpan tetapi People tidak dibuka | Mengikuti izin vector independen | Tidak menjalankan grouping. |
| AI dimatikan pada deployment | Tidak ada API/UI AI aktif; media inti tetap berjalan | Tidak | Tidak. |

Agar tabel ini benar, pisahkan `PeopleReadContext` (DB, auth, policy, metadata profil) dari `PeopleMatchContext` (space, store, policy, engine). `AI/index.ts` tidak boleh mensyaratkan koneksi worker A atau koleksi A untuk membaca P1. Tetap patuhi feature flag AI/People dan izin indexing owner; jangan membuat fallback yang melewati gate saat konfigurasi rusak. Untuk instalasi tanpa overlay yang belum pernah mengaktifkan People, jangan otomatis mengaktifkan fitur. Cover unavailable bila sumber tidak dapat dibuktikan → placeholder, bukan crop dari versi lain.

### 6.3 Similarity, bukan pengenalan silang

- API saat ini `POST /system/ai/vector/search` memakai `jobId,slot,limit` (`docs/vector-index.md:36–42`). **Tidak ada text encoder query pada route ini.** Target memakai `resultId,slot,limit`. Server resolve satu profil dari sumber, filter owner, validasi fingerprint dan baca ulang izin/keaktifan setiap hit. Hasil Face hanya di ruang asal. Skor bukan probabilitas identitas.
- Untuk image embedding, bila satu gambar punya A dan S, tawarkan cari dengan A atau S. Bila hanya punya S, jangan menggunakan vektor S ke koleksi A. Pilihan rilis awal: hasil terpisah beserta label cakupan. Tidak perlu model A online untuk query-by-example jika vektor A untuk file itu ada.
- Eksperimen kelak khusus gambar: beberapa query valid per profil → ambil peringkat per ruang → dedup file → bandingkan grouped results, interleaving dan `RRF(file) = Σ 1/(k + rank_profile(file))` dengan window terbatas. Ukur bias jumlah profil per file, umur dan ukuran partisi, recall@K, NDCG dan latensi. Tampilkan profil yang dilewati. Text query baru hanya jika ada pasangan text encoder yang sesuai. Jangan pakai RRF untuk auto-link People.

## 7. People: domain lokal dan identitas pengguna

### 7.1 Satu scope end-to-end

```text
Scope = (ownerId, profileId, scopeEpoch, matcherVersion, policyVersion)
active source = hasil live + owner/file/version valid + media eligible + izin
matchable     = active source + scope diizinkan + checkpoint tepat dan lengkap
visible       = active source + hak baca People + filter hidden/arsip tampilan
```

- Proses per pasangan owner/profil secara fair; satu batch hanya satu scope. Resolve exact sekali dan teruskan ke `people-source-work`, `people/work`, inventory, retrieval, cache, `people-sync`, `sync-matching`, matching, remote dan commit. Jangan memilih profil berdasarkan urutan array. `analysis-only` tidak muncul di `missing`, `hasIncompleteIndex`, ingest, atau progress People. Profil tanpa wajah tetap dicatat selesai.
- Ubah `Book` menjadi `ClusterBook` scoped. Semua query load/save, `relevantPeople`, anchor, positive/negative, veto, pertanyaan, `applyAction`, split, move, merge dan undo harus menolak foreign profile. Hindari overload yang diam-diam memuat semua profil bila parameter kosong. List unified memakai query read-model terpisah, bukan Book gabungan. Reuse SQL `people-retrieval-rows.ts` yang sudah exact dan perluas sampai ke FK dan `lockEvidence`.
- Work key = digest profil + policy + matcher + epoch, bukan daftar semua koleksi. Owner revision tetap untuk konflik interaktif; jangan mengubahnya hanya untuk heartbeat. Jika ada transaksi di scope lain saat remote berjalan, boleh fail/retry konservatif dulu; ukur starvation sebelum memecah lock. Pertahankan ukuran kerja awal yang dibatasi: ingest 32, sweep 128 ID, match 8 target, follow-up terbatas seperti `docs/people.md`. Jangan mengalikan concurrency dengan jumlah profil.
- `policy.ts`, `match*.ts`, `representatives.ts`, `retrieval-evidence.ts`, `auto-merge.ts` dan `sync-observations.ts`: injeksi policy terverifikasi per profil, termasuk evidence floor, cara menghitung quality dan margin. Jika policy S belum layak, S hanya analysis/index; jangan memberi kesan People sudah aktif. Ubah tracking → revisi pipeline; ubah threshold matching → versi policy, bukan inference ulang. Pertahankan independensi evidence, rule co-visible, manual confirmation/veto dan deferral saat bukti terbatas.
- Remote `people.grouping` menerima bukti minimum satu scope tanpa nama/identity, contract digest, policyVersion, target dan snapshot token. Tolak vector salah dimensi/norm, ID duplikat/di luar scope, payload oversize dan versi tidak cocok; tidak skip elemen buruk lalu menyimpulkan bukti lengkap. Worker hanya mengusulkan. Server lock ulang sumber dan owner, cek epoch, consent, source, readiness, target, current pairing, veto dan konflik identity, lalu hitung ulang sebelum commit. Response lama setelah reset/erase ditolak. Berlaku juga ke jalur lokal dan dispatch `people.thumbnail`.

### 7.2 Semantik kurasi, terutama saat matcher terus berjalan

**Link berlaku pada cluster yang hidup**, bukan snapshot foto. Anggota baru yang benar-benar ditempatkan di A7 muncul di P1; suggestion/peripheral tidak otomatis menjadi bukti lintas profil. Jelaskan ini pada dialog link. Jangan pernah mengubah nama identitas berdasarkan output AI.

| Operasi | Aturan yang diusulkan |
|---|---|
| Nama pertama / Create | Buat identity dan hubungkan cluster dalam transaksi yang sama. Nama tidak unik. Tampilkan existing identity sebagai pilihan, bukan hasil keputusan otomatis. |
| Link | Hanya cluster milik owner yang aktif dan dapat diakses. Tampilkan cover, profil/revisi, jumlah file unik, overlap dan konflik. Bila sudah terhubung ke identity lain, tolak `link` biasa; perlu konfirmasi pindah eksplisit atau unlink dulu. |
| Unlink | Hapus FK identity cluster, bukan wajah, rejection atau keputusan lokal. Cluster kembali tanpa nama. P1 tetap bila ada anggota lain. Jika tautan terakhir hilang, simpan P1 sebagai identitas tanpa album di pengelolaan privat sampai dihapus eksplisit; jangan tampilkan kartu kosong di grid. |
| Rename / hide / cover | Berlaku pada identity, termasuk semua profil. Untuk cluster belum bernama, jika perlu hide/cover buat identity tanpa nama. Hidden disaring di server dari grid, Review, suggestions dan chooser normal. Saat unlink dari hidden, cegah munculnya wajah tanpa konfirmasi visibilitas. Cover manual harus eligible; fallback stabil per profil, bukan membandingkan quality mentah A vs S. |
| Auto-merge lokal | Tidak pernah antara profil. Dua cluster belum terhubung mengikuti policy. Bila dua-duanya terhubung ke identity yang sama, cek semua veto lalu boleh merge lokal. Bila satu saja tertaut atau identitas berbeda, minta review, jangan memperluas tautan diam-diam lewat penggabungan seluruh cluster. |
| Manual merge / split / move | Hanya satu profil. Dua identity berbeda: selesaikan konflik link secara eksplisit dulu; jangan menyatukan P1 dan P2 global lewat merge lokal. Split menghasilkan cluster baru tidak tertaut; pertahankan veto sesuai aksi. Move mengonfirmasi tujuan dan menolak asal. Tampilkan dampak jika operasi mengubah anggota album bernama. |
| Keep separate | Simpan veto lokal yang ikut memblokir link yang bertentangan. Unlink bukan veto permanen. Tidak perlu membuat graph rekomendasi lintas profil di fase ini. |
| Undo | Pertahankan satu daftar owner, maksimal 20 operasi seperti sekarang. Simpan inverse untuk link/unlink/rename/cover dan perubahan lokal. Cek state sesudah operasi, target masih live, scope dan revision sebelum inverse. Konflik → 409 + refresh. Undo tidak boleh menghidupkan hasil terhapus, membatalkan revoke atau mengembalikan crop usang. |

**Konkurensi:** gunakan `writer` owner yang sudah ada; tetapkan urutan lock seragam setelah mengaudit transaksi worker, policy dan file. Jangan menambahkan `owner → job` di satu jalur dan `job → owner` di jalur lain. Bila sulit, pisahkan publikasi hasil dan ingest dengan event/intent idempotent serta cek eligibility sinkron saat baca. Operasi yang menyentuh dua profil lock scope terurut ID. Aksi memakai `expectedRevision`; retry jaringan untuk write memakai operation key unik per owner atau cek hasil identik tanpa menerapkan dua kali. Tidak menahan lock selama inference, request provider atau ANN.

### 7.3 Query unified dan skala

1. Bentuk set wajah eligible dari hasil, file dan hak akses; filter hidden dan profil **sebelum** count, pemilihan cover dan paging. Gunakan kunci tampilan terdiskriminasi `identity:<id>` atau `cluster:<id>` untuk yang belum ditautkan. Jangan memakai `COALESCE` tanpa pembeda jenis ID. Tab per-model selalu dapat membuka cluster sumber.
2. Daftar kartu: group key → `COUNT(DISTINCT fileId)` dan jumlah profil. Detail P1: pilih halaman file unik dengan urutan `galleryAt DESC, fileId ASC`, baru ambil semua observation untuk file di halaman itu. Review/Unassigned tetap berbasis face, bukan file; beri unit hitungan jelas. File berisi beberapa orang dapat tampil di beberapa identity.
3. Cursor opaque mengikat filter, urutan, revision dan posisi; cursor stale → refresh, bukan halaman duplikat. Jangan memasukkan nama ke URL/cursor terbuka. Cover manual yang masih sah didahulukan, lalu confirmed/core dan urutan deterministik. Jangan membandingkan cosine antarprofil. Tab model hanya menampilkan cover dari profil yang dipilih.
4. Ukur query dengan `EXPLAIN ANALYZE` di DB disposable. Coba index cluster `(userId,identityId,profileId,id)`, face `(userId,profileId,clusterId,fileId,id)`, source `(userId,profileId,available,resultId)`, work ready dan file gallery. Tambah materialized counter hanya bila hasil ukur perlu; counter harus menangani file overlap dan revoke tanpa stale read.

## 8. Kontrak aplikasi dan UX

Usulan API internal di bawah `/system/ai` (melalui nginx `/api/system/ai`). Pertahankan auth aktif owner-admin, `private, no-store`, strict Zod, error stabil `{code,message}`; owner dari sesi, bukan body. Contoh adalah target, bukan dokumentasi endpoint yang sudah tersedia. **Ubah endpoint existing di tempat bila semantik sama**, jangan membuat `/legacy` atau dua representasi paralel.

| Endpoint target | Input/hasil penting |
|---|---|
| `GET /profiles` | Katalog terfilter per task, label pendek, revision, dimensi, supported media, capabilities dan alasan blocked. Sertakan profil historis yang masih dimiliki meski tak ada worker. Tidak mengirim lokasi artefak, credentials atau vektor. |
| `GET/PUT /policy` | `policyVersion`, consent terpisah, task enabled + `profileId` untuk pinned. PUT memakai expected version; respons effective boundary dan status backlog. |
| `GET /profiles/:id/status` | Worker registered/online/routable, backlog, hasil aktif, indexed/pending/failed, People readiness, coverage dan cleanup. Hitung hanya data owner. Bedakan jumlah file, hasil, wajah, cluster dan identity. |
| `POST /jobs`, `/backfill`, `/jobs/:id/retry`, `/jobs/:id/reprocess` | Pinned reference ke profil + worker exact, consent dan snapshot cursor. Replace perlu expected result + konfirmasi dampak. Open tetap task-only. |
| `GET /people/status`, `GET /people/people`, `POST /people/people/search` | `mode=unified\|byProfile`, `profileId?`, hidden, cursor. `q` hanya POST. Respons kartu bertipe identity/cluster, cover, fileCount, profile badges, revision; status dibedakan tiap scope. |
| `GET /people/faces` | View `identity`, `cluster`, `review`, `unassigned` dengan ID yang sesuai. File detail mengembalikan observation IDs dan provenance yang diizinkan, bukan vector. |
| `POST /people/actions` | Discriminated union: aksi cluster lokal atau identity `create/link/unlink/rename/hide/cover/delete`. Validasi revision, filter visibilitas, consent, owner dan konflik. Response revision baru dan ID target bila dibuat. |
| `POST /people/reset`, `POST /people/retry` | Wajib scope eksplisit `profile` + ID atau `all` dengan konfirmasi. Retry = evaluasi grouping, bukan inference. Tidak ada default all bila field hilang. |
| `POST /profiles/:id/erase-preview` dan `/erase` | Preview dampak, token pendek bound owner/profile/revision/mode, konfirmasi, status cleanup idempotent. Mode hapus hasil tidak sama dengan reset People atau release index. |

Contoh command dari UI (ID disingkat): `{"revision":42,"action":{"type":"link","clusterId":"S3","identityId":"P1"}}`. Server derive profil dari cluster, cek semua pihak di transaksi. Salah owner → not found tanpa bocoran. Pilihan stale → 409. Tidak ada worker atau indeks offline bukan `0 results`.

**Perubahan FE terarah:**

- `UI/settings-ml-policy-{row,panel,state}` dan `settings-ml-features.css`: adaptasi perubahan lokal yang sudah ada, jangan menimpanya. Baris expandable dengan switch terpisah. Dropdown hanya jika ada pilihan nyata, satu profil → label statis. Copy: “Berlaku untuk unggahan baru. Album dan hasil lama tetap tersedia.” Tampilkan antrean model lama, biaya tambahan bila pengguna memilih backfill, dan status “tidak mendukung People”. Jangan menyalakan consent saat membuka panel atau mengganti model.
- `machine-learning-workers.ts`, `settings-ml-{api,register-state,builtins,backfill-model,backfill-hooks,jobs-state}`, `vector-index-{panel,settings}`: pakai ID bukan nama atau urutan; toggle managed instance tepat; reset cursor saat target berubah; daftar riwayat per profil. Pilihan offline tetap terlihat. Worker online ≠ cocok ≠ routable ≠ indeks siap ≠ People siap.
- `UI/people/{api,people-types,people-paths,people-list-hooks,people-collections,page,person-chooser,person-dialogs,face-actions,thumbnail}.tsx/.ts` dan `people-status-*`: default Semua, filter profil dan Per model, badge kecil label/revisi, jumlah file unik, chooser yang membedakan dua Rizky dengan cover/metadata, create another, link/unlink dan impact preview. Bedakan navigasi identity dengan cluster. Nonaktifkan bulk move/merge lintas scope. Deep link memakai ID, bukan nama. Jaga back/forward, focus return, keyboard dan screen reader.
- `file-image-task-state.ts`, `file-image-tasks.tsx`, `AI/admin-results.ts`: tampilkan hasil per profil dan status penggantian terpisah. Default overlay satu result yang dipilih, tidak menumpuk dua set box Face atau menjumlahkan track lintas model. `multiFrame` milik hasil yang tampil. Viewer All menawarkan pilihan profil jika file overlap. Lindungi projection allowlist.
- Cache UI keyed sesi + filter + ID + revision; batalkan request lama saat berganti tab/owner. Revoke object URL thumbnail dan bersihkan cache saat logout, reset, unlink, perubahan hak dan file deletion. Jangan kirim nama ke analytics/log. Tidak ada fitur AI di share atau build core-only.

## 9. Privasi, retensi dan lifecycle

**Kaidah:** blokir penggunaan secara sinkron ketika izin hilang; pembersihan fisik lintas store boleh asinkron tetapi harus terlacak. Jangan gunakan keberadaan checkpoint, cache thumbnail, source terdahulu atau link sebagai izin. Jangan log nama, vektor, hasil AI, media, raw URL, token atau kredensial. Public share tidak mendapat akses People. Untuk perilaku sensitif yang belum diputuskan gunakan default konservatif di bawah, bukan inferensi dari label tombol.

| Operasi | Dampak yang wajib dibedakan |
|---|---|
| Ganti default / uninstall worker | Pertahankan hasil, grouping, index intent dan nama. Backlog exact diberi status terpisah. Tidak ada consent baru. |
| Stop otomatisasi | Hentikan penjadwalan otomatis terkait; tandai pekerjaan yang dicabut agar tidak bisa publish. Tidak menghapus kurasi historis atau memberi izin manual. |
| Cabut izin video | Blokir pekerjaan video terkait di semua profil, input dan hasil terlambat. Jika pencabutan juga melarang penggunaan hasil, keluarkan video dari pembacaan/index/People dan bersihkan cache segera. Jangan mengubah hak foto. |
| Lepas indeks satu profil | Tutup search dan matcher profil itu, antrekan pembersihan points owner tersebut. Pertahankan source/keputusan yang boleh dibaca. **Bukan** pencabutan izin biometrik global. |
| Cabut biometric indexing | Blokir People dan pembacaan berbasis indeks seperti gate saat ini; batalkan kerja aktif dan bersihkan points seluruh profil wajah owner. Jelaskan terpisah apakah hasil analisis masih disimpan dan cara menghapusnya. |
| Reset People satu profil | Disable grouping scope dahulu agar tidak langsung dibuat ulang. Hapus observasi terkait, membership/cluster/link, veto, pertanyaan, thumbnail, work dan inverse terdampak. Pertahankan result, indeks dan identitas yang masih relevan. |
| Delete all People data | Nonaktifkan People dan bersihkan seluruh data People termasuk identity tanpa anggota, history, progress dan thumbnail owner. Tidak otomatis menghapus result/indeks atau file. Tawarkan aksi terpisah dengan lingkup jelas. |
| Erase hasil profil | Cabut window/intent terkait, batalkan lease, tombstone job, hapus payload/derived data termasuk indeks dan cache milik profil; identitas bersama tidak ikut terhapus. Profil lain tidak diproses ulang. Tampilkan opsi hapus identity tanpa anggota; jangan menyimpan nama dalam history yang seharusnya telah dihapus. |
| Trash / restore | Sembunyikan file dan semua evidence dari semua profil saat trash. Restore hanya yang versinya masih sama, ada dan diizinkan. Tidak mengaktifkan kembali hasil yang sebelumnya dihapus. |
| Permanent file/account deletion | Semua profil termasuk archived, temp/staged, preview, history, thumbnail dan outstanding work. Simpan intent cleanup minimum tanpa biometric payload hingga berhasil. Account deletion juga menghapus identity. Backup mengikuti retensi operasional, jangan menjanjikan purge backup seketika. |

**Hal yang mudah terlewat saat implementasi:**

- `AI/media-task-policy.ts` memakai alias SQL `j` dan `f`, `video_face_consent` dan `automatic_revoked` pada job. Setelah split, bedakan predicate kelayakan **job** dan **result**: persist bukti otorisasi hasil serta epoch revoke yang relevan, cocokkan gate terbaru. Job pengganti tak boleh memperluas atau menghapus hak baca result lama secara tidak sengaja. Gunakan predicate setara di JS dan SQL dengan fixture bersama. Jangan memakai hanya flag eligibility saat completion untuk semua waktu.
- `AI/people-thumbnail-access.ts`, `people-thumbnail-worker.ts`, `canonical-preview.ts`, `people-thumbnail-cache.ts` serta `backend/src/modules/media/people-thumbnails.ts`: crop bergantung face, result, box, frame, content version, proof dan versi renderer. Periksa ulang tepat sebelum respons/cache hit. Shared preview boleh dipakai antarprofil hanya jika kontrak input, proof dan hak sama. Invalidate konservatif per file saat erase/revoke dan rebuild yang masih diizinkan. Tidak perlu menyimpan crop cadangan seumur hidup agar A tetap terlihat.
- Cleanup lintas store: `requested → blocked → db-cleared → index/cache pending → verified`. Simpan checkpoint per scope, dry-run count, retry idempotent dan kesalahan tersanitasi. Simulasikan crash pada tiap batas. Bila cascade DB dapat terjadi di luar layanan AI, pertahankan mekanisme rekonsiliasi orphan seperti `AiVectorEntry` saat ini. Setelah erase, tidak boleh ada pending backfill/cursor yang mencipta hasil lagi tanpa intent baru.

## 10. Roadmap implementasi satu jalur, tanpa sisa pra-rilis

**Cara kerja:** satu rangkaian perubahan terkoordinasi pada branch pengembangan, bukan menjalankan skema lama dan baru bersama di lingkungan pengguna. Paket berikut batas review, bukan janji setiap intermediate commit layak deployment. Perubahan schema dan seluruh pembaca/writer yang tidak dapat dipisahkan masuk unit perubahan atomik yang sama. Jangan merilis selector sebelum uji end-to-end lulus. Gunakan satu profil riil A dan profil **sintetis test-only** S (512) dan X (256); S dan X bukan pilihan palsu di build produk.

| Paket / dependensi | Pekerjaan konkret | Kriteria penerimaan paket |
|---|---|---|
| **P0 – Spesifikasi & fixture** | Tetapkan entity map, boundary izin, daftar fitur yang memang dihapus. Inventaris schema, raw SQL, endpoint, remote, SDK, installer, compose, docs dan tes. Buat skenario §1, fixture collision A/S dan hasil kosong. | Review invariant, kebijakan cutover dan scope reset. Tidak ada aktivitas live. |
| **P1 – Katalog & kontrak** setelah P0 | Manifest, tuple exact, schema lintas TS/Python, registry, policy lookup, capability matrix, discovery dan satu kontrak worker. Ubah worker, adapter, provisioning, managed key dan installer. | Dua worker satu task tidak saling menimpa; grant salah ditolak; worker lama gagal jelas; model A hanya preset. |
| **P2 – Persistence & scheduler** setelah P1 | Implement schema akhir bersama migration, result publication, automation windows, manual/backfill, validator, cloud/open jobs, file projections, labels dan lifecycle SQL. Sertakan perubahan mekanis semua konsumen result termasuk downstream P3/P4 dalam satu cutover build. | Pinned A/S satu file coexist; A→S→A, replace gagal, duplicate completion, upload race, tombstone dan erase selama lease lulus. Tidak ada data ganda. |
| **P3 – Vector** setelah P2 | Desired intent, collection safety, point per result, isolated health/retry, cleanup durable, per-profile similarity. Ubah inline, dedicated, compose dan fixtures. | Missing config tidak menghapus collection; A offline tidak memblokir S; recovery tanpa model; recheck owner dan revoke. |
| **P4 – Cluster lokal** setelah P2/P3 | Scope pada semua repository, ingest, work, decisions, retrieval, policy, engine lokal/remote, question/veto/history, thumbnail. Buang Book global. | Similarity artifisial 1,0 antar A/S tetap tidak bisa match/merge. Urutan katalog dan pending S tidak mengubah A. |
| **P5 – Identity & read model** setelah P4 | Relasi manual, konflik merge/split/hide, operation inverse, query dedup, filter, API, reset/erase per profil. | Contoh Rizky lulus via API dengan overlap, pagination, dua nama sama, unlink, konflik dan penghapusan. |
| **P6 – FE** setelah kontrak P1/P5 stabil | Profile selector, registration/backfill, status, detail per file, grid/album unified, chooser, modal dampak, copy, accessibility, invalidasi cache. | Skenario §1 lulus dari UI. Pilihan tunggal tidak menjadi dropdown palsu. Tidak ada side effect ketika hanya membuka detail. |
| **P7 – Release engineering** setelah P1–P6 | Pemeriksaan fresh DB, fixture end-to-end, fault injection, benchmark, lisensi, resource envelope, build core-only dan AI, docs, hapus kode lama dan periksa diff kedua repo. | Semua gate §11 terpenuhi, termasuk daftar negatif. Baru putuskan aktivasi S nyata. |

**Jalur minimum bernilai:** selesaikan P0–P7 dengan satu model riil dan dua fixture untuk membuktikan arsitektur. Penambahan S riil sesudahnya idealnya hanya manifest + adapter jika perlu + fixture + bukti kalibrasi/izin + provisioning. Jika menambah S yang kontraknya sama masih perlu mengubah router, Prisma, switch FE atau query People, abstraksi belum selesai. Jangan membangun federated search, layanan identity terpisah, event bus, atau tooling migrasi album lama untuk menuntaskan milestone ini.

### 10.1 Kebijakan skema, reset dan rollback

- Pengguna menyatakan semua data saat ini dummy. **Tidak ada kebutuhan bisnis memindahkan isinya.** Untuk pengembangan, buat database, indeks, cache, queue dan worker registrations baru yang disposable. Tidak ada import row A dari pra-rilis, tidak ada konversi nama atau backfill file lama. Pemilihan instalasi baru tidak sama dengan izin menghapus database deployment, volume provider, media, akun atau data non-AI.
- `9drive/AGENTS.md` saat ini meminta satu sejarah Prisma yang kompatibel rilis sebelumnya dan kompatibilitas protokol. **Resolusi sebelum implementasi breaking:** maintainer perlu menetapkan pengecualian pra-rilis pada aturan submodule atau memilih perubahan yang mematuhinya. Rekomendasi: satu cutover bersih pra-rilis terkoordinasi, tanpa runtime shim. Jangan diam-diam mengedit migration yang telah diterapkan atau menghapus seluruh sejarah Prisma aplikasi hanya karena AI memakai data dummy. Riwayat migration bukan jalur runtime usang.
- Bila disetujui, gunakan migration final dalam satu history yang melewati seluruh rangkaian pada DB kosong dan berhenti aman bila menemukan data AI nonkosong yang tidak didukung. Tidak ada `DROP` otomatis terhadap data pengguna sebagai bagian startup. Jika benar-benar ingin squash baseline **seluruh aplikasi**, jadikan keputusan repo terpisah, periksa raw SQL/constraints/index khusus dan seluruh modul non-AI. Bukan prasyarat menghapus kode AI lama.
- Uji dari nol di disposable database, regenerate Prisma client, periksa schema drift, FK, constraint dan urutan cleanup. Semua API replica, worker, indexer, FE dan config menggunakan release koheren. Startup menolak manifest/contract tidak sesuai untuk operasi terkait, tidak fallback. Rollback pengembangan = tinggalkan stack uji baru dan kembali ke pasangan kode + storage disposable sebelumnya; jangan jalankan binary lama di atas schema baru. Setelah ada data riil, pemulihan memerlukan kebijakan backup/forward-fix tersendiri.
- Untuk pekerjaan publikasi nanti: cek status root dan `9drive/`, pertahankan perubahan pengguna. Terbitkan commit aplikasi terlebih dahulu sebelum pointer deployment. Tidak ada deploy, reset, update atau restore sebagai validasi.

### 10.2 Checklist negatif: tidak boleh tersisa di tree aktif

- [ ] `isFacePipeline` sebagai perbandingan tunggal A, `FACE_DIMENSION` global, `spaces[0]`, `spaces.length === 1`, `first grant` sebagai identitas built-in, fallback preset pertama dan label “only supported pipeline” statis. Konstanta A boleh ada **hanya** pada manifest/adapter/fixture/dokumentasi A.
- [ ] `AiPerson` lama berdampingan dengan identity/cluster baru, `AiJob.result` sebagai payload kedua, `updatedAt` sebagai source generation, mixed-owner/profile Book, FK person global untuk bukti lokal, SQL yang bergantung status job ketika membaca hasil. Tidak ada write path atau test mock yang masih menuntut representasi lama.
- [ ] Key `local:<task>` untuk pinned, credential map per task, toggle semua profil karena satu tombol, parser worker lama, OpenAPI contoh berbeda dari client, validasi 512 tersembunyi di aggregate/remote, installer yang hanya menerima satu Face. Periksa Dockerfile/examples, mock worker, e2e discovery dan SDK native.
- [ ] Config `AI_VECTOR_SPACES` yang ditinggalkan, cleanup karena absence di env, owner-wide barrier, health berdasarkan worker Face apa saja, `jobs[0]` untuk menyimpulkan hasil multi-profil, penggabungan UI berdasarkan nama, cursor dan cache tanpa scope.
- [ ] Importer sementara, dual-write, shadow tables, alias route lama, unused feature flag, deprecated CSS/translation, temporary script, dependency tak terpakai, fixture produksi palsu, README/ops yang masih meminta storage reset setiap ganti model. Jangan menghapus fitur yang tetap sah seperti exact grants, worker routing, policy version, tombstone, core-only build dan konversi tampilan aman.

## 11. Rencana validasi dan gerbang rilis

**Fixture integrasi wajib:** dua owner-admin O1/O2, A dan S 512-D dengan ID berbeda dan koordinat sengaja identik, X 256-D, satu profil analysis-only, gambar embedding I/J, empat foto contoh §1, satu video multi-frame, foto grup, duplikat, file trash serta dua worker satu task. Buat semua data sintetis kecuali evaluasi mutu terpisah. Uji ulang dengan katalog dibalik dan A tidak terpasang. Buktikan larangan melalui assertion pada call/store dan database, bukan hanya UI kosong.

| Uji | Kasus kritis / oracle | Titik awal tes yang ada |
|---|---|---|
| Schema & owner | FK silang owner atau profil gagal, tuple berbeda case diuji, duplikat open dan pinned terkendali, delete order dan cleanup setelah cascade. | `backend/tests/ai/people-storage.test.ts`, migration disposable + tes DB baru |
| Policy | Upload T−1/T/T+1, dua switch serentak, toggle consent, delayed reconciliation, A→S→A, revoke video, manual backfill dan automatic balapan. Tepat satu target tiap window. | `automation.test.ts`, `ai-admin.test.ts`, `ai-routing.test.ts` |
| Claim/complete | Grant silang atau revision beda, capability salah, lease kadaluarsa, worker dicabut, zero face, 16/17 wakil, vector terlalu pendek/panjang, frame tak dikirim, replace gagal dan replay sesudah erase. | `ai-jobs.test.ts`, `tasks.test.ts`, `ai-input.test.ts`, `visual-frames.test.ts`, `worker/tests/test_faces.py`, `test_worker.py` |
| Kontrak dan installer | Validator TS/Python menerima/menolak corpus sama, worker lama ditolak, dua built-in Face terpisah, managed toggle tepat, budgets, native discovery, AI off. | `backend/tests/worker-v2-{ai,discovery}.test.ts`, `composition.test.ts`, `frontend/tests/ai/builtin-workers.test.mjs`, tambah tes unit installer tanpa menulis service host |
| Index | Ganti urutan, hapus config, partial outage, missing/empty collection, crash sebelum/sesudah pending/replace, stale lease, reindex tanpa inference, cleanup owner tidak drop global. | `vector-{points,search,sync,qdrant,indexing-service}.test.ts`, `e2e/vector-smoke.mjs` |
| People scope | Query ke space tepat, S failed tidak menahan A, `analysis-only` tidak dihitung, no evidence silang, policy A berubah tidak menyapu S, co-visible dan veto. | `people-{workflow,retrieval,match,outage-deferral}.test.ts` |
| Identity & operasi | Nama kembar tidak auto-link. Overlap 3+2=4, pagination limit 1, hidden, cover invalid, link bersamaan, unlink, split, move, konflik merge, latest safe undo dan reset profil. | `people-{actions,merge-history}.test.ts` + tes baru `people-identity`, `people-unified-view` |
| Remote & cache | Abort/revoke selama grouping dan thumbnail, job lama tiba setelah reset, invalid norm atau policy, cache beda sesi, proof berubah, shared preview. | `people-{remote,remote-engine,thumbnail,thumbnail-cache}.test.ts`, `canonical-preview.test.ts` |
| Task terbuka | Classification taxonomy lama saat lease masih valid, pencarian label, OCR, cloud classification mock, caption/object display, compression guard. | `taxonomy.test.ts`, `label-search.test.ts`, `cloud.test.ts`, `display-tracks.test.ts`, `compression.test.ts` |
| FE | Backfill target tidak tertukar, switch tanpa consent otomatis, profile offline, unified/filter dan back, nama di POST, bulk action diblokir, stale response, logout, keyboard. | `frontend/tests/ai/{task-policy,settings-detail-interaction,people-api,people-page,people-review,people-thumbnail-inflight,vector-index-settings}.test.mjs` |
| E2E | AI off → AI tanpa indeks → vector tanpa People → People A/S → uninstall A → link → Qdrant down → recovery → erase A. O2 tetap utuh. | `e2e/{compose.people.yaml,compose.vector.yaml,people-smoke.mjs,vector-smoke.mjs,worker-smoke.mjs}` dalam lingkungan disposable |

Nama singkat tes backend di atas relatif ke `backend/tests/ai/`; kurung kurawal hanya notasi daftar, **bukan** perintah menjalankan glob. Saat implementasi ikuti `AGENTS.md`: cek target tunggal dari service terkait lewat `../scripts/safe-check.sh npm test -- tests/ai/<nama>.test.ts` atau `.mjs` untuk frontend, satu per satu. Untuk perubahan React jalankan lint DOM dan React Doctor sesuai skill, tanpa membandingkan node DOM langsung. Integrasi/CI pada environment terisolasi berizin, bukan daemon sebagai jalan pintas kontrol memori. **Tidak ada tes runtime yang diklaim lulus oleh laporan ini.**

### 11.1 Mutu dan biaya model — bagaimana memilih S yang benar-benar lebih baik?

- Sebelum benchmark, tetapkan target produk untuk toleransi salah gabung, penurunan coverage, beban review dan envelope CPU/RAM/GPU per host. Gunakan data berizin; pisahkan identitas dan video terkait antara pengembangan, kalibrasi dan evaluasi. Jangan memakai koleksi pengguna diam-diam. Bandingkan A/S pada sumber, resolusi dan perangkat sama. Pertimbangkan juga lisensi/distribusi bobot: `worker/examples/real_models/FACE_MODELS.md` mencatat bobot EdgeFace-S GAMMA beserta adaptasi ONNX berada di bawah **CC BY-NC-SA 4.0**, berbeda dari source inference BSD-3-Clause. Jangan menyetujui penggunaan komersial tanpa hak terpisah yang sesuai.
- Ukur deteksi yang terlewat, track join/split, FPIR/FNIR, precision auto-merge, false-merge per album, fragmentasi per orang, persentase review, konflik manual dan coverage. Pecah menurut pose, ukuran, cahaya, grup, foto/video dan ukuran gallery. Laporkan jumlah sampel, interval ketidakpastian serta kasus gagal. Tidak cukup membandingkan cosine atau mengklaim “lebih baru pasti lebih baik”.
- Ukur warm/cold latency p50/p95, throughput per CPU, peak RSS/VRAM, waktu startup, ukuran model/JSON, beban indeks, penggunaan disk, latensi query album, antrean setelah switch dan kapasitas saat backfill. Jalankan scenario 1, 2 dan banyak profil, overlap 0% dan 100%, untuk mengukur apakah view tetap bounded. Jangan menjadikan semua indeks/resident worker wajib hidup bersamaan.
- Estimasi awal **vektor mentah saja** untuk komponen float32: `jumlah_observation × dimension × 4 byte`. 100.000 wajah × 512 ≈ 195,3 MiB per salinan. Tambah 10.000 wajah baru 256-D ≈ 9,8 MiB; bukan otomatis duplikasi semua hasil A. Backfill penuh 512-D pada 100.000 wajah lain menambah ≈ 195,3 MiB lagi bila jumlah deteksi sama. MySQL JSON, Qdrant graph/payload, checkpoint, thumbnail, backup dan overhead berbeda dan harus diukur. Jangan menampilkan estimasi sebagai disk aktual.
- **Gate keras:** tidak ada kebocoran owner, pencocokan silang, kehilangan kurasi akibat switch, fallback tersembunyi, akses setelah revoke atau penghapusan global implisit pada seluruh skenario pengujian. Mutu S belum memadai → jangan aktifkan policy otomatis S. Kualitas inference model, kualitas clustering dan keberhasilan arsitektur tiga keputusan berbeda.

## 12. Keputusan tersisa dan rekomendasi akhir

| Kapan | Keputusan | Rekomendasi default |
|---|---|---|
| Sudah diberikan | Data saat ini dummy, tidak ingin kode sisa. | Satu implementasi fresh; tidak mengimpor hasil pra-rilis. Jaga sejarah hasil **setelah** rilis. |
| Sebelum coding breaking change | Aturan repo kompatibilitas versi sebelumnya. | Setujui pengecualian pra-rilis terbatas pada skema/kontrak AI. Tetap satu history Prisma dan tidak ubah protokol keluarga lain. Tidak perlu squash seluruh DB. |
| Sebelum finalisasi UX | Apakah pengguna ingin dua kartu selamanya atau satu kartu setelah konfirmasi? | Dua cluster independen sampai **link manual**, lalu Unified default dan Per model opsional. Simpan hubungan di backend. Jangan memakai nama sebagai ID. |
| Sebelum finalisasi kebijakan privasi | Arti revoke analisis vs izin memakai hasil tersimpan, dan retensi identity tanpa cluster. | Pisahkan tombol stop, revoke penggunaan, dan erase; jelaskan dampak setiap tombol. Blokir akses terkait saat izin penggunaan dicabut. Identity kosong dari unlink disimpan privat sampai dihapus, bukan album kosong. |
| Sebelum menawarkan S yang sebenarnya | Kandidat, lisensi, hardware sasaran, toleransi mutu dan scope video. | Tidak perlu memilih S sekarang. Mulai dengan fixture; tetapkan angka gate **sebelum** melihat perbandingan A/B. |
| Hanya bila nanti diminta reset nyata | Environment, DB/volume, owner dan data non-AI yang boleh dibuang. | Minta izin terpisah untuk target persis. Untuk desain dan pengembangan cukup DB disposable baru. |

**Kesimpulan:** kerjakan isolasi sebagai invariant sejak skema pertama, bukan menambahkan dropdown lalu memperbaiki efeknya belakangan. Model boleh diganti sesering yang diperlukan. Pengguna yang tidak ingin menyatukan identitas tetap mendapatkan album per model; pengguna yang ingin satu Rizky cukup menautkannya. Ukuran keberhasilan paling sederhana: **A dapat dicopot, S dapat berjalan, album lama masih terbuka, dan satu klik switch tidak menulis ulang satu pun hasil lama.**
