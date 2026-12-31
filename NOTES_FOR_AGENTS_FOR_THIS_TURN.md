# Tujuan aktif — thumbnail instan dan preview cepat setelah migrasi direct S3

**Rilis 30 Desember 2026 WIB.** Revisi aplikasi, paket kontrol Ono, frontend, keenam worker eksternal dan pin Colab adalah `17b3387725fbf843b6523e6df1cf840209b75520`. Jangan mengulang rilis atau memulai backfill untuk verifikasi.

## Replika thumbnail privat

Ono menyajikan salinan WebP privat yang sudah selesai dan terverifikasi. Baca dan tulis diaktifkan untuk Gallery dan People dengan batas masing-masing 384 MiB dan 128 MiB. Sisakan ruang bebas minimal 2 GiB. Worker menyalin hasil publikasi baru dan thumbnail yang diminta. Backfill massal tetap nonaktif. Objek S3 dan bukti publikasi di MySQL tetap menjadi acuan. Lihat [desain dan batasnya](9drive/docs/storage/thumbnail-replicas.md).

Worker membaca objek dengan versi atau `If-Match` bertanda tangan. Jika penyimpanan mengembalikan ETag berupa dua tanda kutip kosong pada pembacaan bersyarat, waktu modifikasi harus sama persis dengan bukti terverifikasi. Ukuran dan SHA-256 selalu diperiksa. ETag berbeda ditolak.

## Riwayat optimasi direct S3

Catatan dan hasil pengukuran berikut berasal dari rilis `e335b7bb` sebelum aktivasi replika privat. Angka tersebut tidak mengukur performa rilis baru.

## Titik awal

- Sebelum optimasi, submodule `9drive/` menunjuk `7a98dfdf` dan deployment `bc0639e`. Versi sebelum migrasi direct S3 adalah `0583597f`.
- Sebelumnya thumbnail siap meminta satu HEAD S3 lalu redirect dan GET. People meminta dua HEAD. Scheduler browser membatasi tiga permintaan dan cache RAM hilang saat refresh. Viewer menunggu pemeriksaan file asli, bahkan saat ada gambar di cache. Jalur viewer melewati preview ringan untuk semua presentasi termasuk NORMAL. Playlist, inisialisasi dan segmen HLS masing-masing memicu HEAD.
- Pengukuran lokal dengan S3 tiruan mengonfirmasi jumlah permintaan. Median redirect Ono 1,69 detik di sampel sebelumnya mencakup rute lain, sehingga tidak boleh dilaporkan sebagai waktu khusus thumbnail. Satu tes lama di `frontend/tests/media-viewer-consumer.test.mjs` mengharapkan mediaKey tanpa versi recovery. Tes tersebut sudah diperbarui dan pemisahan versi recovery dipertahankan.
- Lihat bagian progres di bawah untuk membedakan implementasi lokal, verifikasi dan rilis.

## Batas arsitektur yang tetap berlaku

- Pada rilis yang dicatat di sini, Ono menangani login, kepemilikan, izin, metadata, database, kuota, koordinasi multipart, antrean, bukti hasil dan penandatanganan URL tanpa menyimpan atau meneruskan byte media. Kode berikutnya mendukung replika thumbnail WebP selesai yang diverifikasi, terbatas dan hanya jika diaktifkan. Jangan simpan atau teruskan file asli, poster mandiri atau turunan lainnya. Jangan jalankan decoder atau encoder di Ono.
- Browser dan worker tepercaya mentransfer byte langsung melalui URL HTTPS S3 bertanda tangan. Salinan thumbnail WebP terverifikasi dapat melalui ingress privat bila fitur baru diaktifkan. Pertahankan penolakan provider yang tidak mendukung jalur langsung. Media asli, PDF, video, segmen, share, ZIP, upload, download, kompresi, verifikasi dan recovery tetap memakai jalur langsung. Worker eksternal mengerjakan pemrosesan berat. Pertahankan pemulihan otomatis saat kompresi dan keutuhan file asli.
- Validasi izin, sesi, pemilik, versi sumber dan presentasi sebelum cache dipakai atau URL diterbitkan. Periksa persetujuan People, pembatasan media dan pencabutan share. Jangan simpan URL bertanda tangan, token atau kredensial di cache atau log. Jangan menonaktifkan pemeriksaan integritas untuk mengejar kecepatan.
- **Jangan menunggu backfill, memantau antrean atau melakukan polling pekerjaan produksi.** Buktikan satu hasil yang berfungsi untuk tiap alur terkait dengan fixture lokal, lalu lanjut. Biarkan worker dan pekerjaan sisanya berjalan di latar belakang. Jangan memicu backfill manual untuk membuktikan perubahan.

