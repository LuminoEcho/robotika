# Kendali Robot dengan Gestur Tangan

Robot differential-drive iMCLab digerakkan gestur tangan di depan webcam laptop 640x480.
Pengklasifikasinya MobileNetV3-Large yang dilatih dari HaGRID di Colab dan diekspor ke ONNX,
jadi inferensi berjalan di CPU laptop tanpa GPU.

```
webcam 640x480 -> mirror -> MediaPipe HandLandmarker (21 landmark) -> crop 320x320 skala telapak
       -> MobileNetV3-Large ONNX (6 logit) -> softmax -> FSM -> 1 byte -> ESP32 + L298N -> roda
```

| perintah | byte | gestur | label HaGRID |
| :--- | :--- | :--- | :--- |
| stop | `'0'` | telapak terbuka | `palm`, `stop` |
| maju | `'1'` | peace / V | `peace` |
| kiri | `'2'` | OK | `ok` |
| kanan | `'3'` | rock / horns | `rock` |
| mundur | `'4'` | jempol turun | `dislike` |
| tolak | `'0'` | gestur lain | `other` (fist, like, one, call, three, three2, four, mute, no_gesture) |

## Hasil terukur

- Validasi HaGRID, 1.321 crop dari 908 pengguna: macro-F1 kelas perintah 0.9971, recall
  terendah 0.9872, false-drive `other` 1.02% per frame dari 295 sampel. Split ini dipakai
  memilih checkpoint, jadi angkanya cenderung optimistis.
- Audit webcam 202 frame yang tidak pernah dilatih: macro-F1 0.9269, akurasi 180/202 (0.8911).
  Dari 22 kesalahan, 16 masuk `other` (byte `'0'`) dan 6 `right` terbaca `forward`. Recall per
  kelas: stop 0.833, forward 0.950, left 1.000, right 0.775, back 0.900. Per tangan: kiri
  0.9157, kanan 0.9347. Mirror-flip disagreement 3.96% (8/202).
- Latensi CPU laptop tanpa GPU: HandLandmarker 640x480 p50 13.3 ms, p95 14.1 ms;
  MobileNetV3-Large 320x320 dengan 4 thread p50 4.8 ms, p95 7.0 ms. Total p95 dua tahap
  inferensi 21.1 ms. Loop penuh sekitar 30 FPS karena kamera 640x480 memberi 31 fps.
- Tes: `tests/test_hagrid.py` 8/8, `tests/test_fsm.py` 6/6, 19 crop fixture benar semua.

## Menjalankan

```bash
pip install -r requirements.txt

# unggah firmware/esp32_diff_drive_watchdog.ino, sesuaikan konstanta pin dengan kit

# langsung ke robot: buka kamera, jalankan loop, tulis ke COM11
python run_robot.py --port COM11

# tanpa robot: loop sama, byte dicetak alih-alih dikirim
python run_robot.py --dry-run

# cek model
python tests/test_hagrid.py
python tests/test_fsm.py
python tests/eval_fixtures.py --onnx models/gesture_mobilenetv3.onnx

# alat audit untuk angka di atas
python scripts/capture_audit.py                # rekam frame audit dari webcam
python scripts/eval_audit.py --onnx models/gesture_mobilenetv3.onnx
python scripts/smoke_e2e.py --dry-run          # satu baris bertanda per tahap pipeline
```

Pemilihan kamera di Windows ditangani `common/camera.py`: kandidat backend dan indeks diberi
skor berdasarkan resolusi dan frame rate terukur. Di laptop ini terpilih MSMF indeks 1
(640x480, 31 fps); DSHOW memberi 720p pada 15 fps, dan DSHOW indeks 0 adalah kamera virtual
yang gagal dibuka. Di mesin lain aturannya sama.

Pelatihan ada di `notebooks/hagrid_gesture_training.ipynb`, dijalankan di Colab T4: unduh dan
crop HaGRID, latih dua tahap, jalankan fusion gate, ekspor ONNX, lalu cek paritas numerik.
Hasil ekspornya, `gesture_mobilenetv3.onnx` dan `model_meta.json`, ditaruh di `models/`.

## Berkas

| path | isi |
| :--- | :--- |
| `DESIGN.md` | keputusan desain, angka pengukuran, batasan, peta berkas |
| `common/preprocess.py` | aturan crop dan 42 fitur landmark, dipakai pelatihan dan runtime |
| `common/hagrid.py` | parsing anotasi HaGRID, map label, filter ukuran kotak, split per pengguna, balancing |
| `common/fsm.py` | debounce, histeresis, stop cepat, stop tanpa tangan, dead-time balik arah |
| `common/serial_link.py` | kirim satu byte idempoten dan heartbeat 100 ms |
| `common/camera.py` | pilih kamera dan backend berdasarkan resolusi serta fps terukur |
| `run_robot.py` | loop langsung: kamera, landmarker, crop, ONNX, FSM, serial |
| `scripts/` | `smoke_e2e.py`, `capture_audit.py`, `eval_audit.py` (audit dan metrik) |
| `notebooks/hagrid_gesture_training.ipynb` | pipeline pelatihan dan ekspor di Colab |
| `firmware/esp32_diff_drive_watchdog.ino` | penerima ESP32: PWM, dead-time balik 150 ms, watchdog 450 ms |
| `models/` | model ONNX 16.8 MB (`[batch,3,320,320]`, 6 logit), `model_meta.json`, `hand_landmarker.task`, `crops.csv` berisi 9.783 crop latih |
| `data/audit/` | 202 frame audit webcam dengan `metadata.csv` dan `eval.json` |
| `tests/` | `test_hagrid.py` dan `test_fsm.py` (stdlib saja), `eval_fixtures.py`, 19 crop fixture |

## Batasan

- Tautan serial COM11 115200 baud sudah teruji. Firmware, ambang, dan watchdog sudah
  diimplementasikan dan diuji unit, tetapi roda belum digerakkan oleh gestur.
- Split uji HaGRID yang terkunci (1.342 crop dari 894 pengguna) belum dinilai.
- Kelas `other` belum diaudit di webcam; angka 1.02% hanya dari validasi HaGRID.
- Penyaringan FSM untuk kesalahan akibat motion blur masih argumen desain dari keyakinan per
  frame, belum diukur pada video kontinu.

Data: HaGRID, A. Kapitanov dkk., WACV 2024, CC BY-SA 4.0 (arsip sampel
`cj-mills/hagrid-sample-120k-384p`).
