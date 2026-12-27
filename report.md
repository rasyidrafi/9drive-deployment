# Audit arsitektur 9Drive — Face analysis, indeks biometrik, dan People

**Keputusan yang disarankan:** pertahankan pemilihan **pipeline yang persis**, tetapi hilangkan ketergantungan kode umum pada **satu nama pipeline**. Jadikan YuNet + EdgeFace-S GAMMA profil bawaan pertama, bukan syarat permanen seluruh sistem. Jangan menjadikan `face.analysis` tugas bebas-model seperti OCR. Jangan membuka isian Custom bebas hanya untuk menyamakan tampilan dengan Image embedding.

**Cakupan:** audit statis lintas deployment, aplikasi `9drive` pada `1fbf64ba` beserta perubahan lokal frontend, kontrak, SDK Python, penyimpanan, jalur pencocokan dan tes. Semua rujukan aplikasi relatif ke `9drive/`. Singkatan `AI/` = `backend/src/modules/ai/`, `UI/` = `frontend/src/modules/ai/`, `SDK/` = `worker/nine_drive_worker/`. Nomor baris merujuk snapshot ini. Tidak membaca konfigurasi privat, data pengguna, atau layanan aktif. Tidak menjalankan model, tes, migrasi, atau deployment. Temuan mengenai pipeline kedua adalah analisis dampak, bukan laporan insiden produksi.

## 1. Jawaban dan koreksi terhadap rekomendasi awal

**Apakah Face analysis harus fixed?** Tidak. Deteksi wajah, penentuan landmark, alignment, preprocessing, ekstraksi embedding dan pelacakan antarfoto/frame membutuhkan implementasi yang cocok dengan model. Itu tanggung jawab adapter worker. Dua model yang benar-benar memiliki kontrak input, output dan preprocessing sama bisa memakai adapter yang sama. Mengganti bobot tetap menghasilkan revisi baru; format ONNX atau panjang vektor yang sama tidak membuktikan kompatibilitas identitas.

**Apakah backend sudah agnostik?** Sebagian. Antrean, penyimpanan job, pembentukan nama koleksi, pencarian dan sebagian retrieval People sudah mengenal profil generik. Validasi izin, hasil, konfigurasi People, SDK serta kebijakan keputusan masih mengunci pipeline tertentu. Mengganti satu konstanta atau hanya menambahkan preset kedua tidak cukup.

**Apa yang perlu dikoreksi?** Pernyataan “backend cukup menerima hasil standar dari worker” terlalu luas. Backend tidak perlu menjalankan neural network, tetapi harus dapat memutuskan: profil mana yang dipercaya, hasil mana valid untuk job itu, hasil mana boleh dibandingkan, dan kebijakan mana layak membuat keputusan identitas. Empat keputusan ini berbeda. Begitu pula status *worker online*, *bisa menerima job*, *bisa diindeks*, dan *layak untuk People*.

**Dampak ke UI sekarang:** gambar menunjukkan switch aktif dan persetujuan, bukan kegagalan izin. `UI/settings-ml-policy-row.tsx:238–253` sengaja merender teks statis dan checkbox. `settings-ml-policy-state.ts:48–51` mengisi preset bawaan saat diaktifkan. Mengubah tampilan menjadi baris yang dapat dibuka aman sebagai pekerjaan UX; memberi kesan model lain sudah dapat dipakai tidak aman.

## 2. Perbandingan dengan modul lain

| Jalur | Apa yang bebas berubah? | Apa yang tetap dipatok? | Pelajaran untuk wajah |
|---|---|---|---|
| OCR, caption, object detection | Model dapat ditentukan saat claim oleh worker yang disetujui. | Task, format hasil, batas ukuran, sumber dan izin. OCR/objek juga memvalidasi referensi frame. | Pakai format hasil baku dan adapter, bukan mekanisme memilih model sembarang. |
| Classification | Model eksekusi bisa berbeda antarjob. | Versi taksonomi job, validitas label dan provenance. | Contoh terbaik untuk validasi semantik **setelah** membaca job, bukan terhadap konfigurasi terbaru. |
| Image embedding | ID dan revisi bisa dikonfigurasi, output 1–2048 komponen. | Grant persis, dimensi konkret ketika diindeks, pencarian satu ruang. | Contoh terdekat untuk grant, pemisahan ruang dan selector. Tidak menjamin setiap Custom punya indeks. |
| Face analysis | Worker dapat berbeda jika memenuhi grant yang sama. | Identitas pipeline, revisi, panjang 512, norm, kualitas, tracking, persetujuan serta input. | Ubah pembatasan nama tunggal menjadi daftar profil yang disetujui. Tetap exact. |
| Vector index/search | Mendukung beberapa profil; pencarian memeriksa ulang sumber. | Satu dimensi per tuple; koleksi dipisah; penyimpanan turunan. | Gunakan kembali mekanisme ini. Tidak perlu membuat database wajah kedua. |
| People | Sebagian jalur sudah memfilter `space`; algoritma menerima vektor. | Tepat satu ruang bawaan, sebagian validasi 512, aturan global EdgeFace, asumsi urutan konfigurasi. | Pisahkan ruang aktif dari daftar ruang tersimpan dan injeksikan kebijakan yang cocok. |
| Media, compression, processing | Worker dipilih lewat kemampuan, format, routing, kapasitas dan kesiapan. | Dukungan operasi tidak menjamin kesetaraan semantik hasil. | Tiru pemisahan kapabilitas dari kesiapan; jangan pakai status task saja untuk menunjukkan profil siap. |