## Urutan implementasi

1. **Identitas dan cache browser.** Satukan versi thumbnail Drive grid/list, pencarian, Gallery, sampul album, filmstrip, sampul manual dan hasil recovery. Bedakan sumber, override, publikasi ulang, NORMAL, REPAIRED dan PARTIAL. Gunakan RAM terbatas untuk gambar aktif dan IndexedDB terbatas untuk WebP pribadi yang diizinkan, dengan penggusuran entri paling lama tidak dipakai. Anggaran awal yang diusulkan 64 MiB RAM dan 256 MiB persisten, sesuaikan dengan perangkat. Tangani kuota penuh, IndexedDB tidak tersedia, cache korup dan balapan antar-tab. Hapus atau invalidasi saat logout, ganti akun, izin berubah, file dihapus atau revisi berubah.
2. **Izin dan URL secara batch.** Otorisasi versi terbaru secara berkelompok untuk item yang terlihat. Cache valid setelah refresh harus memerlukan nol permintaan gambar ke S3. Untuk item yang belum ada, terbitkan URL berumur pendek, prioritaskan viewport, gabungkan permintaan identik, lakukan prefetch terbatas dan naikkan paralelisme secara adaptif berdasarkan pengukuran. Jangan menunggu satu objek lambat untuk menampilkan seluruh layar. Pertahankan status pending, retry, pembatalan dan penanganan URL kedaluwarsa.
3. **Kurangi pemeriksaan berulang.** Gunakan bukti publikasi terverifikasi saat GET dapat dikunci ke versi yang tepat. Pertahankan verifikasi bila identitas lemah, versi berubah atau objek hilang. Hilangkan HEAD ganda pada People dan tinjau duplikasi serupa pada frame AI dalam permintaan yang sama. Cache wajah hanya di RAM sesi dengan akses yang masih valid. Share publik tetap divalidasi setiap permintaan tanpa cache persisten.
4. **Viewer dan poster.** Gunakan thumbnail berizin yang sesuai sesegera mungkin. Gabungkan atau paralelkan pemeriksaan ketersediaan, hak akses dan recovery. Tampilkan thumbnail NORMAL dan thumbnail perbaikan yang tepat tanpa menampilkan sumber terbatas. Cache poster kecil di browser, batasi preview sedang dan storyboard selama pemakaian. Pertahankan navigasi, zoom, editor, pembatalan dan penanganan file hilang.
5. **Video dan kuota.** Gunakan metadata terstruktur dari worker untuk indeks HLS, kualitas, durasi dan koordinat storyboard. Kurangi permintaan awal dan terbitkan URL segmen terdekat saja, dengan izin dan kedaluwarsa tetap diperiksa. Byte video tetap langsung dari S3. Segarkan kuota sebelum kedaluwarsa di latar belakang, pertahankan reservasi dan pemeriksaan bila data tidak valid. Hindari pemindaian bucket berulang di jalur interaksi pengguna.

## Kriteria selesai dan verifikasi

