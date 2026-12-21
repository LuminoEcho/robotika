# Modul 5 - Pembaruan Firmware Over-The-Air Berbasis Blynk

`imclab_ota_update.ino` menerima URL berkas `.bin` dari Blynk lewat
`InternalPinOTA`, mengunduhnya dengan HTTPClient, menuliskannya ke partisi yang
tidak aktif, memverifikasi, lalu restart. Semua kegagalan dibatalkan sebelum
partisi aktif tersentuh.

- Laporan: `Laporan_Riset_Modul_5_OTA_Blynk.docx` / `.pdf`
- Sebelum mengunggah: salin `secrets.example.h` menjadi `secrets.h` lalu isi nilainya
- Mengirim update: Arduino IDE, Sketch > Export Compiled Binary, unggah `.bin` di Blynk.Air
- Skema partisi: Default 4MB with spiffs (ota_0 dan ota_1)