**Bukti lintas modul:** `AI/tasks.ts:37–105`, `enrollment.ts:7–18`, `job-claim.ts:53–58,141–145,371–425`, `job-service.ts:117,160–168`, `vector/points.ts:17–62`, `vector-search.ts:71–120`, `backend/src/modules/workers/readiness.ts:38–78`, `contracts/worker/v2/AI.md:72–73,103,118,144–159`.

Untuk keempat tugas nonvektor, `queueProfile()` mengosongkan model pada kunci antrean; `permitsExecution()` tetap menuntut grant eksekusi konkret. Untuk dua tugas vektor, profil target tidak boleh diganti saat claim. Menambah `face.analysis` ke `modelAgnosticTasks` akan menghapus pembedaan profil pada antrean dan mengubah semantik deduplikasi. **Jangan lakukan itu.**

Ada pola lain yang lebih relevan daripada dropdown: klasifikasi memeriksa label terhadap taksonomi yang dipatok pada job bahkan bila katalog sudah berubah. Terapkan prinsip serupa untuk spesifikasi hasil wajah. Kebijakan People yang boleh berganti tanpa inference ulang harus tetap terpisah dari spesifikasi inference tersebut.

## 3. Penelusuran satu job dan titik penguncian

### A. Konfigurasi → registrasi → penjadwalan

1. `UI/machine-learning-workers.ts:168–197,272–284` mendefinisikan satu preset wajah; `settings-ml-register.tsx:17–29` mengisi dan mengunci grant. Selector policy dan registrasi harus memakai sumber kapabilitas yang sama. Periksa pula jalur manual `settings-ml-try-file.tsx`, Existing library `settings-ml-backfill*.tsx` serta retry. Mengubah New uploads saja membuat pilihan tidak konsisten.
2. `AI/face-pipeline.ts:1–12` mendefinisikan pasangan ID/revisi, dimensi dan norm. `tasks.ts:74–78` memeriksa grant; `automation-policy.ts:5–16` melakukan pemeriksaan sendiri, termasuk pengecualian task nonaktif kosong. `admin-job-actions.ts:59–65` memeriksa kembali retry. Profil baru harus lolos di semua titik, bukan hanya di API simpan.
3. `AI/automation-service.ts:41–42` juga memakai schema saat **membaca** policy tersimpan. `job-claim.ts:54–55,163–165` mem-parse keseluruhan daftar grant. Jika profil lama langsung dibuang dari schema, konfigurasi lama berpotensi gagal dibaca atau satu grant usang membuat worker dengan beberapa task tidak lolos pemeriksaan. Pisahkan *dapat dibaca secara historis* dari *diizinkan untuk pekerjaan baru*.
4. `AI/automation-policy.ts:32–61` membedakan grant berubah dari grant mulai/berhenti. `automation-service.ts:82–128` mengelola pencabutan dan jendela izin. Pergantian profil New uploads bukan perintah untuk memproses ulang koleksi lama. `admin-enqueue.ts:46–68` dan `contracts/worker/v2/AI.md:82–88` mensyaratkan persetujuan eksplisit untuk operasi wajah; video memiliki syarat tambahan.
5. `SDK/client.py:163–189` menolak pasangan lain; `SDK/builtins.py:46,121` memetakan satu built-in dan membatasi jumlah entri wajah pada jalur itu. Ini bukan bukti semua worker eksternal harus menjalankan kode identik. Registry baru harus membedakan profil yang **didukung server** dari profil yang **benar-benar dipasang** pada worker.

### B. Inference → hasil → validasi

