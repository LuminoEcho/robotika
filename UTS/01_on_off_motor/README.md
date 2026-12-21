# Modul 1 - Kontrol ON/OFF Motor DC

`on_off_Motor.ino` menyalakan motor pada duty tetap 225 lewat karakter serial `1`
kemudian mematikannya dengan `0`. LED di GPIO 2 mengikuti perintah yang sama.

- Laporan: `Laporan_Riset_Modul_1_Kontrol_OnOff_Motor.docx` / `.pdf`
- Pin: IN1 GPIO 27, IN2 GPIO 26, ENA GPIO 12 (LEDC channel 0), LED GPIO 2
- Menjalankan: unggah sketch dari Arduino IDE, buka Serial Monitor 115200, kirim `1` atau `0`