- Bandingkan pembukaan pertama, kunjungan ulang, scroll, perpindahan halaman dan hard refresh dengan fixture yang sama. Ukur waktu baris pertama, layar terisi, jumlah HEAD, GET, batch izin dan hit cache. Target utama adalah **nol GET gambar dan nol HEAD S3 untuk thumbnail yang valid di cache setelah otorisasi ulang**. Jangan menjanjikan waktu jaringan untuk perangkat yang belum pernah membuka gambar.
- Uji login, perubahan akun dan sesi, logout lintas tab, penghapusan, perubahan sampul dan recovery, pencabutan izin, share, People, storage lambat atau gagal, versi tidak cocok, fallback cache lokal, viewer dan playback termasuk seek. Gunakan browser sungguhan dan layanan lokal terisolasi untuk E2E. Laporkan pengukuran, hasil tes dan keterbatasan dengan jujur.
- Baca `AGENTS.md` di kedua repo. Kerja solo, satu pemeriksaan pada satu waktu dari service terkait melalui `../scripts/safe-check.sh`. Gunakan tes bernama yang relevan, lint, typecheck, build dan React Doctor lokal setelah perubahan React. Jangan menjalankan suite penuh, Docker, deployment atau provider produksi untuk validasi.
- Periksa kedua status Git. Jangan mengubah pekerjaan pengguna yang tidak terkait. Jika merilis, publikasikan commit aplikasi lebih dulu lalu perbarui pointer deployment. Pisahkan operasi rilis dari validasi. Jangan jadikan penyelesaian backfill sebagai syarat rilis.
- Beri pembaruan singkat dalam bahasa Indonesia. Jaga fokus pada tujuan ini, tanpa menambah putaran review agen.

## Progres rilis `e335b7bb`

- [x] Audit jalur sebelum dan sesudah migrasi serta pengukuran lokal awal.
- [x] Identitas thumbnail dan izin batch `/files/batch/thumbnails` (maksimum 40). Cache RAM 64 MiB atau 24 MiB, IndexedDB 256 MiB atau 64 MiB. Cek ulang revisi dan SHA-256. Benchmark Chromium desktop awal menunjukkan satu batch dan nol transfer gambar setelah hard refresh.
- [x] GET terkunci ke versi atau If-Match untuk publikasi terverifikasi. People dan frame AI menghindari HEAD ganda dengan pemeriksaan izin, persetujuan, sumber dan lease tetap aktif. Tes AI 24 lulus.
- [x] Viewer memulai recovery, thumbnail dan availability secara paralel. Poster pribadi hingga 2 MiB menggunakan IndexedDB dengan izin segar dan SHA-256. Sprite storyboard hanya di RAM pemutar. 79 tes frontend manifest, video dan viewer lulus.
- [x] Worker mengirim indeks HLS dan grid storyboard yang dibatasi. Browser menyusun playlist, meminta init dan hingga tiga segmen dengan URL terikat versi atau If-Match. Share publik tetap dicek per permintaan. Tes video, pemeriksaan izin dan penolakan sesi yang dicabut lulus.
- [x] Antrean pemeliharaan menjadwalkan dua akun S3 aktif berkuota per siklus mulai satu menit sebelum kedaluwarsa. Upload bersamaan bergabung ke pemindaian tunggal. Snapshot usang setelah kegagalan ditolak. 29 tes kuota dan multipart lulus.
- [x] E2E lokal dengan MySQL sementara, HTTPS S3 tiruan, worker terpisah dan Chromium. Upload, kompresi, pemulihan, share dan pencabutan, range, ZIP, Gallery, album bernomor dan perubahan poster lulus. Setelah otorisasi ulang, tiga sampel gambar dan video asli atau hasil pemulihan membutuhkan **nol GET dan HEAD thumbnail** saat refresh. HLS diputar dan seek tanpa GET playlist, VTT atau HEAD segmen. Poster dipakai lagi tanpa GET.
- [x] Uji IndexedDB di Chromium mencakup penolakan, perubahan revisi, respons izin terlambat setelah publikasi atau pencabutan, korupsi, kedaluwarsa, kuota penuh, penggusuran LRU, logout lintas tab dan ganti akun. Uji penghapusan permanen artefak lulus di MySQL sementara. Perbaikan nama kolom SHA-256 di SQL Gallery dan album telah dibuktikan lewat API paket lokal.
- [x] Akses preview PDF dan Office serta metadata panel detail berjalan paralel dengan pemeriksaan file. Tampilan tetap menunggu akses berhasil. Retry dan pergantian sesi membuat permintaan baru. Tes browser file, dokumen, ketersediaan dan People lulus.
- [x] Pemeriksaan terfokus untuk fitur yang berubah, typecheck tes backend, lint kedua layanan termasuk DOM, React Doctor, build core dan AI lulus. Tersisa 12 peringatan lint backend, 16 frontend, enam temuan React Doctor pada baris lama, serta peringatan build ukuran chunk dan data browser. Tidak menjalankan seluruh suite atau validasi terhadap provider nyata.
- [x] Rilis aplikasi dipublikasikan lebih dulu. Paket native dari ekspor bersih dan worker dari revisi yang sama lulus dua E2E lokal. Multipart 18.443.536 byte menggunakan dua PUT. Sumber bertanggal dan provider tanpa balasan checksum diverifikasi ulang di worker. Tidak ada decoder, FFmpeg, Sharp atau kompresor di paket kontrol.
- [x] Backup terlindungi mencakup 54 tabel metadata, konfigurasi dan lokasi rilis sebelumnya. Tidak ada perubahan skema. Keempat layanan Ono dan enam worker soy-wb aktif pada revisi yang benar tanpa restart saat pemeriksaan. API, index lokal dan HTTPS, sertifikat tunnel recovery dan heartbeat sesuai izin sudah diperiksa. Worker melanjutkan tugas di latar belakang.