| Tahap | Bukti implementasi | Bagian spesifik model |
|---|---|---|
| Input | `contracts/worker/v2/AI.md:119,144–146` | Server memberi `preview-1536`, sampai empat frame; koordinat mengacu ke frame yang dikirim. Adapter tidak berhak meminta sumber asli. |
| Deteksi & alignment | `worker/examples/real_models/face_pipeline.py:19,30–57,69–141` | YuNet, urutan landmark, transformasi non-reflektif, RGB 112×112, CHW FP32, skala [-1,1]. |
| Ekstraksi | `face_pipeline.py:144–184`, `SDK/runner.py:103–104` | Output `[1,512]`, nilai finite, normalisasi L2; bentuk output dikunci lagi di SDK umum. |
| Tracking | `SDK/faces.py:31–48`, `aggregation.py:113` | Gerak/spasial dan ambang similarity 0,80 serta 0,88. Ini bukan threshold People. |
| Penerimaan | `AI/job.routes.ts:27`, `tasks.ts:37–45,105–125`, `face-pipeline.ts:11–12` | Schema hasil global memeriksa panjang 512 sebelum validasi kontekstual. Batas 16 wakil, norm ±0,001, kualitas dan frame tetap penting. |
| Pembacaan ulang | `AI/admin-results.ts:37–38`, `vector/points.ts:90+`, `people/sync-observations.ts:24–44` | Parser hasil juga dipakai setelah penyimpanan. Perubahan hanya di endpoint completion dapat membuat data baru tidak bisa ditampilkan atau diindeks. |

**Implikasi:** gunakan dua tahap validasi. Pertama, schema transport membatasi task, struktur, banyaknya wajah, panjang maksimum keras, nilai finite, kualitas dan ukuran JSON. Kedua, setelah autentikasi dan verifikasi lease, ambil spesifikasi dari **job dan grant eksekusi**, bukan pasangan ID yang dikirim ulang oleh worker atau setting pengguna saat ini. Periksa setiap embedding terhadap dimensi tepat, norm dan frame aktual sebelum commit. Gunakan validator yang sama ketika memproyeksikan hasil lama. Hasil kosong `faces: []` tetap valid untuk job sah; ia tidak membuktikan profil tertentu atau mengizinkan job tanpa profil.

Kontrak juga mengunci pilihan: `contracts/worker/v2/AI.md:73,152` dan `openapi.json:5669–5679,6914–6917,7202–7231` menetapkan identitas serta panjang array. `AI/index.ts:61` mengaitkan anggaran request dengan 16 × 512. Bahkan pipeline kedua berdimensi sama tidak otomatis sesuai dengan kontrak lama. Ukur payload JSON terburuk, concurrency, waktu CPU dan memori sebelum memperbesar batas. Jangan menyalin maksimum 2048 dari satu embedding citra ke 16 wajah.

### C. MySQL → Qdrant → People

**Bagian yang sudah tepat dan layak dipertahankan**

- `backend/prisma/schema.prisma:667–712`: `AiJob` unik pada `(fileId, task, modelId, modelRevision)`. A dan B dapat memiliki job berbeda untuk file sama; dimensi bukan bagian kunci. Tidak perlu langsung membuat tabel job kedua. Mengganti arti revisi lama justru berbahaya.
- `AI/vector/points.ts:17–62`: `parseSpaces()` menerima hingga 32 ruang total, menolak tuple duplikat, membentuk nama koleksi dari task, model, revisi dan dimensi. `findSpace()` mencari dengan tuple karena job tidak menyimpan dimensi tersendiri. `grantSchema` dan `isValidSpace()` **keduanya** mengunci wajah.
- `AI/vector-source.ts:24–46`, `vector-sync.ts:21–68`, `vector-search.ts:71–120`: hasil MySQL adalah sumber kebenaran. Qdrant merupakan turunan dengan status pending/indexed/failed. Kandidat diperiksa ulang terhadap sumber dan pemilik. Selesai inference bukan berarti sudah terindeks.
- `backend/prisma/schema.prisma:793–833`: sumber dan observasi People sudah mencatat ruang dan job. `AI/people-retrieval-rows.ts:11–47`, `people/sync-matching.ts:58–67,207–218`, `people/match-evidence.ts:115,143` dan `people/representatives.ts:31–38` memiliki filter/pengelompokan per ruang. Ini fondasi, bukan bukti dukungan multi-pipeline ujung ke ujung.

**Asumsi yang memblokir perubahan**

