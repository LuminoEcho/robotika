# Modul 4 - Dashboard Blynk: PWM, Sakelar, dan Telemetri RPM

`imclab_Blynk_kelas.ino` memetakan slider PWM ke V2, sakelar ON/OFF ke V3, dan
mengirim duty aktif ke V1 serta RPM sensor optik ke V0 setiap detik lewat BlynkTimer.

- Laporan: `Laporan_Riset_Modul_4_Dashboard_Blynk.docx` / `.pdf`
- Gambar: `gambar/rpm_vs_duty.png`
- Sebelum mengunggah: salin `secrets.example.h` menjadi `secrets.h`, isi token Blynk, template, SSID, dan sandi WiFi
- Sensor RPM: GPIO 13, `INPUT_PULLUP`, interupsi `FALLING`, piringan 2 lubang