## Pengukuran paket `e335b7bb`

Median tiga percobaan per versi dan perangkat di Chromium, dengan 240 item dan latensi gambar tiruan 75 ms. Hasil berikut menggambarkan fixture lokal. Performa jaringan produksi bergantung pada perangkat, latensi Ono, CORS dan S3.

| Ukuran | Desktop sebelum → rilis | Mobile sebelum → rilis |
| --- | --- | --- |
| Baris pertama saat buka pertama | 655 → 610 ms | 555 → 583 ms |
| Layar terisi saat buka pertama | 972 → 693 ms | 721 → 583 ms |
| Refresh penuh | 866 → 451 ms | 623 → 423 ms |
| GET gambar saat refresh | 20 → 0 | 10 → 0 |
| Pemasangan ulang dari RAM | 43 → 62 ms | 35 → 45 ms |
| Kembali setelah scroll | 46 → 42 ms | 43 → 46 ms |
| Halaman berikutnya | 554 → 274 ms | 308 → 170 ms |

Refresh cache valid tetap melakukan satu batch izin. Otorisasi ulang menambah waktu pemasangan ulang dari RAM. Baris pertama mobile saat pembukaan awal juga sedikit lebih lambat. Uji E2E HTTPS memeriksa nol HEAD dan GET thumbnail pada refresh, terpisah dari benchmark latensi sintetis.

Untuk mengulang, dari `9drive/frontend` gunakan `../scripts/safe-check.sh bun ../e2e/thumbnail-bench.mjs --playwright ../backend/node_modules/playwright-core --chrome <chromium> --dist <frontend-rilis> --items 240 --remounts 1 --load-more-pages 1 --thumb-latency-ms 75 --out <laporan.json>`. Tambahkan `--check-storage` untuk pengujian integritas dan isolasi penyimpanan lokal.

## Daftar total bug & temuan — hasil audit gabungan ETag (31 Des 2026)

Definisi grouping: **DALAM** = bug di repo 9Drive atau bug luar yang bisa difix/dimigasi selesai dari repo 9Drive. **LUAR** = hanya bisa beres di luar repo 9Drive. "Source code" di sini artinya repo 9Drive. Daftar ini adalah hasil gabungan dua audit independen (audit sesi ini dengan probe langsung + cek DB, dan audit statis reviewer kedua di `alternate-findings.txt`), sudah difilter: yang terbukti probe/DB tetap masuk, yang gugur ditandai di akhir section.