| Prioritas | Temuan | Dampak jika validasi nama saja dilonggarkan |
|---|---|---|
| P0 | `AI/people/config.ts:8–21` menuntut tepat satu ruang wajah dengan ID, revisi dan dimensi bawaan. | People tidak dapat dikonfigurasi untuk B. Menghapus syarat jumlah saja membuka masalah berikutnya. |
| P0 | `AI/people/sync-matching.ts:320–325` menggunakan `context.config.spaces[0]` untuk batch, sedangkan jalur lain mencari `target.space`. | Dengan beberapa ruang, urutan konfigurasi dapat menentukan scope yang salah atau membuat bukti tidak lengkap. Ini bukan bukti vektor saat ini tercampur. |
| P0 | `AI/people-source-work.ts:40–66` memilih job selesai berdasarkan task dan pemilik, kemudian `findSpace`; sumber yang dipilih tanpa ruang dikenali memicu `Unsupported People pipeline`. `people-repository.ts:70–100` juga memuat job lintas profil sebelum menilai kelayakan. | Profil historis, nonaktif, atau khusus analisis dapat mengganggu sinkronisasi jika scope tidak diterapkan sebelum pagination, pemeriksaan kesiapan dan ingest. |
| P0 | `AI/vector-sync.ts:71–85` mencari koleksi yang tak lagi terdaftar melalui `AiVectorEntry`, memanggil `store.drop()` bila ada, lalu menghapus entri. | Mengganti daftar ruang deployment A→B bukan cara aman mengganti preferensi pengguna. Koleksi turunan A bisa hilang untuk seluruh pengguna. Ini tidak sama dengan penghapusan hasil MySQL. |
| P1 | `AI/people/match-evidence.ts:129` menuntut panjang global 512. | Profil berdimensi lain bisa lolos inference namun bukti tidak dipakai. Validasi harus menerima dimensi milik scope. |
| P1 | `AI/people/policy.ts`, `match.ts`, `auto-merge.ts`, `retrieval-evidence.ts`, `sync-matching.ts:28,123–147` membaca kebijakan global. | Ambang pengambilan kandidat dan ambang keputusan bisa tidak konsisten. Mengubah hanya final match tidak dapat mengembalikan kandidat yang sudah disaring. |
| P1 | `AI/people/work.ts:15` menghitung work key dari versi matcher, policy dan daftar koleksi. `people-remote.ts:127,167–175` dan `people-remote-engine.ts:64–95,132–136` menunjukkan jalur bukti jarak jauh. | Perubahan profil aktif atau policy harus menjadwalkan evaluasi yang tepat. Worker remote dan lokal harus menyepakati versi dan scope; jika tidak, tunda keputusan. |
| P1 | `AI/admin-job-actions.ts:89` menghapus preview kanonis berdasarkan pemilik dan file saat operasi wajah; `docs/people.md:29,69` menjelaskan invalidasi sumber dan cache. | Dua pipeline pada file yang sama belum tentu independen dalam lifecycle preview, thumbnail, riwayat dan pemulihan. Uji kasus berbagi file sebelum migrasi paralel. |

P0/P1 menyatakan **penghambat rilis perluasan**, bukan tingkat insiden pada konfigurasi satu pipeline yang valid. Contoh konfigurasi deployment `.env.example:57–59` serta `9drive/compose.ai-qdrant.yml:19–22` memisahkan aktivasi People dari daftar vector space. Daftar tersebut bersifat operasional, bukan setting per akun.

## 4. Risiko semantik: satu dimensi bukan satu identitas

Dua recognizer 512-D dapat memetakan satu wajah ke basis koordinat berbeda. Cosine dapat dihitung secara numerik tetapi tidak punya interpretasi identitas yang tervalidasi lintas ruang. Perubahan detector, alignment atau tracking juga dapat mengubah wajah yang ditemukan, crop dan kualitas, meski recognizer sama. Untuk 9Drive, pertahankan aturan konservatif kontrak: perubahan artefak, sampling, preprocessing, tracking, alignment atau normalisasi berarti revisi baru. Jangan menyalin slot 0 dari job A ke slot 0 job B sebagai orang yang sama.

Ada tiga versi independen:

| Perubahan | Tindakan yang sesuai | Tidak diperlukan secara otomatis |
|---|---|---|
| Pipeline inference berubah | Revisi baru, hasil baru untuk file yang disetujui, ruang baru, evaluasi ulang People. | Menghapus hasil lama atau mengubah job lama. |
| Qdrant hilang, sumber dan profil valid | Bangun ulang indeks dari hasil MySQL yang sah; ikuti prosedur checkpoint `docs/vector-index.md:46–48`. | Memanggil model lagi. |
| Matcher atau ambang keputusan berubah | Versi policy/matcher dan work key baru, evaluasi ulang bukti dalam ruang sama, hormati keputusan manual. | Koleksi baru atau inference baru selama output inference tidak berubah. |

`AI/people/policy.ts:1–16` memberi nama `edgeface-s-heuristic-v1`: review 0,62; place 0,76; create 0,82; weakPlace 0,85; merge 0,90; pair 0,94; margin 0,06; kualitas minimum/core 0,25/0,65. Ini **heuristik, bukan probabilitas atau akurasi terukur**. `EVIDENCE_FLOOR` saat ini 0,56. Ambang tracking worker juga perlu dikalibrasi, tetapi tidak boleh diubah dengan sekadar mengganti policy People karena tracking mengubah hasil inference.

## 5. Arsitektur target minimum

