Menurutku, arah terbaik untuk 9Drive adalah **worker-first architecture dengan backend sebagai orchestrator**, bukan sebagai tempat utama pemrosesan media.

Tujuannya supaya 9Drive bisa berjalan di VPS kecil, sementara pekerjaan berat bisa dilakukan di server lain, PC pribadi, atau mesin GPU tanpa perlu mengubah source code aplikasi.

## 1. Arsitektur yang aku rekomendasikan

```text
                     9Drive Backend
                  ┌──────────────────┐
                  │ Authentication   │
                  │ Job Scheduler    │
                  │ Worker Registry  │
                  │ Policy & Consent │
                  │ Result Validator │
                  └────────┬─────────┘
                           │
                  Unified Worker API
                           │
          ┌────────────────┼────────────────┐
          ▼                ▼                ▼
     Built-in          External         External
     Worker            CPU Worker       GPU Worker
     VPS               Home PC          GPU Server
          │                │                │
          └────────────────┼────────────────┘
                           ▼
                   Validated Results
```

**Built-in worker seharusnya hanyalah worker biasa yang kebetulan dijalankan bersama aplikasi.** Bukan implementasi khusus yang tertanam dalam backend.

Kalau seluruh built-in processing worker dimatikan, aplikasi harus tetap berfungsi menggunakan external workers yang tersedia.

---

## 2. Satukan worker infrastructure

Satu protokol native `/worker/v2` menyediakan discovery di `/tasks` dan empat namespace: `/media`, `/compression`, `/processing`, `/ai`. Tidak ada adapter, alias, atau header alternatif. Semua worker harus menggunakan protokol ini.

Semua jenis worker menggunakan mekanisme yang sama untuk:

- Registration dan authentication.
- Capability advertisement.
- Heartbeat.
- Job claiming.
- Lease renewal.
- Progress reporting.
- Cancellation.
- Result submission.
- Retry dan failure handling.
- Resource management.
- Metrics.

Namun, permission, akses input, dan validasi output tetap spesifik per task. Jangan sampai AI worker otomatis mendapatkan akses original file hanya karena menggunakan protocol yang sama dengan compression worker.

## 3. Jadikan worker benar-benar capability-based

Jangan hardcode kemampuan worker di backend berdasarkan asumsi mesin yang menjalankannya.

Worker seharusnya mengiklankan kemampuannya sendiri.

Contoh konfigurasi:

```json
{
  "name": "Home GPU Server",
  "capabilities": [
    {
      "task": "video.compress",
      "inputFormats": ["mp4", "mkv", "webm", "mov"],
      "outputFormats": ["webm"],
      "encoders": ["av1_nvenc", "libsvtav1"],
      "maxResolution": "4K",
      "concurrency": 2
    },
    {
      "task": "face.analysis",
      "model": "edgeface-s-gamma",
      "device": "cuda",
      "concurrency": 4
    }
  ]
}
```

Backend hanya mencocokkan kemampuan tersebut dengan kebutuhan job dan permission yang telah disetujui.

### Pembagian tanggung jawab

| Konfigurasi | Backend | Worker |
|---|:---:|:---:|
| Automatic compression threshold | ✅ | |
| Minimum savings 5% | ✅ | |
| Maximum FPS 30 | ✅ | |
| Maximum duration 3 jam | ✅ | |
| Allowed output formats | ✅ | |
| Encoder selection | | ✅ |
| Encoder preset | | ✅ |
| CRF dan quality | | ✅ |
| CPU thread allocation | | ✅ |
| GPU acceleration | | ✅ |
| Model implementation | | ✅ |
| Resource limits | | ✅ |
| Final validation | ✅ | |

Contohnya, SVT-AV1 preset 7 merupakan konfigurasi built-in compressor kita. External worker bebas menggunakan hardware encoder lain selama hasilnya memenuhi kontrak aplikasi.

---

## 4. Externalize pekerjaan yang masih internal

Ini target akhir yang aku rekomendasikan.