Konteks hitungan: failed job setelah dedupe (367 baris duplikat attempt lama dihapus dari 714) tersisa **347** (341 `processing_jobs` + 6 `ai_jobs`): 221 `ai.preview` sampling, 120 input (`ai.preview` 72, `people.thumbnail` 36, `video.frame` 12), 6 `face.analysis` API 500. Tidak ada failed baru sejak 30 Des 13:40 UTC. File corrupt = 0 baris (semua file teridentifikasi valid dan `face.analysis`-nya completed). Yang dikonsumsi 9Drive via URL publik sekarang selalu ETag kuat sintetis di HEAD/GET; pengecualian yang masih berperilaku lama: respons PUT tidak ber-ETag, dan conditional DELETE diteruskan ke upstream yang ETag-nya `""`.

### DALAM SOURCE CODE — masih HOLD

1. **Sampling helper terlalu strict** (`media-frames/video-reader.ts` `validateSession`/`spawnVideo`): helper exit non-zero langsung menggagalkan job walau frame sudah terkumpul; stderr helper dibuang (`stdio: ignore`). Dampak langsung: 221 `ai.preview`.
2. **Jalur input terlalu keras**: Ono hard-502 saat storage validator berubah tanpa re-pin ketika digest konten sama (`media/input.ts` `inspectMediaSource`); worker langsung membakar attempt pada kegagalan fetch input pertama tanpa retry di dalam lease (`processing-worker` `downloadInput`/`readRange`); ticket strong untuk input stream kompresi tidak membawa digest sehingga identitasnya hanya bertumpu pada ETag sintetis (`s3/source-condition.ts` `sourceCondition`, `compressor/client-direct.ts`). Dampak langsung: 120 baris. Robustness menunggu fix di sini; mitigasi retry/classification ada pada nomor 3.
3. **Latency decrypt Filen tidak ditoleransi**: akar latency di luar (Filen E2E decrypt, inherent, bukan bug), fix/mitigasi di repo 9Drive — retry fetch input dengan backoff, classification `INPUT_UNAVAILABLE` sebagai defer/retry (bukan gagal terminal), toleransi timeout/helper saat range read lambat. Tumpang-tindih dengan nomor 1–2, bukan tambahan baris.
4. **Ono `/claim` + `/heartbeat` 500 dan Prisma query-engine panic pada release 29 Des** (claim transaction `workers/processing.routes.ts`): dampak langsung 6 `face.analysis`; sebagian `ai.preview` jam 07:00 di window yang sama sudah terhitung pada nomor 2. Perlu reproduksi; release sekarang belum terbukti kena.
5. **Worker stop tanpa graceful drain**: lease hilang senyap dan attempt terbakar saat restart (SIGTERM handling runner worker). Tumpang-tindih dengan window restart pada nomor 2 dan 4. Sisi proseduralnya di luar sudah beres (LUAR nomor 17); sisa teknisnya di sini.
6. **Error masking / observability buruk**: error mentah hanya tercatat sebagai `EXECUTION_FAILED` code-only tanpa pesan/stack (`processing-worker/runner.ts` `logWorkerFailure`); Ono hanya mencatat status HTTP (`http_server_error`); stderr helper dibuang. Tidak menambah baris failed, tetapi membuat 386 attempt 30 Des pagi tidak terdiagnosis dari log.
7. **Identitas job hilang saat gagal**: params dibersihkan dan `sourceFileId` mayoritas null (lifecycle `processing_jobs`); 597/636 `ai.preview` lama tidak bisa didedupe/ditelusur per file dari DB.
8. **REGRESSION dari ETag sintetis — generasi dated pre-proxy ditolak**: `sameReadGeneration` cabang dated (`s3/source-condition.ts`) mensyaratkan ETag teramati ikut `""`, padahal observasi sekarang selalu sintetis kuat, sehingga artefak terverifikasi lama ber-`verified_etag='""'` dinyatakan stale oleh `requireArtifactGeneration`/`sameGeneration` (`s3/private-artifacts.ts`, `s3/direct-artifact.ts`, `archive/expiry.ts`). Terbukti di DB: 62 artefak pre-proxy berformat itu (dari 10.212 total), 0 di antaranya sedang pending deletion. Jalur baca self-heal lewat fallback delivery + re-verify; jalur delete bisa macet bila salah satunya pending deletion sebelum re-verify. Fix DALAM: terima observasi strong pada cabang dated hanya dengan fencing ukuran/versi dan verifikasi digest, bukan tanggal saja — `sameValidatorGeneration` adalah pola yang sudah ada. Status: regression nyata, belum dikerjakan.
9. **REGRESSION transisi switch proxy — acknowledgment/pin dated in-flight ditolak**: `inspectUpload` (`s3/direct-artifact.ts`) menolak acknowledgment `verifiedLastModified` bila generasi teramati bukan `""`, dan `verifyMediaSource`/`pinSource` (`media/input.ts`) mensyaratkan kesamaan string persis antara pin tersimpan dan hasil inspect; keduanya berubah makna saat endpoint beralih dari `""` ke sintetis. Hanya berlaku untuk ticket/lease yang melintasi momen switch (~31 Des 02:17 UTC); tidak ada incidence yang terverifikasi dan window-nya sudah tertutup, tetapi kode yang sama akan menolak lagi pada perubahan perilaku endpoint berikutnya.
10. **Semantik ETag kuat sekarang membuktikan ukuran+modtime, bukan isi**: semua jalur yang mempercayai equality ETag tanpa digest/checksum (mis. `sameGeneration` saat `ChecksumSHA256` absen — gateway memang tidak memberikannya) kini hanya membuktikan ukuran dan waktu modifikasi sama. Jalur worker readback tetap aman karena selalu verifikasi SHA-256 + length. Risiko teoretis: rewrite seukuran dalam detik modtime yang sama lolos; key 9Drive umumnya unik per versi sehingga risiko rendah, tetapi jangan perlakukan label strong/`etagMode` sebagai bukti hash konten.