### 5.1 Registry tepercaya, bukan katalog model yang bisa menjalankan kode

Mulai dengan descriptor tervalidasi saat startup, berdampingan dengan konfigurasi existing. Jangan mewajibkan Qdrant agar face analysis dasar tetap berjalan. Jangan menambah tabel atau layanan baru sebelum ada kebutuhan konfigurasi dinamis. Satu definisi kontrak lintas layanan, DTO publik terfilter, pengujian kesesuaian TypeScript/Python; masing-masing service tetap memiliki implementasinya.

| Konsep | Isi dan batas otoritas |
|---|---|
| **PipelineSpec** | Kunci immutable `(task, modelId, modelRevision)`; versi kontrak input dan hasil, dimensi tepat, norm, batas, definisi quality/tracking, referensi manifest artefak yang disetujui. Tidak boleh ada dua definisi untuk tuple sama. |
| **Worker capability** | Grant exact, versi SDK/protokol, kapabilitas yang disetujui, status, kapasitas dan routing. Worker tidak boleh menentukan sendiri batas validasi atau profil People tepercaya. |
| **VectorSpace** | Proyeksi profil yang diizinkan untuk indeks; gunakan identitas koleksi existing. Pertahankan nama dan hash koleksi lama. Bukan sumber izin inference. |
| **PeoplePolicy** | Versi matcher, ID kebijakan, profil kompatibel, threshold retrieval, kualitas, assignment, merge dan batas bukti. Hanya profil yang tervalidasi mendapat izin grouping otomatis. |
| **Owner selection** | Profil New uploads, izin wajah/video, izin indeks, status People, ruang aktif dan generasi bila diperlukan. Tidak boleh mengubah konfigurasi koleksi global. |

Gunakan status terpisah: *boleh dibaca*, *boleh dijadwalkan*, *boleh diindeks*, *boleh untuk People*. Profil dinonaktifkan tidak otomatis tak terbaca. Penghapusan data dan pencabutan izin tetap berlaku di setiap status. Simpan spesifikasi historis tanpa harus mempertahankan model terpasang.

**Pilihan desain:** satu ruang People aktif, banyak profil yang dapat dikenali. Pada rilis pertama cukup satu ruang aktif per deployment, eksplisit dan tidak berdasarkan indeks array. Jika profil berbeda antar-owner diperlukan, simpan referensi aktif pada state owner dengan revision guard dan migrasi aditif; jangan mengklaim pilihan personal bila konfigurasi masih global. Jika People aktif, blokir perubahan New uploads ke profil yang tidak cocok atau arahkan ke proses transisi yang jelas. Untuk eksperimen, boleh dukung analisis tanpa People hanya jika ingest benar-benar mengecualikannya.

### 5.2 Alur keputusan yang disarankan

1. **Registrasi:** admin memilih tuple yang diizinkan server. Worker membuktikan dukungan kontrak lewat pemeriksaan kapabilitas dan fixture. Grant adalah otorisasi, bukan bukti matematis bahwa bobot yang benar dijalankan. Gunakan manifest, provenance dan verifikasi artefak untuk worker yang dikelola.
2. **Enqueue:** baca pilihan pemilik dan consent sesuai jenis operasi. Pin tuple job. Pertahankan exact grant, deduplikasi dan provenance. Offline berarti menunggu bila kebijakan otomatis mengizinkan, bukan fallback ke model lain.
3. **Claim dan completion:** validasi owner, status, izin, worker, lease, sumber dan frame. Resolve spesifikasi job immutable. Tolak hasil salah profil/dimensi atau melanggar batas; jangan percaya metadata dari payload untuk memilih validator.
4. **Index:** hanya sumber yang masih sah dan diizinkan. Gunakan `findSpace` exact. Bedakan tidak dikonfigurasi, pending, failed, dan indexed. Jangan buat collection dari string input pengguna.
5. **People:** turunkan `scope = (owner, activeSpace, generation, matcherVersion, policyVersion)` sekali, teruskan ke ingest, readiness, retrieval, cache, operasi remote dan commit. Periksa ulang scope saat menyimpan. Bukti hilang, versi berbeda atau calon lintas ruang → tunda, jangan auto-merge.
6. **Lifecycle:** invalidasi consent, penghapusan permanen, trash, revoke dan rollback harus menjangkau semua generasi terkait, termasuk staging. Jangan menerjemahkan “nonaktif” sebagai “sudah dihapus”.

### 5.3 Kompatibilitas kontrak

