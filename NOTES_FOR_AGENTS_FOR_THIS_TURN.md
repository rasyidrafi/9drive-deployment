# Tujuan aktif — thumbnail instan dan preview cepat setelah migrasi direct S3

**Rilis 30 Desember 2026 WIB.** Revisi aplikasi, paket kontrol Ono, frontend, keenam worker eksternal dan pin Colab adalah `3e11dd9c26700cfe7545b051f25574531de0b459`. Jangan mengulang rilis atau memulai backfill untuk verifikasi.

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
