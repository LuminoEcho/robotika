# UAS - Kendali Arah Robot Differential-Drive dengan Gestur Tangan

Metode AI yang dipakai adalah klasifikasi gestur dengan MobileNetV3-Large dalam format
ONNX. MediaPipe HandLandmarker mencari 21 titik tangan di frame webcam, tangan dipotong
320x320 mengikuti panjang telapak, lalu model memilih satu dari enam kelas. Lima kelas
menjadi perintah gerak dan kelas `other` dikirim sebagai byte berhenti.

| Folder | Isi |
| :--- | :--- |
| `paper/` | Draft paper `Laporan_UAS_Kendali_Gestur_Tangan.docx` dan `.pdf`, 9 figur crop webcam di `figures/` |
| `kode/` | Kode kendali, firmware ESP32, model ONNX, notebook pelatihan HaGRID, data audit 202 frame, tes |
| `presentasi/` | Slide presentasi dalam PDF |
| `demo/` | Rekaman demo, tidak ikut commit karena melebihi batas 100 MB GitHub |

Angka utama: macro-F1 0,9269 pada audit webcam 202 frame, latensi p95 dua tahap 21,1 ms
di CPU laptop tanpa GPU, loop sekitar 30 FPS, jalur serial COM11 115200 baud sudah
teruji. Yang belum: split uji HaGRID 1.342 crop dan pengukuran filter blur FSM pada
video kontinu.

Detail kode dan cara menjalankan ada di `kode/README.md`.