- Tahap refactor tanpa perubahan perilaku: pertahankan v2, payload, nama tuple, norm, batas, hasil dan koleksi saat ini. Uji replay fixture lama.
- Sebelum mengaktifkan profil kedua, buat kemampuan/versi protokol yang dinegosiasikan. Karena v2 memiliki `const` dan panjang array tetap, jangan mengirim profil baru ke klien v2 lama. Gunakan versi baru bila domain grant/hasil diperluas tanpa mekanisme negosiasi yang kompatibel. Jangan menambahkan field begitu saja ke objek strict.
- Perbarui bersama `contracts/worker/v2/AI.md` sebagai deskripsi legacy, spesifikasi baru, OpenAPI, parser backend, SDK, validator hasil, built-ins, UI registrasi dan dokumentasi. Lindungi pembacaan policy/grant lama tanpa mengizinkan eksekusi baru yang tidak disetujui.
- Uji dua arah: SDK lama terhadap server baru dengan profil lama; SDK baru terhadap server lama hanya dengan kemampuan yang didukung. Rollback binary tidak aman bila binary lama tidak dapat membaca policy/grant yang sudah berisi B. Siapkan kompatibilitas baca lebih dahulu.

## 6. UX yang direkomendasikan

**Sekarang:** samakan struktur baris dengan Image embedding: nama, deskripsi, status worker, chevron dan switch terpisah. Area terbuka menampilkan `Face pipeline`, nama, badge Built-in bila benar, revisi, dimensi, worker yang cocok, status indeks dan status People. Jika hanya satu pilihan, tampilkan nilai statis dengan keterangan “Hanya satu pipeline yang didukung server ini.” Jangan membuat dropdown kosong atau Custom palsu. Persetujuan wajah dan video tetap terlihat ketika dibutuhkan; jangan menyembunyikan alasan task belum berjalan di balik panel tertutup.

**Setelah ada dua profil benar-benar didukung:** tampilkan dropdown berbasis katalog backend. Jika ada profil eksternal, gunakan “Registered pipeline” untuk memilih profil yang telah disetujui, bukan ID/revisi arbitrer. Tampilkan penjelasan dampak: “Berlaku untuk unggahan baru. Foto lama belum diproses ulang.” Jika profil belum disetujui untuk People, tampilkan alasannya sebelum pengguna menyimpan. Jangan ubah izin, mulai backfill, atau memindahkan identitas ketika pengguna hanya membuka dropdown.

**Status yang tidak boleh digabung:** registered ≠ online ≠ dapat dijadwalkan ≠ indexed ≠ People ready. `UI/settings-ml-policy-row.tsx:45–61` menghitung worker terdaftar dan online; `backend/src/modules/workers/readiness.ts` juga mempertimbangkan routing dan kapasitas. Gunakan label sesuai yang benar-benar diukur. Worker terdaftar tetapi paused bukan alasan menghapus pilihan tersimpan.

## 7. Migrasi: lindungi kurasi pengguna lebih dahulu

**Rekomendasi rilis pertama:** jangan menawarkan switching otomatis pada library People yang sudah berisi keputusan. Dukung profil kedua di lingkungan kosong/terisolasi terlebih dahulu. `docs/people.md:7,18,22,29–31` menyatakan tidak ada importer wajah, menguraikan prioritas keputusan manual dan invalidasi saat reprocessing. Tidak ada dasar untuk menjanjikan semua nama dan kurasi berpindah otomatis.

Bila migrasi library aktif menjadi kebutuhan produk, buat sebagai operasi eksplisit terpisah:

1. **Preflight read-only.** Inventaris agregat per pemilik: sumber eligible, file tanpa akses, job tersisa, ruang, jumlah identitas, konfirmasi, penolakan, veto, album tersembunyi, pertanyaan dan operasi. Periksa kapasitas dua indeks, kompatibilitas semua replica dan ketersediaan sumber. Jangan mencetak vektor atau data pribadi.
2. **Siapkan B tanpa mencabut A.** Persistensi generasi terisolasi harus tersedia sebelum dual-run. Pisahkan keputusan dan pertanyaan per generasi atau pertahankan B di staging yang tidak dapat menulis data aktif. Kolom `space` pada observasi saja tidak menjamin isolasi `AiPerson`, history, queue dan cache. Periksa `schema.prisma:757–890` dan `AI/people/{actions,history,undo-entry,work}.ts` sebelum memilih skema.
3. **Backfill B dengan persetujuan eksplisit.** Hanya media yang memenuhi syarat, izin video terpisah. Job idempotent, batch terbatas, resume/cancel, pencatatan kegagalan tanpa data sensitif. Jangan menimpa hasil A. Ukur dampak ke pekerjaan normal.
4. **Rekonsiliasi.** File dan frame sama serta overlap kotak hanya petunjuk untuk review, bukan bukti identitas. Jangan memindahkan label berdasarkan cosine antarprofil, nomor slot atau kemiripan nama. Pertahankan veto dan keputusan manual; jika tak bisa dipetakan secara aman, minta tinjauan atau blokir cutover. Jangan menjanjikan undo lintas generasi.
5. **Cutover terjaga.** Bekukan atau replay perubahan kurasi selama handoff, periksa versi sumber, coverage, consent dan konflik. Pindahkan referensi aktif secara atomik per scope; batalkan commit lama melalui pemeriksaan generasi. Invalidasi cache, pertanyaan, antrean dan thumbnail yang tak lagi berlaku.
6. **Rollback dan retensi.** Kembali ke A hanya bila masih diizinkan, tersedia, sinkron, dan tidak menghidupkan kembali data yang sudah dihapus. Tentukan masa retensi dan persetujuan penghapusan A secara terpisah. Jangan menghapus profil dari daftar ruang global sementara pemilik lain memakainya. Uji berhenti di setiap tahap dan pemulihan setelah crash.