### DALAM SOURCE CODE — sudah FIXED

11. **TTL signed URL preview inline 60 detik** tidak selaras token preview 600 detik → loop renew ~64 detik saat playback (`files/signed-file.ts`). Fixed, sudah deploy (inline 600 detik, attachment tetap 60 detik).
12. **Pin `If-Match` basi vs ETag gateway `""`** → replica copy ditolak 412 (`s3/browser-artifacts.ts` HEAD-rebind + `thumbnail-replicas/worker-client.ts` exact-modified). Fixed, sudah deploy 31 Des. Rebind ini tetap relevan untuk drift modtime sintetis.
13. **`ResponseContentType` octet-stream untuk key tanpa ekstensi** pada signed read (`s3/browser-artifacts.ts`). Fixed, sudah deploy 31 Des (selalu kirim `ResponseContentType` dari receipt).

### LUAR SOURCE CODE — masih open

14. **REGRESSION dari ETag sintetis — conditional DELETE selalu 412**: HEAD kini selalu kuat sintetis sehingga jalur delete memilih cabang `IfMatch` (`s3/private-artifacts.ts` `deleteArtifactObject`, `archive/expiry.ts`, `compression/s3.ts` `remove`), tetapi proxy meneruskan DELETE apa adanya dan upstream membandingkannya dengan `""`. Terbukti dengan probe langsung: DELETE + `If-Match` sintetis yang benar dibalas 412 dan objek tidak terhapus; DELETE tanpa syarat bekerja. Dampak hari ini nol baris macet (0 artefak pending deletion, `archive_jobs` kosong), tetapi siklus deletion berikutnya akan loop deferred. Fix benarnya di luar: conditional delete atomik di proxy/upstream (preflight HEAD lalu DELETE di proxy bersifat non-atomik dan hanya mitigasi, jangan dianggap setara); interim DALAM adalah tetap fail-closed jangan downgrade ke unconditional delete.
15. **Direct playback kini aktif secara diam-diam**: gate fail-closed ETag kosong (`renditions/direct.ts`, commit `3fe6d786`) tidak pernah terpicu lagi via publik sehingga file Filen yang dulu ditolak kini lolos ke direct signed GET tanpa `If-Match`. Bukan kegagalan terbukti — Range 206 benar dan ETag sintetis stabil lintas range — tetapi pantau error playback; gate ini bukan verifikasi integritas konten.