| Task | Built-in | External | Prioritas |
|---|:---:|:---:|---|
| Image thumbnail | ✅ | ✅ | Existing |
| Video thumbnail | ✅ | ✅ | Existing |
| Image compression | ✅ | ✅ | Improve |
| Video compression | ✅ | ✅ | Improve |
| Classification | ✅ | ✅ | Existing |
| OCR | ✅ | ✅ | Existing |
| Captioning | ✅ | ✅ | Existing |
| Object detection | ✅ | ✅ | Existing |
| Image embedding | ✅ | ✅ | Existing |
| Face analysis | ✅ | ✅ | Existing |
| Image rendition | ✅ | ✅ | High |
| Video rendition | ✅ | ✅ | High |
| Manual frame extraction | ✅ | ✅ | High |
| AI preview generation | ✅ | ✅ | High |
| People thumbnails | ✅ | ✅ | Medium |
| People grouping | ✅ | ✅ | Medium |

Total target: **16 externally executable task types.**

### Bagaimana dengan indexing?

Aku tidak menyarankan menjadikan indexing sebagai external worker umum.

| Processing | Rekomendasi |
|---|---|
| Generate image embedding | External allowed |
| Generate face embedding | External allowed |
| Vector indexing | Trusted internal worker |
| Qdrant synchronization | Trusted internal worker |
| Similarity retrieval | Trusted internal service |
| People grouping computation | Trusted external allowed |
| Final People merge | Backend |
| Database cleanup | Internal |

Indexing lebih banyak berhubungan dengan database consistency dan data lifecycle daripada komputasi berat.

Kalau memang membebani backend, pindahkan ke container terpisah, tetapi jangan memberikan akses database dan Qdrant kepada arbitrary external workers.

---

## 5. Pisahkan source code worker dari aplikasi

Struktur target yang aku rekomendasikan:

```text
9drive/
├── backend/
│   └── src/modules/
│       ├── workers/
│       │   ├── registry/
│       │   ├── scheduler/
│       │   ├── leases/
│       │   ├── capabilities/
│       │   └── permissions/
│       ├── compression/
│       ├── media/
│       └── ai/
│
├── workers/
│   ├── common/
│   ├── thumbnail/
│   ├── compression/
│   ├── rendition/
│   ├── preview/
│   ├── people/
│   └── ai/
│
├── contracts/
│   └── worker/
│       └── v2/
│
├── sdk/
│   ├── python/
│   └── typescript/
│
└── frontend/
```

Bukan berarti harus langsung memindahkan semuanya sekaligus.

Yang penting:

- Backend tidak mengimpor implementasi encoder worker.
- Worker tidak mengimpor Prisma atau business logic backend.
- Worker tidak membutuhkan database credentials.
- Worker tidak membutuhkan storage-provider credentials.
- Shared code berisi kontrak, tipe dan utilitas yang aman.
- Worker bisa dibangun dan dijalankan secara independen.

Idealnya external user cukup menjalankan:

```yaml
services:
  worker:
    image: 9drive-worker-compression:local
    environment:
      COMPRESSION_API_URL: https://drive.example.com/api/worker/v2/compression
      COMPRESSION_WORKER_TOKEN_FILE: /run/secrets/worker
      COMPRESSION_CONCURRENCY: 2
      COMPRESSION_VIDEO_ENABLED: "true"
      VIDEO_ENCODER: libsvtav1
      VIDEO_PRESET: 7
      VIDEO_CRF: 37
```

Lihat `9drive/workers/compose.example.yml` untuk konfigurasi lengkap termasuk mount secret.

---

## 6. Standardisasi routing untuk semua task

Thumbnail worker sudah punya fondasi yang bagus. Terapkan konsep yang sama ke semua task.

| Routing | Perilaku |
|---|---|
| Automatic | Pilih worker eligible berdasarkan kapasitas dan kemampuan |
| Prefer built-in | Prioritaskan built-in |
| Prefer external | Prioritaskan external |
| Built-in only | Jangan kirim ke external |
| External only | Tunggu sampai external tersedia |
| Specific worker | Hanya worker yang dipilih |

Bisa diatur per task, bukan hanya per kategori worker.

Contohnya:

| Task | Routing |
|---|---|
| Image thumbnail | Prefer built-in |
| Video thumbnail | Automatic |
| Image compression | Automatic |
| Video compression | Prefer external |
| Face analysis | Specific worker |
| OCR | Automatic |
| Video rendition | External only |