**Batas tegas:** jika isolasi generasi dan pemulihan belum ada, jangan menjalankan langkah 2–6 pada library aktif. Alternatif paling sederhana adalah dukungan profil berbeda untuk instalasi baru saja, tanpa migrasi otomatis.

## 8. Riset pembanding dan validasi mutu

Rujukan berikut membedakan prinsip teknis dari klaim tentang instalasi ini. Riset primer audit adalah kode, kontrak dan dokumentasi lokal. Tautan publik di bawah adalah rujukan bibliografis untuk verifikasi desain, bukan hasil benchmark atau verifikasi online pada sesi ini.

- [FaceNet, Schroff dkk., CVPR 2015](https://openaccess.thecvf.com/content_cvpr_2015/html/Schroff_FaceNet_A_Unified_2015_CVPR_paper.html) dan [ArcFace, Deng dkk., CVPR 2019](https://openaccess.thecvf.com/content_CVPR_2019/html/Deng_ArcFace_Additive_Angular_Margin_Loss_for_Deep_Face_Recognition_CVPR_2019_paper.html): jarak/sudut dipelajari dalam ruang representasi. Keduanya bukan bukti kompatibilitas dua checkpoint.
- [Towards Backward-Compatible Representation Learning, Shen dkk., CVPR 2020](https://arxiv.org/abs/1912.01603): kompatibilitas representasi lintas versi merupakan tujuan pelatihan dan evaluasi tersendiri. Tidak ada mekanisme sejenis yang ditemukan di jalur 9Drive yang diperiksa.
- [EdgeFace](https://ieeexplore.ieee.org/abstract/document/10388036/) dan catatan lokal `worker/examples/real_models/FACE_MODELS.md:3–12`: verifikasi versi artefak, konversi, fixture dan hak penggunaan. Dokumentasi lokal mencatat bobot EdgeFace-S GAMMA dengan CC BY-NC-SA 4.0, berbeda dari lisensi source inference. Tinjau izin penggunaan dan distribusi sebelum menambah preset; jangan menganggap lisensi source otomatis berlaku pada bobot.
- [Qdrant Collections](https://qdrant.tech/documentation/concepts/collections/) dan `docs/vector-index.md`: kesesuaian ukuran/metrik adalah syarat penyimpanan, bukan bukti kompatibilitas identitas. Gunakan koleksi existing per profil.
- [NIST FRTE 1:N](https://pages.nist.gov/frvt/html/frvt1N.html): identifikasi dengan galeri memiliki risiko berbeda dari verifikasi sepasang wajah. Untuk People, ukur juga kualitas cluster dan kesalahan penggabungan, bukan hanya akurasi pasangan.

**Rencana evaluasi sebelum memberi label People-ready:**

- Gunakan data berizin, dengan pemisahan identitas antara pengembangan, kalibrasi dan evaluasi. Pisahkan video/source yang terkait agar frame berulang tidak menaikkan angka secara semu. Jangan pakai library produksi sebagai corpus diam-diam.
- Bandingkan A/B dengan sumber dan kondisi sama. Ukur deteksi gagal, wajah tanpa embedding, kesalahan join/split track, false matches dan missed matches, precision auto-merge, fragmentasi identitas, proporsi review, coverage serta konflik terhadap veto manual. Laporkan jumlah sampel dan interval ketidakpastian; kelompokkan menurut ukuran wajah, kualitas, pose, kondisi cahaya dan foto/video.
- Uji banyaknya identitas, foto grup, duplikat dan wajah mirip. Prioritaskan pencegahan salah gabung. Tetapkan batas penerimaan bersama pemilik produk **sebelum** melihat hasil. Jika bukti belum memadai, hanya izinkan analisis atau review manual, bukan auto-merge.
- Ukur p95 latency, peak memory, ukuran JSON maksimum teramati, throughput backfill dan biaya penyimpanan ganda. Validasi jalur lokal dan remote dengan fixture yang sama. Ambang baru tidak boleh mengubah hasil profil lama tanpa perubahan versi eksplisit.

## 9. Urutan implementasi dan gerbang rilis

| Tahap | Perubahan terfokus | Syarat lulus |
|---|---|---|
| 0 — Perjelas UX | Baris konsisten, alasan model tetap, status exact dan consent. | Tidak ada perubahan payload, grant, default atau otomatisasi. |
| 1 — Refactor profil tunggal | Registry internal dengan A saja, validator kontekstual, scope People eksplisit, policy terinjeksi. | Job lama, dedup, koleksi, hasil pencocokan dan keputusan manual tetap kompatibel. AI tetap opsional. |
| 2 — Profil B terbatas | Kontrak kompatibel, SDK/adapter, grant, retry, provisioning, uji isolasi; gunakan fixture sintetis dulu. | A dan B berdimensi sama tetap terpisah. Worker lama tidak menerima B. Hasil historis terbaca. Tidak ada fallback. |
| 3 — People B pada library kosong | Validasi policy, benchmark berizin, uji remote, konfigurasi ruang aktif eksplisit, UI katalog. | Scope tidak bergantung urutan; kesiapan benar; metrik dan pengujian operasional disetujui. |
| 4 — Library aktif, opsional | Generasi, rekonsiliasi, review, cutover, rollback dan retensi. | Tidak ada kehilangan kurasi diam-diam, pemulihan teruji, revoke/delete berlaku di seluruh generasi. |

**Tidak perlu menunggu tahap 4** untuk merapikan UX, memisahkan adapter, atau mendukung instalasi baru. Sebaliknya, jangan membuat seluruh migrasi biometrik hanya untuk menyamakan tampilan dropdown.

### Matriks pengujian untuk implementasi berikutnya

| Area / titik awal | Kasus wajib |
|---|---|
| Backend `tests/ai/people-workflow.test.ts:19`, `ai-jobs.test.ts`, `AI/tasks.ts`, `job-service.ts` | Pertahankan penolakan profil tak dikenal. Uji A/B, grant silang, retry profil deprecated, worker grant campuran, perubahan setting di tengah lease, completion kosong dan array berdimensi campur. |
| Kontrak, `worker/tests/test_faces.py`, `worker/examples/real_models/tests/test_face_pipeline.py` | v2 lama, negosiasi baru, fixture deterministik, landmark/normalisasi, norm batas, kualitas, frame palsu, track ambigu, 16 vs 17 wakil, payload terlalu besar. |
| Vector dan People `tests/ai/people-match.test.ts`, `people-workflow.test.ts`, `people-actions.test.ts` | A/B keduanya 512, C berdimensi berbeda sebagai fixture negatif/positif sesuai kontrak; tukar urutan konfigurasi; sumber A historis ketika B aktif; owner berbeda; tidak ada bukti silang; policy baru mengganti work key. |
| Lifecycle `tests/ai/people-thumbnail.test.ts`, `ai-jobs.test.ts`, `display-tracks.test.ts`, `visual-frames.test.ts` | Preview bersama satu file, trash/restore, erase, revoke video, job stale, crash setelah pending, indeks tertinggal, hasil parsial, invalidasi thumbnail; rollback tidak memulihkan data terhapus. |
| Frontend `tests/ai/settings-detail-interaction.test.mjs`, `task-policy.test.mjs` | Tidak ada Custom tak didukung; registrasi dan policy sinkron; status offline/paused/unknown; inspect tanpa mutasi; consent tidak dipilih otomatis; Existing library tidak berjalan ketika selector berubah. |
| Integrasi terisolasi `e2e/compose.people.yaml`, `e2e/compose.vector.yaml` | AI off, AI tanpa indeks, indeks tanpa People, profil lama saja, B pada library kosong, perbedaan versi replica, lokal vs remote, pembatalan dan restart. Gunakan lingkungan disposable terpisah, bukan deployment live. |

## 10. Kesimpulan keputusan produk

**Pertahankan exact binding; buat profil dapat diganti melalui konfigurasi yang dipercaya.** Arsitektur yang paling cocok bagi 9Drive adalah gabungan pola exact grant dan vector space milik Image embedding, validasi versi job milik Classification, serta adapter worker yang sudah ada. People menambah kebutuhan khusus: pemilihan ruang eksplisit, kalibrasi kebijakan, dan perlindungan kurasi.

Untuk kebutuhan saat ini, perbaikan bernilai tertinggi adalah membuat alasan model tunggal dan status kesiapan terlihat jelas. Untuk dukungan model kedua, prioritas teknis pertama bukan dropdown atau Qdrant baru, melainkan kontrak profil immutable, validasi kontekstual, dan penghapusan asumsi `spaces[0]` di seluruh alur People. **Custom bebas dan migrasi otomatis belum direkomendasikan.**
