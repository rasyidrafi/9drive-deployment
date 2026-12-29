# NEWRULE — Ono hanya mengelola kontrol dan metadata

**Ono mengatur akses dan pekerjaan. Worker tepercaya (soy-wb) mengolah file. S3 menyimpan dan mengirim isi file.** Aturan ini berlaku untuk semua fitur baru, jalur lama, pekerjaan latar belakang, dan kondisi gagal.

## Batas mutlak

- Isi file pengguna, baik asli maupun turunan, tidak boleh melewati Ono. Larangan berlaku untuk API, nginx, proses latar belakang, dan layanan lain di host tersebut.
- Ono tidak boleh mengunduh, mengunggah, memproksi, mem-buffer, menyimpan sementara, atau meng-cache isi file. Streaming, chunk, multipart, range, dan base64 dalam JSON bukan pengecualian.
- Ono tidak boleh menjalankan pemrosesan media, termasuk untuk file kecil. Tidak ada fallback lokal saat worker sibuk, offline, atau kehabisan ruang.
- Hapus jalur relay lama. Jangan pertahankan sebagai opsi konfigurasi, mode kompatibilitas, retry, atau jalur darurat.

## Yang tetap di Ono

| Tanggung jawab | Batas |
|---|---|
| Login, izin, kepemilikan, tautan publik, dan kedaluwarsa | Periksa hak akses sebelum menerbitkan setiap URL sementara. |
| Penandatanganan URL S3 | Kredensial permanen tetap di backend. Batasi operasi, objek, versi atau bagian, dan masa berlaku. Jangan catat URL bertanda tangan. |
| Koordinasi multipart | Inisiasi, daftar bagian, verifikasi pengakuan S3, lanjutkan, selesaikan, atau batalkan. Tidak menerima payload bagian. |
| Integritas dan deduplikasi | Bandingkan ukuran, versi, dan checksum tepercaya. Jangan menghitung hash dari isi file atau menganggap ETag multipart sebagai SHA-256. |
| Database, pencarian, kuota, dan manajemen file | Kelola metadata, reservasi, hasil AI, dan referensi objek. Gunakan HEAD, LIST terbatas, DELETE, atau penyalinan internal S3 tanpa membaca isi objek. |
| Antrean dan publikasi | Atur worker, lease, heartbeat, progres, dan notifikasi. Periksa kembali izin, lease, generasi sumber, dan bukti hasil sebelum memperbarui referensi. |

## Jalur data yang diizinkan

| Operasi | Jalur isi file |
|---|---|
| Upload biasa atau resumable | Browser → S3 |
| Download, preview, public share, playback, dan seeking | S3 → Browser |
| Verifikasi isi, ekstraksi metadata, dan analisis | S3 → Worker tepercaya; hanya hasil metadata dikirim ke Ono |
| Thumbnail, storyboard, HLS, compression, recovery, dan ZIP | S3 → Worker tepercaya → S3; browser mengambil hasil langsung dari S3 |
| Copy atau move | Salin internal S3 jika tersedia; jika tidak, gunakan worker berizin dengan URL bertanda tangan |

Worker melakukan hashing, decoding, encoding, validasi hasil, dan pembuatan turunan. Penyimpanan sementara hanya di worker dengan batas resource dan pembersihan. Worker AI hanya menerima preview terbatas sesuai izin dan persetujuan, bukan akses otomatis ke file asli.

## Jika transfer langsung tidak tersedia

- Gunakan presigned URL HTTPS langsung ke S3. Jika URL kedaluwarsa, periksa ulang izin sebelum menerbitkan pengganti. Jangan teruskan token aplikasi ke S3.
- Provider tanpa dukungan signed URL yang diperlukan tidak didukung. Jika penandatanganan, CORS, atau kemampuan S3 yang diperlukan gagal, tampilkan error yang jelas. Jangan alihkan byte melalui Ono.
- Jika worker tidak tersedia, tunda pekerjaan. Jangan menandai file rusak hanya karena kapasitas tidak tersedia.
- Jangan menganggap URL yang sudah diterbitkan otomatis batal saat izin dicabut. Gunakan masa berlaku singkat dan tolak penerbitan ulang setelah pencabutan.

## Kriteria penerimaan

Uji dengan file kecil dan besar, termasuk retry, resume, URL kedaluwarsa, worker offline, dan provider tanpa dukungan signed URL. Pastikan tidak ada isi file di request atau response Ono, tidak ada file media di disk Ono, dan tidak ada decoder atau encoder berjalan di Ono. Jumlah permintaan metadata boleh bertambah sesuai jumlah bagian; beban transfer dan pemrosesan isi file tidak boleh berpindah ke Ono.

## Definition of Done

### 1. Migrasi penuh tanpa relay atau kompatibilitas lama

- Semua jalur transfer file dan komputasi media sudah mengikuti batas di atas, termasuk browser, public share, seluruh worker, tugas latar belakang, dan konfigurasi deployment. Ono hanya menjalankan fungsi kontrol dan metadata yang diizinkan.
- Hapus implementasi lama beserta endpoint, klien, fallback, flag kompatibilitas, dan konfigurasi relay. Menonaktifkan jalur lama saja belum cukup. Provider yang tidak mendukung signed URL harus ditolak dengan error eksplisit.
- Buktikan lewat pengujian end-to-end bahwa pada jalur sukses, gagal, retry, dan resume tidak ada isi file atau komputasi media yang melewati Ono.

### 2. Pemulihan otomatis saat kompresi gambar dan video

- Pengguna cukup mengunggah gambar atau video lalu memilih kompresi. Tidak boleh ada langkah perbaikan, konversi, atau persetujuan manual. Pemulihan ini tidak berlaku untuk jenis file lain.
- Worker mengenali format dari isi file. Jika media rusak atau jalur kompresi biasa tidak bisa memprosesnya, worker otomatis mencoba semua jalur pemulihan dan normalisasi yang relevan, aman, dan sesuai batas sumber daya, lalu mencoba kompresi kembali dari hasil yang terverifikasi. Jangan langsung berhenti pada status unsupported atau skipped.
- Pertahankan file asli. Verifikasi hasil di worker sebelum publikasi. Jika hanya sebagian yang dapat dipulihkan, tandai dengan jelas sebagai parsial. Jika tidak ada hasil yang aman setelah seluruh upaya yang relevan, laporkan alasan yang spesifik dan jujur, bukan sukses palsu. Kekurangan kapasitas berarti pekerjaan ditunda, bukan file rusak.
- Buktikan alur upload → kompresi → pemulihan otomatis → verifikasi → hasil dengan fixture gambar dan video sehat, rusak yang dapat dipulihkan, serta kerusakan yang tidak dapat dipulihkan. Pastikan file asli tetap utuh dan seluruh pemrosesan terjadi di worker.