Dengan begitu, ketika PC rumah mati, VPS bisa mengambil pekerjaan yang memang diizinkan fallback.

Tetapi kalau user memilih external-only, backend tidak boleh diam-diam memprosesnya secara lokal.

---

## 7. Tambahkan resource-aware scheduling

Ini penting terutama untuk deployment kita.

Batas per container tetap berlaku. Aktifkan koordinasi antarproses dengan overlay anggaran host.

Misalnya ketika bersamaan berjalan:

- Video compression.
- Video rendition.
- Face analysis.
- Image embedding.
- Caption generation.
- People grouping.

Semuanya bisa berebut CPU dan RAM.

Aku rekomendasikan **shared resource budget per worker host**, dengan batas CPU, RAM, GPU memory, dan jumlah pekerjaan berat secara bersamaan. Worker tetap menjadi pihak yang menegakkan batas aktual.

Tambahkan juga prioritas:

| Priority | Job |
|---|---|
| Critical | Interactive playback |
| High | User-requested thumbnail dan manual processing |
| Normal | Upload processing |
| Low | Automatic compression dan AI analysis |
| Background | Backfill, indexing dan maintenance |

Gunakan mekanisme aging agar background jobs tidak terus-menerus tertunda.

---

## 8. Perbaiki progress dan observability

Semua worker sebaiknya memiliki format progress yang sama.

Contoh tampilan:

```text
Video compression                           68%

████████████████████░░░░░░░░░

Worker       Home GPU Server
Stage        Encoding
Encoder      SVT-AV1
Elapsed      1m 24s
Remaining    ~39s
Speed        2.4× realtime
Original     34.31 MB
```

Standardisasi status:

- Queued
- Waiting for worker
- Downloading
- Processing
- Uploading
- Validating
- Awaiting review
- Completed
- Skipped
- Failed
- Cancelled

Progress dan ETA hanya ditampilkan jika memang tersedia, bukan estimasi palsu.

Catat juga waktu secara terpisah:

- `createdAt`
- `queuedAt`
- `startedAt`
- `processingFinishedAt`
- `completedAt`

Supaya kejadian seperti video Clipchamp tadi tidak terulang, ketika job terlihat berjalan 35 menit padahal sebenarnya baru diproses beberapa menit.

---

## 9. Kurangi beban backend validation

Ini salah satu bottleneck terbesar yang aku temukan.

Saat ini backend melakukan validasi compression yang cukup berat, termasuk decoding dan perbandingan keseluruhan video.

Kalau kita punya lima external compression worker, mereka bisa selesai hampir bersamaan sementara backend hanya menerima satu validasi pada satu waktu.

Rekomendasiku:

```text
Compression Worker
        ↓
Temporary Output
        ↓
Validation Queue
        ↓
Trusted Validation Worker
        ↓
Backend Publication / Review
```

Keuntungannya:

- External worker tidak perlu menunggu HTTP request berjam-jam.
- Validasi dapat diantrekan tanpa membuang hasil encoding.
- Tidak perlu melakukan encoding ulang jika validasi sedang sibuk.
- Backend API tetap responsif.
- Validasi tetap independen dari worker yang menghasilkan file.

**Validation worker harus trusted dan terpisah dari arbitrary external workers.**

---

## 10. Roadmap implementasi

Aku tidak menyarankan melakukan big-bang rewrite. Fondasi yang sekarang masih bisa digunakan.

### Phase 1 — Stabilization

- [x] Selesaikan pemisahan compression encoder.
- [x] Terapkan SVT-AV1 preset 7 pada built-in compressor.
- [x] Perbaiki konflik Sharp decoder antara AI dan compression.
- [x] Perbaiki concurrent compression validation.
- [x] Buat validation queue.
- [x] Perbaiki timestamp, progress dan ETA.
- [x] Tambahkan regression test built-in dan external.

### Phase 2 — Unified worker foundation

Status implementasi: `/worker/v2/tasks` menyediakan discovery untuk 16 task saat AI aktif (7 saat AI nonaktif). `GET /me/workers?activity=recent` menggabungkan inventaris dan aktivitas pemilik. `/system/workers` tetap khusus admin. Empat namespace menyediakan `/claim`, header `X-Worker-Lease` dan renewal dengan progress/ETA. Envelope heartbeat v2, bukti lease, progress, cancel dan retry dipakai bersama. Registrasi, autentikasi, batas retry, kapabilitas dan validasi tetap spesifik per keluarga agar kredensial tidak dapat dipakai lintas jenis akses.