Catatan (bukan bug): bentuk ideal ETag native blake3 tertutup upstream — filen-cli terbaru 0.3.1 tidak mengizinkan `--etag-hash`, rclone terbaru sudah v1.76.1 yang terpasang (dicek ulang 31 Des 2026), dan standalone `rclone serve s3 --etag-hash blake3` terbukti regresi (Range dibalas 200, If-Match diabaikan). ETag sintetis proxy sudah bekerja; observasi pasca-proxy 31 Des 02:00–02:36 UTC tercatat 0 error input di Ono (window pendek, pantau terus).

### LUAR SOURCE CODE — sudah FIXED

16. **Perubahan gateway di bull** (`compose.yaml`, `caddy/Caddyfile`, `etag-proxy/proxy.py`) sudah di-commit sebagai `1f7050f` di repo filen-server (belum di-push); binary rclone 81MB dan file backup tetap lokal ter-ignore, secret scan pada staged diff bersih.
17. **Range dibalas 200, bukan 206** oleh rclone 1.74.4 bawaan filen-cli (bug library gofakes3) → fixed di bull dengan bind-mount rclone 1.76.1 lewat `--rclone-binary` (sesi `01a2c9a1`), terverifikasi masih benar.
18. **ETag gateway selalu `""`** → fixed di bull dengan `etag-proxy` di depan filen-cli serve: ETag sintetis stabil dari ukuran + Last-Modified, conditional `If-Match`/`If-None-Match` dievaluasi di proxy, Caddy tidak lagi strip ETag. Terverifikasi sampai URL publik (HEAD stabil, conditional benar, Range 206 identik byte, PUT/GET/DELETE round-trip OK).
19. **Deploy/restart tanpa drain** → fixed secara prosedural di luar dengan `ops/release/check-drain.sh` dan aturan deploy-lock + drain-gate di `current_deployment.md`. Sisa teknis graceful-drain ada pada nomor 5 di atas.

### Hasil filter dua audit

- **Terbukti (probe/DB)**: regresi DELETE 412 (probe langsung), 62 artefak dated pre-proxy + 0 pending deletion (DB), `etag_mode` tersimpan masih `auto`/probe_at NULL (DB), PUT tanpa ETag (probe), tidak ada failed baru sejak 30 Des 13:40 UTC (DB).
- **Gugur / terkoreksi**: cabang "DELETE diabaikan upstream lalu terhapus tanpa pengaman" gugur — upstream menegakkan conditional (412 terbukti); klaim probe ETag yang sudah tersimpan `strong` gugur — mekanisme probe benar tetapi DB masih `auto`/NULL dan mode itu advisory tanpa consumer gating; latency sebagai bug gugur — latency decrypt inherent, mitigasinya masuk nomor 3; ETag native blake3 sebagai bug gugur — keterbatasan upstream (catatan di atas), bukan bug sistem.
- **Belum terverifikasi (dipertahankan sebagai observasi)**: enforcement `If-Unmodified-Since` dan `If-None-Match '*'` pada write/completion di upstream (passthrough, tidak pernah diprobe); incidence nyata temuan transisi nomor 9; perilaku fallback browser saat grant `If-Match` basi terkena drift (jalur worker terbukti tertangani rebind, jalur browser belum ditelusur tuntas).
