# 9Drive People — keputusan algoritma dan rencana implementasi

**Status: spesifikasi implementasi dipilih; bukan perubahan produksi.** Basis aplikasi: `eef63b256cdcd77e4b477ade0ab274df4338be49`. Benchmark offline di soy-wb, tanpa data pengguna, koneksi provider, ataupun operasi di Ono. [Kode eksperimen](docs/people-benchmark/) · [Hasil agregat](docs/people-benchmark/results/).

## Keputusan singkat

**Simpan keputusan pengguna langsung, tetapi jangan langsung menjadikannya contoh untuk mengenali orang lain.** Pertahankan YuNet, EdgeFace-S GAMMA v2, embedding yang sudah ada, MySQL, dan Qdrant. Ganti jalur edit yang membaca seluruh profil dengan transaksi terbatas. Untuk identitas yang sudah dikenal, pakai aturan yang sama di semua ukuran koleksi: dua sumber independen, pencarian eksak pada galeri referensi kecil, dan pemeriksaan sebelum menerima referensi baru. Gunakan pengelompokan hierarkis hanya untuk menemukan kelompok yang belum dikenal.

Jika pengguna salah memindahkan wajah X ke Andi, X tetap terlihat di Andi. Sebelum X boleh membantu mengenali wajah Y, uji X terhadap referensi **sebelum** X masuk, tanpa menghitung X atau duplikatnya. Jika tidak cocok, X hanya anggota album. Saat X dipindah lagi, cabut bukti lama dan periksa ulang keputusan otomatis yang mungkin berubah. Jangan melatih ulang model, mendekode ulang media, memindahkan konfirmasi manual lain, atau memaksa pengguna menunggu pekerjaan tersebut.

**Bukti utama:** pada 480 percobaan salah assign yang sengaja sulit, aturan lama V3 menyebabkan 80 salah penempatan tambahan. Kandidat tanpa pemeriksaan awal masih menyebabkan 11 dan gagal target. Dengan pemeriksaan awal, tersisa 1 pada replay yang sama. Dalam eksperimen terpisah dengan 1.000 perubahan referensi, pemilihan ulang lokal dan penilaian seluruh galeri menghasilkan keputusan identik pada 5.170.000 perbandingan. Ini bukti untuk skenario yang diuji, bukan jaminan tidak pernah salah.

## 1. Apa yang diukur