- [x] Shared worker registry dan aktivitas lintas antrean.
- [x] Capability-based scheduling (grant, task, kapasitas, format/model sesuai kontrak keluarga).
- [x] Configurable routing per task, termasuk specific worker.
- [x] Configurable concurrency (processing 1–8, compression 1–4; media dan AI mengikuti batas masing-masing).
- [x] Standardized heartbeat dan lease — envelope `protocolVersion: 2`, `capabilities`, `leaseToken`, `X-Worker-Lease`.
- [x] Standardized progress, cancellation dan retry — `/renew`, `/cancel`, `/retry` untuk attempt aktif; keputusan akhir tetap di backend.
- [x] Protokol native v2 saja, tanpa compatibility layer.

### Phase 3 — External processing

- [x] Image rendition.
- [x] Video rendition.
- [x] Manual frame extraction.
- [x] AI preview generation.
- [x] People thumbnails.
- [x] People grouping computation (proposal penggabungan; pemeriksaan, pencocokan akhir dan perubahan album tetap di backend).

### Phase 4 — Infrastructure isolation

- [x] Dedicated vector indexing service (`9drive/compose.indexing.yml`).
- [x] Dedicated validation service (`9drive/compose.validation.yml`).
- [x] Shared resource budgeting untuk runner Node dan Python yang berpartisipasi (`9drive/compose.budget.yml`, `9drive/workers/compose.budget.yml`). SDK mandiri mengatur batas host sendiri.
- [x] Independent Docker image targets untuk thumbnail, compression dan processing (`9drive/workers/Dockerfile`).
- [x] External worker installation documentation dan SDK (`9drive/workers/README.md`, `9drive/sdk/{python,typescript}`).

`9drive/compose.external.yml` menonaktifkan worker bawaan. Rendering selalu melalui antrean. Koordinator rendition tepercaya tetap dibutuhkan untuk staging dan publikasi. Kebijakan built-in-only tidak otomatis memberi izin akses ke pekerja eksternal.

### Phase 5 — Worker management UI

- [x] Unified worker dashboard (Workers → All).
- [x] Per-task routing pada panel masing-masing keluarga.
- [x] Worker capabilities.
- [x] Live progress dan ETA jika tersedia.
- [x] Performance statistics dari sampel hasil terbaru.
- [x] Resource utilization untuk setiap keluarga worker yang melaporkan data.
- [x] Failure diagnostics tanpa hasil AI, data mentah, atau kredensial.

Verifikasi: migrasi dan integrasi MySQL 8.4 lokal sekali pakai, termasuk keenam mesin melalui HTTP; build core, AI, frontend dan kompilasi graph worker; tes SDK Python/TypeScript; validasi konfigurasi Compose. Chrome lokal menguji registrasi pemilik/admin dan persistensi routing. Ketiga entry point Node lulus smoke test lokal. CI menguji build dan eksekusi image terisolasi; hasil CI, matriks deployment penuh dan provider live belum diverifikasi di sini.

---

## Kesimpulanku

Ada tiga prinsip yang menurutku harus menjadi aturan arsitektur permanen 9Drive:

1. **Backend menentukan apa yang harus dikerjakan dan apakah hasilnya dapat diterima.**
2. **Worker menentukan bagaimana pekerjaan tersebut dilakukan.**
3. **Built-in worker adalah implementasi referensi, bukan dependency wajib aplikasi.**

Dengan desain ini, nantinya 9Drive bisa dijalankan dalam beberapa skenario tanpa perubahan source code:

- VPS kecil dengan seluruh processing dilakukan external.
- Single server dengan semua built-in worker.
- Hybrid VPS dan home PC.
- Dedicated GPU server.
- Multiple external workers dengan kemampuan berbeda.

**Aku paling merekomendasikan mulai dari Phase 1 dan Phase 2 terlebih dahulu**, sebelum menambahkan task baru. Kalau langsung externalize semua fitur menggunakan tiga arsitektur worker yang berbeda seperti sekarang, kita justru akan memperbesar technical debt.
