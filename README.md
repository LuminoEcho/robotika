# Praktikum Robotika - Kit iMCLab ESP32

Repositori tugas Evaluasi Tengah Semester (UTS) dan Evaluasi Akhir Semester (UAS)
mata kuliah Praktikum Robotika, Program Studi Informatika, Fakultas Ilmu Komputer,
UPN "Veteran" Jawa Timur.

Isi repo dikelompokkan menjadi dua bagian. Folder `UTS/` memuat lima modul eksperimen
beserta laporan riset masing-masing, sedangkan `UAS/` memuat paper, kode, slide
presentasi, dan rekaman demo proyek kendali robot dengan gestur tangan.

## Peta kebutuhan UTS

| Ketentuan | Artefak di repo |
| :--- | :--- |
| Laporan Riset per modul eksperimen | `UTS/01` sampai `UTS/05`, masing-masing satu DOCX dan PDF |
| Gambar dan analisisnya | Tabel hasil pengujian tiap laporan, gambar pengukuran RPM pada Modul 4, dan bagian Analisis di setiap laporan |
| Pemrograman basic robotika dengan Kit iMCLab | `UTS/01_on_off_motor/on_off_Motor.ino`, `UTS/02_kecepatan_pwm_serial/imclab_naik_turun.ino` |
| Pemrograman robotika dengan Python | `UTS/03_python_serial_control/` |
| Pemrograman iMCLab berbasis Blynk | `UTS/04_blynk_dashboard/imclab_Blynk_kelas.ino` |
| Pemrograman OTA berbasis Blynk | `UTS/05_ota_firmware/imclab_ota_update.ino` |

Ringkasan hasil tiap modul:

| Modul | Yang diuji | Bukti utama |
| :--- | :--- | :--- |
| 1 - ON/OFF motor | Perintah serial satu karakter, duty tetap 225 | Keluaran serial, tabel perintah |
| 2 - Kecepatan PWM | Parser baris, langkah `+`/`-` 10, `PWM:xxx`, batas 0-255 | Urutan keluaran serial, tabel duty |
| 3 - Kendali Python | Pemilihan port berbasis VID:PID dan kata kunci, urutan otomatis | Skor port COM5 150, tiga notebook |
| 4 - Dashboard Blynk | Slider, sakelar, telemetri RPM sensor optik | Tabel duty-RPM, grafik Gambar 4.1 |
| 5 - OTA firmware | Blynk.Air, partisi ota_0/ota_1, validasi sebelum menulis | Transfer 1.248.320 byte dalam 18 detik |

## Peta kebutuhan UAS

| Ketentuan | Artefak di repo |
| :--- | :--- |
| Salah satu metode AI | MobileNetV3-Large ONNX (6 kelas gesture) di `UAS/kode/models/`, dilatih di `UAS/kode/notebooks/hagrid_gesture_training.ipynb` |
| AI untuk kendali | `UAS/kode/run_robot.py` dan `UAS/kode/common/fsm.py` mengubah gestur menjadi satu byte untuk ESP32/L298N, firmware di `UAS/kode/firmware/` |
| Draft paper | `UAS/paper/Laporan_UAS_Kendali_Gestur_Tangan.docx` dan `.pdf` |
| Presentasi | `UAS/presentasi/Presentasi_UAS_Kendali_Gestur_Tangan.pdf` |
| Demo video | `UAS/demo/23081010128_Jonathan Abimael Sutanto_Presentasi Robotika.mp4` |

Hasil terukur proyek UAS: macro-F1 0,9269 pada 202 frame audit webcam, latensi p95 dua
tahap inferensi 21,1 ms di CPU laptop, loop berjalan sekitar 30 FPS, dan jalur serial
COM11 115200 baud sudah teruji. Split uji HaGRID 1.342 crop belum dinilai.

## Menjalankan

Firmware dimuat lewat Arduino IDE dengan board ESP32 Dev Module dan skema partisi
*Default 4MB with spiffs*. Sketch Modul 4 dan 5 membaca token serta kredensial WiFi
dari `secrets.h`; salin `secrets.example.h` menjadi `secrets.h` lalu isi nilainya.
Berkas `secrets.h` tidak ikut ter-commit.

```bash
# Modul 3: kendali dari komputer (firmware Modul 2 harus terpasang)
pip install pyserial
python UTS/03_python_serial_control/tes_imclab_naik_turun.py

# UAS: jalankan loop kendali gestur tanpa robot
pip install -r UAS/kode/requirements.txt
python UAS/kode/run_robot.py --dry-run
python UAS/kode/run_robot.py --port COM11
```

Pin hardware kit: IN1 di GPIO 27, IN2 di GPIO 26, ENA di GPIO 12 (LEDC channel 0,
30 kHz, resolusi 8 bit), LED indikator di GPIO 2, sensor RPM di GPIO 13.

## Susunan folder

```
UTS/
  01_on_off_motor/           on_off_Motor.ino + laporan
  02_kecepatan_pwm_serial/   imclab_naik_turun.ino + laporan
  03_python_serial_control/  skrip Python, tiga notebook, laporan
  04_blynk_dashboard/        imclab_Blynk_kelas.ino, secrets.example.h, gambar, laporan
  05_ota_firmware/           imclab_ota_update.ino, secrets.example.h, laporan
UAS/
  paper/                     draft paper DOCX/PDF + 9 figur crop webcam
  kode/                      kode, model ONNX, notebook pelatihan, data audit, tes
  presentasi/                slide dalam PDF
  demo/                      rekaman demo
```

Rekaman demo berukuran sekitar 291 MB, di atas batas berkas 100 MB GitHub, sehingga
tidak ikut ke dalam commit dan disimpan langsung di folder `UAS/demo/`.