| Sumber publik | Gambar masuk | Ada deteksi valid | Lebih dari satu deteksi | Kegunaan |
|---|---:|---:|---:|---|
| [LFW asli, bukan funneled](https://scikit-learn.org/stable/modules/generated/sklearn.datasets.fetch_lfw_people.html) | 13.233 | 13.210 | 2.020 | pemilihan parameter dan uji pada identitas terpisah |
| [AT&T Laboratories Cambridge / ORL](https://www.cl.cam.ac.uk/research/dtg/attarchive/facedatabase.html) | 400 | 400 | 0 | kontrol eksternal, 40 orang, kondisi lebih teratur |
| [CFP, Sengupta dkk.](http://www.cfpw.io/) | 7.000 | 6.064 | 23 | 500 orang, tampak depan versus samping |
| **Total** | **20.633** | **19.674** | **2.043** | **959 tanpa deteksi** |

Semua gambar diproses dengan [FacePipeline aplikasi](9drive/worker/examples/real_models/face_pipeline.py), CPU dan model lokal terverifikasi. Ini bukan simulasi vektor acak. Jika ada beberapa wajah, pilih pusat kotak paling dekat pusat foto, tanpa melihat label. AT&T ditingkatkan 2× dan diberi tepi hitam 32 px. Gunakan RGB langsung; tidak ada encode preview produksi, tracking video, atau panggilan cloud. Simpan sementara vektor unit 512D float32 dan kualitas `sqrt(min(signal) × mean(signal))`. Satu berkas uji dianggap satu sumber; corpus tidak menyediakan seluruh informasi duplikat, burst dan co-visibility produksi. Deteksi valid tidak otomatis berarti wajah yang dipilih benar.

### Pemisahan data dan aturan sebelum evaluasi

- **LFW:** urutkan identitas menurut jumlah gambar terdeteksi dan hash deterministik nama folder. Ambil bergantian untuk pengembangan dan uji, masing-masing 2.871 identitas, tanpa irisan label. Urutan foto menurut hash path. Identitas dengan kurang dari tiga foto atau indeks kelipatan lima tidak masuk galeri. Dari yang lain, gunakan `max(2, floor(0,6 × jumlah))` untuk galeri dan sisanya sebagai kueri. AT&T menggunakan aturan galeri yang sama, tanpa split pengembangan.
- **CFP:** 400 identitas dikenal, 100 lainnya sengaja tidak terdaftar. Gunakan enam foto frontal pertama yang dijadwalkan per identitas dikenal (2.399 terdeteksi); sisanya untuk uji. Ini eksperimen open-set 1:N, bukan protokol verifikasi pasangan 1:1 resmi CFP/LFW. Identitas lintas corpus atau irisan dengan pelatihan EdgeFace tidak dijamin terpisah.
- **Galeri dibekukan per percobaan:** setiap kueri dinilai sendiri. Hasil otomatis kueri sebelumnya tidak dimasukkan sebagai contoh. Ini mengisolasi aturan assignment dari pencarian kandidat, antrean, merge dan clustering bersama. Uji clustering, koreksi berantai dan biaya dilaporkan terpisah.
- **Definisi:** benar = kueri orang dikenal masuk ke identitas benar / semua kueri dikenal yang terdeteksi, termasuk yang tidak diputuskan dalam penyebut. Salah dikenal = masuk album lain. FPIR = proporsi kueri orang yang tidak terdaftar tetapi justru masuk album; abstain bukan false positive. Macro recall = rata-rata recall per identitas, bukan per foto.

| Set | Album | Referensi awal sebelum seleksi | Kueri dikenal | Kueri tak dikenal | Pasangan salah assign per skenario |
|---|---:|---:|---:|---:|---:|
| [LFW pengembangan](docs/people-benchmark/results/dev.json) | 360 | 1.579 | 1.153 | 3.679 | 479 |
| [LFW uji](docs/people-benchmark/results/test.json) | 360 | 1.629 | 1.191 | 3.979 | 480 |
| [AT&T](docs/people-benchmark/results/att.json) | 32 | 192 | 128 | 80 | 8 |
| [CFP](docs/people-benchmark/results/cfp.json) | 400 | 2.399 | 2.458 | 1.207 | 100 |

### Pembanding dan pemilihan

1. **V3, satu kueri:** rata-rata cosine ke referensi tiap album tetap, pilih terbaik jika ≥0,42. Bukan klaim bahwa seluruh batch HAC bisa direduksi menjadi aturan itu.
2. **Bounded saat ini:** pilih album dengan contoh terdekat, cek dukungan kedua ≥0,76 bila kualitas ≥0,65 atau ketiga ≥0,85 untuk kualitas lebih rendah, selisih terhadap pesaing ≥0,06. Untuk pembanding ini semua kandidat tersedia. Tidak mensimulasikan kegagalan retrieval. Keduanya mengabaikan kueri kualitas <0,25 untuk auto-assign.
3. **Kandidat:** `S = w × cosine_tertinggi + (1−w) × cosine_kedua` per album, dibandingkan dengan skor sejenis milik pesaing, bukan contoh tunggal terkuat pesaing. Pilih sampai 12 contoh berkualitas paling tinggi, opsional mensyaratkan ada satu pendukung independen dalam album.
4. [Pencarian parameter](docs/people-benchmark/score.py) hanya pada LFW pengembangan: 4 bobot `{0; 0,5; 0,75; 1}`, 11 ambang 0,30–0,70 langkah 0,04, 3 margin `{0,03; 0,06; 0,10}`, 4 ambang dukungan referensi `{mati; 0,32; 0,42; 0,52}`. Dari 528 kombinasi, 166 memenuhi FPIR dan salah dikenal masing-masing ≤0,5%, kesalahan tambahan acak ≤1%, sulit ≤2%. Maksimalkan macro recall, kemudian jumlah benar, minimalkan kesalahan sulit dan FPIR; tie-break tersisa eksplisit dalam kode. [Parameter pemenang](docs/people-benchmark/results/policy.json) dibekukan sebelum uji: **w=0, skor kedua ≥0,46, margin ≥0,06, pendukung ≥0,32**. Angka cosine bukan probabilitas.
5. [Oracle aplikasi](docs/people-benchmark/oracle.mjs) menjalankan `linkagePlan → linkage → applyLinkage` dan `match` dari submodule, pada 48 kueri dikenal, 39 tak dikenal yang diterima V3, dan 48 tak dikenal lainnya. **135/135 kueri cocok di kedua jalur** dengan replay numerik. Tidak menguji HTTP, MySQL atau dispatch.

## 2. Hasil dan pilihan yang ditolak

| Data · aturan | Benar / dikenal | Salah album dikenal | Tak dikenal yang salah diterima | Macro recall |
|---|---:|---:|---:|---:|
| LFW uji · V3 | 1.183/1.191 (99,33%) | 0 | 39/3.979 (0,98%) | 99,22% |
| LFW uji · bounded | 477/1.191 (40,05%) | 0 | 0/3.979 | 26,64% |
| **LFW uji · skor kedua** | **1.175/1.191 (98,66%)** | **0** | **17/3.979 (0,43%)** | **97,83%** |
| CFP · V3 | 2.133/2.458 (86,78%) | 1 | 9/1.207 (0,75%) | 87,49% |
| CFP · bounded | 791/2.458 (32,18%) | 0 | 0/1.207 | 33,06% |
| **CFP · skor kedua** | **2.136/2.458 (86,90%)** | **2** | **4/1.207 (0,33%)** | **87,63%** |
| AT&T · V3 / skor kedua | 128/128 | 0 | 0/80 | 100% |
| AT&T · bounded | 117/128 | 0 | 0/80 | 91,41% |

**Biaya keputusan:** dibanding V3, skor kedua mencegah 22 salah terima pada LFW dengan mengorbankan delapan assignment benar. Selisih macro recall terhadap V3 pada LFW −1,39 poin persentase, interval bootstrap berpasangan 95% [−2,64; −0,42] poin (5.000 pengambilan ulang identitas). Pada CFP interval [−0,27; +0,56] melintasi nol dan ada satu tambahan salah album dikenal. Pilihan ini memprioritaskan tidak mencampur orang berbeda; bukan kemenangan di semua metrik. Nol kesalahan teramati bukan jaminan. Sebagai indikasi, Wilson 95% per kueri untuk 17/3.979 ≈0,27–0,68%; foto satu orang dapat berkorelasi.

**Wajah samping:** CFP mendeteksi 4.996/5.000 frontal tetapi hanya 1.068/2.000 profil. Dari foto uji orang dikenal, kandidat benar pada 1.585/1.598 frontal terdeteksi dan 551/860 profil terdeteksi. Bila kegagalan detektor dihitung, hasil profil hanya **551/1.600 = 34,44%**. Dari 860 profil, 150 di bawah quality 0,25. Jangan mengiklankan angka frontal sebagai akurasi video, dan jangan menurunkan ambang identitas untuk menyelesaikan kegagalan detektor. Pertahankan kemampuan assign manual untuk observasi tanpa embedding yang memenuhi syarat.

**Jumlah referensi:** dengan ambang kandidat yang sama, LFW untuk K=4/8/12/16/24/semua menghasilkan benar `1174/1175/1175/1175/1175/1175` dan salah terima `8/14/17/17/18/20`. K=4 terlihat menarik di LFW tetapi kehilangan 37 hasil benar di CFP dibanding K=12. Di CFP tersedia maksimal enam contoh per orang sehingga tidak membuktikan K=12 lebih baik dari 8. Pertahankan 12 sebagai batas yang sudah dipakai, bukan angka universal. Pemilihan campuran kualitas dan keberagaman tidak menambah hasil benar LFW dan memberi 18, bukan 17, salah terima. Mengambil contoh terdekat saja pada ambang yang sama memberi 615/3.979 salah terima; itu ablation dengan ambang sama, bukan hasil terbaik semua kemungkinan nearest-neighbor.

### Salah assign, koreksi, dan efek lanjutan

Untuk tiap orang yang sengaja tidak terdaftar dan punya ≥2 foto, masukkan X ke album salah, kemudian uji foto berbeda Y dari orang yang sama. Tujuan acak dipilih dengan seed 938; tujuan sulit adalah album yang punya contoh paling dekat dengan X. Ulangi dari galeri bersih untuk setiap pasangan. Hitung **tambahan** kesalahan ke tujuan itu: Y tidak masuk tujuan tersebut sebelum X ditambahkan. Ini uji ketahanan, bukan estimasi frekuensi salah klik pengguna.

| Aturan | LFW acak /480 | LFW sulit /480 | CFP sulit /100 |
|---|---:|---:|---:|
| V3 | 2 | 80 | 5 |
| Bounded | 0 | 0 | 0 |
| Skor kedua, X langsung ikut seleksi | 0 | **11** | 0 |
| Skor kedua, X harus lolos terhadap galeri sebelum edit | 0 | **1** | 0 |

**Jangan kirim kandidat tanpa pemeriksaan awal.** 11/480 = 2,29%, melewati batas 2%. Ambang pasangan 0,32 saja bukan penangkal: mematikannya juga menghasilkan 11. Uji lanjutan [admission](docs/people-benchmark/results/edits.json) memperbolehkan X menjadi referensi hanya jika scorer kandidat dengan galeri sebelum edit, tanpa X, memilih tujuan yang diminta. Hanya 3/480 X sulit lolos pada LFW dan 1/100 pada CFP. Tersisa 1/480 kesalahan tambahan di LFW. Ini analisis lanjutan setelah melihat kegagalan, **bukan holdout baru**. Data bersih mengasumsikan enrollment awal tepercaya; tidak mengukur seluruh siklus pembentukan album dari nol.

[Replay aplikasi](docs/people-benchmark/results/oracle.json) mengulang semua 80 contoh bermasalah V3 melalui `applyAction(move)`, grouping, lalu `move` X ke orang benar. **80/80 Y tetap di tempat salah segera setelah move kedua**. Saat `match` dipanggil eksplisit pada Y dengan bukti lengkap, tidak ada yang tetap di album salah. Itu tidak berarti semuanya otomatis masuk album benar atau bahwa scheduler saat ini pasti tidak akan memeriksanya. Perlu jaminan penjadwalan, bukan sekadar membetulkan X.

### Apakah koreksi lokal benar-benar bisa sama dengan hitung ulang?

- [Penghapusan tunggal](docs/people-benchmark/results/edits.json): hilangkan referensi aktif berkualitas tertinggi dari setiap album secara terpisah. Pada 359 + 32 + 400 = **791** skenario, gunakan tiga skor album terbaik sebelum edit ditambah skor baru album yang berubah. Tidak ada perbedaan dengan peringkat padat pada **3.328.686** keputusan. Tiga skor cukup untuk mengembalikan dua pemenang setelah **satu** kolom berubah; jangan memakai cache kedaluwarsa untuk edit berikutnya. Satu keputusan CFP berubah di luar album pemilik lama; daftar anggota lama saja tidak cukup.
- [Jejak kumulatif](docs/people-benchmark/results/stream.json): pada embedding LFW uji yang sama, demosi 500 referensi aktif dan pulihkan satu per satu dalam urutan terbalik, seed 1764. Ini model perubahan galeri dengan pemulihan eksplisit, bukan 1.000 API calls atau 500 Undo UI. **4.354 dari 5.170.000** pasangan kueri × edit memerlukan penilaian ulang keputusan, maksimal 60 per edit; keputusan berubah 802 kali. Hasil identik pada setiap langkah dengan penilaian atas semua album, termasuk 10 pembangunan ulang penuh matriks skor dari referensi. Keadaan akhir pulih persis. Median penilaian ulang 0,0302 vs 6,1677 ms, **tidak** termasuk pencarian dampak atau perhitungan kolom yang berubah. Uji offline menghitung kolom baru untuk semua kueri; bukan bukti implementasi pencarian terbalik sudah cepat.
- **Alasan batas lokal:** pemenang perlu ≥0,46 dan selisih ≥0,06. Album yang skornya sebelum **dan** sesudah edit <0,40 tidak mungkin menang atau menggagalkan margin pemenang yang valid. Untuk skor kedua ≥0,40 harus ada minimal dua referensi independen dengan cosine ≥0,40. Ambil gabungan kandidat lama dan baru, dengan buffer numerik (benchmark `1e-6`). Ini berlaku untuk keputusan auto-assign positif dengan kondisi lain tetap; tidak cukup untuk perubahan veto, Review, visibilitas, sumber, atau merge.
- [Cold start](docs/people-benchmark/results/oracle.json): 1.133 observasi, 500 identitas, termasuk 240 singleton. Fungsi V3 aktual satu batch menghasilkan 14 pasangan salah gabung dan 21 pasangan benar terpisah; B-Cubed precision/recall 99,58%/99,32% (Unassigned dihitung singleton). Enam batch dengan lima urutan menghasilkan 15–35 pasangan salah gabung dan 16–26 terpisah. Jangan menyamakan hasil incremental dengan clustering global tanpa syarat. Jangan ubah identitas berkonfirmasi hanya karena batch berikutnya tiba.

## 3. Kinerja dan strategi pencarian

[Biaya fungsi aplikasi](docs/people-benchmark/results/cost.json), Bun, 5 pemanasan + 31 pengukuran, median/p95 ms. Fixture skala sintetis: satu album, semua terkonfirmasi, berkas berbeda; satu perpindahan, tanpa override cover. Subset memakai fungsi `applyAction` yang sama dengan hanya wajah terkait dan dua album. Set izin sudah dibuat sebelumnya; hasil wajah yang diedit dibandingkan. Pemilihan referensi diukur terpisah, jangan menjumlahkan kolom.

| Wajah | Reducer inventaris penuh | Reducer input terbatas | Seleksi referensi dari seluruh anggota |
|---:|---:|---:|---:|
| 1.000 | 0,338 / 1,472 | 0,008 / 0,018 | 0,338 / 0,550 |
| 10.000 | 2,867 / 5,325 | 0,004 / 0,005 | 3,564 / 4,032 |
| 100.000 | 39,379 / 57,653 | 0,005 / 0,007 | 76,614 / 80,605 |

Ini bukan latensi HTTP dan bukan implementasi transaksi MySQL baru. Juga diuji 1.000 perpindahan A↔B per ukuran pada reducer subset: tujuan terakhir selalu benar, tepat satu rejection terhadap album yang ditinggalkan pada tiap langkah. Pindah lewat C dapat meninggalkan veto C; `move` bukan `undo`. Mengembalikan membership tidak berarti menghapus keputusan negatif yang sah.

[Faiss CPU](docs/people-benchmark/results/index.json), 1 thread, 512 kueri tunggal per ukuran, inner product pada vektor unit, top-32. HNSW M=24, efConstruction=128. Angka waktu p95 ms; recall@32 mengukur anggota daftar tetangga yang ditemukan, **bukan** identifikasi orang. Ini proksi indeks lokal tanpa filter, bukan hasil Qdrant produksi.

| Vektor | Exact p95 | HNSW ef=256 p95 | Recall@32 | Kueri kehilangan ≥1 tetangga |
|---|---:|---:|---:|---:|
| 1.338 referensi nyata LFW | 0,116 | 0,240 | 100% | 0/512 |
| 19.162 wajah nyata gabungan | 2,036 | 1,015 | 99,59% | 55/512 |
| 100.000 hasil perturbasi, hanya beban sintetis | 14,335 | 1,322 | 99,08% | 58/512 |

**Keputusan:** jangan mematikan `exact: true` secara global. Gunakan pencarian eksak pada **referensi saja** untuk keputusan final. Galeri kecil yang diuji justru lebih cepat secara eksak. Saat membesar, pecah evaluasi eksak menjadi blok dan akumulasikan dua dukungan terbaik per album. HNSW boleh mengurutkan pekerjaan atau memberi saran, bukan membuktikan tidak ada pesaing. Exact reranking hanya di atas shortlist tidak mengembalikan kandidat yang hilang. Tidak ada angka 1 juta wajah nyata, SLA Ono, atau ukuran crossover universal yang dibuktikan di sini.

## 4. Spesifikasi implementasi yang dipilih

### 4.1 Pemisahan data dan invariannya

- **Media dan inference:** tidak ada perubahan model, bobot, alignment, embedding, sampling, crop, atau identitas sumber. Pakai ulang hasil tersimpan yang masih sah. Delete, revoke consent, perubahan sumber asli dan pergantian ruang embedding tetap mengikuti kebijakan yang berlaku. Jangan buat kunci persisten dari job ID, waktu inference, versi deploy atau fingerprint renderer.
- **MySQL otoritatif:** pertahankan membership, `confirmed`, `core`, `ignored`, veto, operasi, cover dan revision saat ini. Tambahkan status bukti terpisah (`member_only`, `eligible`, `active`) dan alasan, bukan mengubah makna `confirmed`. Gunakan `(owner, profile, cluster, observation)` dan versi galeri monoton. Satu identity lintas profil tetap beberapa galeri lokal terpisah. Nama sama bukan bukti identitas.
- **Proyeksi referensi:** materialisasikan maksimal 12 referensi positif per album, asal bukti, kualitas, versi galeri dan kandidat pengganti terurut. Simpan ID, bukan salinan gambar. Indeks `(owner,profile,cluster,eligibility,quality,face_id)` dan indeks balik `face_id → cluster`. Referensi harus aktif, berhak, satu ruang embedding, tidak suppressed, punya embedding sendiri, serta sumber independen. Deduplikasi berkas, digest sama dan burst sesuai [representatives.ts](9drive/backend/src/modules/ai/people/representatives.ts). Cadangan habis → isi ulang dari album itu secara bertahap, bukan seluruh profil.
- **Bukti keputusan otomatis:** simpan pemilik, profil, observasi, tujuan, runner-up, ID bukti pendukung, versi galeri terkait, versi kebijakan dan alasan keputusan. Indeks balik dari referensi/album ke observasi. Jangan menulis embedding, nama atau URL dalam log. Qdrant dan cache adalah turunan yang bisa dibangun ulang dari hasil yang berizin, bukan sumber kebenaran baru.
- **Antrean tahan retry:** outbox satu transaksi dengan perubahan membership, satu item dirty per `(owner,profile,cluster atau face,jenis)` dengan versi terbaru. Simpan rentang perubahan dari versi terakhir yang dipublikasikan, bukan hanya delta terakhir. Gabungkan permintaan berulang; A→B→C tetap harus mencabut pengaruh A dan B. Revisi yang kedaluwarsa tidak boleh publish atau menghidupkan Ignore. Hentikan fan-out bila set bukti dan keputusan relevan tidak berubah. Jangan memakai perubahan policy grouping sebagai alasan menjadwalkan ulang `face.analysis`.

### 4.2 Aturan keputusan per wajah

1. **Edit manual selalu menang** selama berhak dan valid. Tulis tujuan, hapus rejection tujuan, simpan veto untuk album yang ditinggalkan. Tidak ada syarat kemiripan untuk menerima klik. `Ignore`, `Restore`, `Unassign`, `Keep separate`, link/unlink dan `Undo` tetap mengikuti [kontrak People](9drive/docs/people.md). Frame terpisah tanpa embedding tetap dapat dipindah, tidak boleh meminjam vektor frame lain.
2. **Penerimaan referensi berbeda dari membership.** Nilai X terhadap snapshot galeri tepercaya **sebelum** edit, kecualikan X, salinan, dan semua wajah dari batch edit yang sama. Hanya jika aturan langkah 3 memilih tujuan yang sama, X boleh masuk kumpulan `eligible`. Tidak ada pin otomatis atas dasar nama. Jika tidak cukup bukti, tetap `member_only`. Saat X keluar, nonaktifkan pengaruh pada album lama seketika, termasuk pada antrean tertunda. Konfirmasi manual tidak boleh menjadi alasan untuk mengabaikan pesaing saat menguji kelayakan referensi.
3. **Scorer bersama:** kualitas kueri ≥0,25 untuk auto-placement. Referensi harus punya dukungan dari sedikitnya satu sumber independen lain dengan cosine ≥0,32. Ambil maksimum 12 berdasarkan kualitas, lalu stable ID; jangan hitung dua frame satu video sebagai dua suara. Untuk tiap album hitung cosine eksak, pilih **skor tertinggi kedua** dari dua sumber berbeda. Jika kurang dari dua, album belum memenuhi syarat auto-placement. Urutkan album berdasarkan skor itu. Terima jika skor terbaik ≥0,46, selisih dengan skor kedua antaralbum ≥0,06, tidak ada veto atau konflik, dan bukti lengkap. Tidak ada pesaing valid berarti tidak ada penghalang margin. Jika ambigu → Review; jika bukti kurang → Unassigned. Untuk album tunggal yang hanya punya satu referensi, saran boleh ditampilkan tanpa auto-assign.
4. **Batas keras dan negatif:** cek izin, sumber, `ignored`, `skipped`, hidden, separation, co-visibility dan semua rejection eksplisit secara independen dari sampling. Pertahankan perlindungan negatif jalur bounded: butuh selisih ≥0,06 terhadap negatif relevan terkuat, dengan contoh negatif terpilih dan veto eksak, bukan menghapus keputusan lama. Jangan otomatis mengambil runner-up jika kandidat teratas terblokir atau bukti pencarian tidak lengkap. Uji publik tidak mencakup semua batas ini sehingga angka tabel bukan prediksi mutlak sistem produksi.
5. **Bootstrap:** album baru tanpa dua sumber terverifikasi tidak meminjam bukti dari album lain. Dua contoh manual dari sumber berbeda yang konsisten (cosine ≥0,46, tanpa konflik atau pesaing yang sebanding) dapat membentuk seed; sisanya `member_only` sampai ada bukti. Untuk penemuan otomatis pertahankan dua sumber sebagai calon dan tiga sumber untuk album penuh. Album yang sudah stabil tidak berubah karena satu foto aneh; penampilan baru yang tidak cocok dapat diajukan untuk pemeriksaan berpasangan. Anggota otomatis biasa tidak boleh memperkuat dirinya sendiri lewat promosi berantai. Aturan bootstrap ini adalah keputusan desain konservatif, bukan hasil tuning pada album satu foto.
6. **Pengelompokan baru:** pisahkan routing ke album dikenal dari penemuan identitas baru. Jalankan scorer yang sama di kedua sisi 2.048. Hanya sisa belum dikenal yang memenuhi syarat ikut discovery lokal. Pertahankan average linkage V3 ≥0,42, independensi sumber dan larangan co-visible untuk komponen kecil. Jangan menyatukan dua album stabil lewat satu rantai wajah. Untuk komponen besar pertahankan bounded discovery/deferral, bukan memotong data diam-diam atau membangun matriks tanpa batas. Pertahankan pemeriksaan ketat merge dan Review untuk konflik nama; nilai 0,46 bukan ambang merge.

### 4.3 Koreksi lokal yang bisa dipulihkan

```text
Edit X: A → B
  transaksi: validasi + membership + veto + cabut bukti lama + history + outbox
  respons UI: perubahan tersimpan, tidak menunggu worker
  worker: hitung eligibility X tanpa dirinya; bentuk ulang referensi A dan B bila perlu
  dirty = penerima keputusan terkait + kandidat lama/baru + perubahan aturan selain skor
  hitung ulang hanya keputusan otomatis dirty dengan semua pesaing sah
  commit bersyarat pada versi, izin, sumber dan keputusan manual terbaru
```

- Untuk score-only, cari kueri yang memiliki ≥2 dukungan di galeri lama **atau** baru pada cosine ≥0,40 minus buffer numerik. Simpan posting lama atau bentuk dari referensi yang masih sah sebelum diganti. Bila aturan independensi berbeda, ambil superset aman dan saring saat verifikasi. Gunakan union per album yang berubah. Untuk operasi massal gunakan snapshot praperubahan dan pascaperubahan, bukan mengulang seluruh katalog untuk tiap klik.
- Jangan mengandalkan hanya daftar Y yang pernah menang. Tambahkan runner-up, perubahan veto, saran, co-visibility per file, dan sumber yang hilang. Untuk Review pakai batas Review tersendiri atau periksa semua saran terkait. Jika proyeksi lama tidak lengkap, rentang tidak bisa dibuktikan, atau izin sudah dicabut, **jangan menggunakan vektor yang sudah tidak sah**. Lanjutkan pemeriksaan metadata/keputusan yang masih berizin dalam halaman dengan checkpoint. Tidak ada `top-K` terpotong yang dianggap lengkap.
- Bukti dua terbaik dapat dipulihkan dari tiga skor lama untuk satu perubahan; untuk `d` album berubah perlu sedikitnya `d+2` skor lama yang lengkap plus semua skor album berubah. Bila tidak tersedia, hitung eksak terhadap seluruh galeri **untuk kueri dirty saja**. Simpan ulang snapshot setelah tiap commit. Jangan menerapkan optimasi ini pada aturan non-skor tanpa invalidasi tersendiri.
- Jika anggota otomatis kehilangan dukungan dan tidak ada tujuan yang lulus, kembali ke Unassigned atau Review. Jangan menimpa manual. Pemulihan referensi yang sah harus dapat mengembalikan hasil deterministik pada input, veto dan versi kebijakan sama. Tidak ada janji bahwa dua urutan edit dengan rejection berbeda ekuivalen.

### 4.4 Urutan pekerjaan dan syarat rilis

1. **Transaksi lokal lebih dulu, tanpa mengubah skor.** Di [identity-edits.ts](9drive/backend/src/modules/ai/people/identity-edits.ts#L415), [people-repository.ts](9drive/backend/src/modules/ai/people-repository.ts#L146) dan [action-book.ts](9drive/backend/src/modules/ai/people/action-book.ts) ganti pembacaan satu profil untuk move/confirm dengan pembacaan terkunci atas ID terpilih, album lama/baru, izin, cover, keputusan negatif dan history yang diperlukan. Pertahankan proteksi revision, stale source dan transaksi. Merge, split besar dan Undo kompleks tetap memakai jalur aman tersendiri sampai ekuivalen. Uji `EXPLAIN ANALYZE` pada MySQL sekali pakai: tidak ada pemindaian seluruh profil pada move tunggal, hasil dan history sama, tidak ada panggilan provider/inference.
2. **Tambahkan proyeksi dan outbox secara aditif.** Backfill sekali dari keputusan dan embedding sah, per owner/profile, pagination dan resume. Pertahankan ID, nama, cover, ignored, veto, manual, crop dan assignment lama. Jangan diam-diam menandai semua konfirmasi lama sebagai bukti tepercaya. Seed dari core konsisten dan konfirmasi independen; outlier tetap anggota. Audit read-only sebelum mengubah keputusan lama. Di [work.ts](9drive/backend/src/modules/ai/people/work.ts#L59) jangan jatuh ke penyapuan seluruh profil hanya karena daftar dirty >128; simpan cursor per pekerjaan.
3. **Satu scorer dan admission.** Integrasikan di [match-evidence.ts](9drive/backend/src/modules/ai/people/match-evidence.ts), [match.ts](9drive/backend/src/modules/ai/people/match.ts), [people-linkage-sync.ts](9drive/backend/src/modules/ai/people-linkage-sync.ts) dan [people-sync.ts](9drive/backend/src/modules/ai/people-sync.ts). Pertahankan [pencarian Qdrant bersama](9drive/backend/src/modules/ai/vector/qdrant-points.ts#L248) untuk fungsi lain. Terapkan ruang pencarian referensi terfilter dan cek kembali MySQL; jangan mencampur profil. Versikan kebijakan People terpisah dari ID model/hasil. Jika protokol worker berubah, negosiasikan kemampuan eksplisit dan jangan kirim nama atau vektor lintas scope.
4. **Pasang invalidasi dan uji integrasi.** Tes 2.047/2.048/2.049 observasi dengan galeri dan kueri identik; beda hanya kandidat discovery, bukan penempatan ke orang dikenal. Uji satu wajah salah, kepindahan ketiga, 1.000 bolak-balik, Undo sah, missing frame, Ignore/Restore, sumber sama, pencabutan hak, konkurensi edit saat worker berjalan, retry, restart, deploy, timeout dan indeks stale. Bandingkan jalur lokal dengan oracle penuh termasuk veto; nol keputusan manual tertimpa, nol pembacaan embedding yang tidak sah, nol jadwal inference baru, nol keputusan yang hilang karena limit. Uji beban metadata 1k/10k/100k, ukur p50/p95/p99 API, jumlah baris yang dibaca, antrean dan memori; jangan menyatakan latensi API berdasarkan microbenchmark.
5. **Rilis bertahap:** jalankan mode pembanding tanpa menulis membership dahulu. Hanya aktifkan untuk pekerjaan baru setelah tes integrasi lolos, jalur produksi setara dengan replay terkunci, dan tidak ada penurunan keselamatan. Patokan regresi fixture LFW: ≥1.175 benar, ≤17 salah terima dari 3.979 kueri tak dikenal, nol salah dikenal, ≤1 tambahan dari 480 skenario sulit dengan admission; CFP ≥2.136 benar, ≤4 salah terima, ≤2 salah dikenal. Angka ini untuk regresi corpus yang sama, bukan jaminan umum. Perbedaan karena veto produksi harus diperiksa terpisah, tidak diatasi dengan melonggarkan veto. Rollback: hentikan publisher baru, batalkan pekerjaan versi baru, pertahankan keputusan manual dan hasil tersimpan, pulihkan hanya delta otomatis yang belum ditimpa. Jangan mengganti pointer deployment sebelum commit aplikasi dipublikasikan.

**Tidak masuk scope:** mengganti detektor/model, melatih GCN/Transformer, menggunakan foto pengguna untuk tuning, menjalankan migrasi atau rilis dari riset ini, menghapus veto demi recall, menghitung ulang media lama, atau mengaktifkan HNSW global. Gerbang integrasi di atas adalah verifikasi kode yang belum dibuat, bukan permintaan memilih algoritma lagi.

## 5. Reproduksi dan sumber

Semua angka agregat ada di [results/](docs/people-benchmark/results/). Ekstraksi menggunakan CPython 3.12.16 Linux x86-64, NumPy 2.5.5, OpenCV 5.1.0, ONNX Runtime 1.32.0, dua thread model, Bun 1.5.0. Model ONNX EdgeFace SHA-256 `70df25095935764f7212b634f1365dfc3b1b82d89e816b3c797ab33bf4fd5b27`. Ikuti [kontrak, atribusi, lisensi nonkomersial dan lock resmi](9drive/worker/examples/real_models/FACE_MODELS.md); jangan mengunduh ONNX pengganti. Plugin tepercaya terpasang diperiksa identik dengan kedua berkas Python di checkout, lalu loader melakukan verifikasi lock dan checksum. Batas `safe-check.sh` berlaku per pemeriksaan. Jangan jalankan dua pemeriksaan bersamaan.

Jalankan dari root deployment pada lingkungan riset yang berhak menggunakan corpus dan model. Direktori scratch harus baru, privat, di luar repo dan memiliki ruang kosong. Folder hasil berisi **hanya** JSON agregat; menjalankan ulang menggantinya. Waktu benchmark dapat berbeda. Skrip tidak memuat `.env` untuk menghubungi layanan. Arsip, citra, label per orang, vektor, data oracle dan wheel sementara tidak untuk dipublikasikan.

```bash
set -euo pipefail
umask 077
D=$(mktemp -d "$HOME/.cache/people-bench.XXXXXXXX")
R="$HOME/.local/share/9drive"
PY="$R/runtime/bin/python"
# Salinan publik LFW dari scikit-learn, AT&T Laboratories Cambridge, CFP dari penulis.
curl -fsSL https://ndownloader.figshare.com/files/5976018 -o "$D/lfw.tgz"
curl -fsSL https://www.cl.cam.ac.uk/Research/DTG/attarchive/pub/data/att_faces.zip -o "$D/att.zip"
curl -fsSL --max-filesize 90000000 http://www.cfpw.io/cfp-dataset.zip -o "$D/cfp.zip"
# CFP disediakan lewat HTTP. Gunakan hanya arsip yang lolos digest; jangan eksekusi isi arsip.
# Semua SHA-256 dipatok di extract.py. Variabel diteruskan eksplisit ke unit systemd.
cd 9drive/worker
B=../../docs/people-benchmark
runpy() {
  ../scripts/safe-check.sh env PEOPLE_EVAL_DIR="$D" OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
    PEOPLE_PLUGIN="$R/ono-external/worker/examples/real_models" PEOPLE_MODELS="$R/models/face" \
    "$PY" -B "$B/$1.py" "$2"
}
for i in 0 1 2 3 4 5; do runpy extract "$i"; done
for name in dev test att cfp; do runpy score "$name"; done
runpy stress edits
runpy stress stream
../scripts/safe-check.sh uv pip install --python "$PY" --no-deps --target "$D/wheels" --only-binary=:all: faiss-cpu==1.13.2
runpy stress index
cd ../backend
../scripts/safe-check.sh env PEOPLE_EVAL_DIR="$D" bun "$B/oracle.mjs"
../scripts/safe-check.sh bun "$B/cost.mjs"
# Setelah selesai, hapus hanya scratch privat yang baru dibuat, termasuk vektor sementara.
```

- [extract.py](docs/people-benchmark/extract.py) membaca arsip tanpa mengekstrak path ke disk. LFW menggunakan checksum [manifest scikit-learn](https://github.com/scikit-learn/scikit-learn/blob/1.6.1/sklearn/datasets/_lfw.py). Digest AT&T dan CFP mengunci berkas yang dipakai, bukan tanda tangan penerbit. CFP: S. Sengupta, J.C. Cheng, C.D. Castillo, V.M. Patel, R. Chellappa, D.W. Jacobs, *Frontal to Profile Face Verification in the Wild*, WACV 2016. Kredit ORL: AT&T Laboratories Cambridge; Samaria & Harter, *Parameterisation of a Stochastic Model for Human Face Identification*. LFW: Huang, Ramesh, Berg & Learned-Miller, *Labeled Faces in the Wild*. EdgeFace: George dkk., [IEEE T-BIOM](https://ieeexplore.ieee.org/abstract/document/10388036/).
- [score.py](docs/people-benchmark/score.py): split, skenario, pencarian parameter dan evaluasi; [oracle.mjs](docs/people-benchmark/oracle.mjs): verifikasi terhadap fungsi asli dan cold start; [stress.py](docs/people-benchmark/stress.py): koreksi, jejak, indeks; [cost.mjs](docs/people-benchmark/cost.mjs): biaya reducer. Seed eksplisit dalam skrip. Ini eksperimen offline, bukan klaim sertifikasi biometrik, pengujian demografi, video produksi atau pembuktian matematis untuk semua input.

### Alasan memilih pendekatan ini dari literatur

- [Apple Photos](https://machinelearning.apple.com/research/recognizing-people-photos) memisahkan pembentukan galeri dan identifikasi cepat dengan beberapa contoh. [Immich](https://docs.immich.app/features/facial-recognition/) membedakan inti dari anggota non-inti dan mendokumentasikan pengaruh urutan impor. Implementasi keduanya tidak disalin.
- [FaceCoresetNet](https://arxiv.org/abs/2308.14075), [MPNet](https://arxiv.org/abs/1902.04755) dan [OGMC](https://arxiv.org/abs/2103.17272) memotivasi beberapa representasi per orang. Uji sederhana kualitas/diversitas di sini bukan pelatihan ulang metode tersebut. [Adaptive biometric templates](https://arxiv.org/abs/1911.12688) membedakan penerimaan identitas dari promosi contoh. [Face clustering with pairwise constraints](https://arxiv.org/abs/1706.05067) mendukung pengujian koreksi secara terpisah.
- [Incremental constrained clustering](https://www.cs.sfu.ca/~ester/papers/KDD-2007-IncrementalConstrainedClustering.final.pdf) dan [DynHAC](https://arxiv.org/abs/2501.07745) menjelaskan mengapa pembaruan lokal menarik tetapi tidak selalu murah. Tidak perlu mengganti seluruh hierarki demi transaksi satu wajah. [NIST FRTE 1:N](https://pages.nist.gov/frvt/html/frvt1N.html) memberi definisi FPIR; [evaluasi per entitas](https://arxiv.org/abs/2404.05622) membantu membedakan salah gabung dan salah pisah.
- [Qdrant search](https://qdrant.tech/documentation/search/search/) dan [indeks Faiss](https://github.com/facebookresearch/faiss/wiki/Faiss-indexes) membedakan pencarian eksak dan pendekatan. Tidak ada ambang universal yang diambil dari publikasi atau dipindahkan dari model lain.
