# AI Clipper V1

Web MVP: upload video / URL yang didukung yt-dlp -> ambil frame berkala -> Gemini menilai momen -> FFmpeg membuat klip MP4.

## Yang dibutuhkan
- Komputer/server Linux atau Windows yang punya Python 3.10+
- FFmpeg + ffprobe terpasang dan tersedia di PATH
- Gemini API key dari Google AI Studio
- Koneksi internet pada server

## Menjalankan
1. Install FFmpeg di server dan pastikan `ffmpeg` serta `ffprobe` bisa dipanggil dari terminal.
2. Buat virtual environment (opsional), lalu:
   `pip install -r requirements.txt`
3. Jalankan:
   `uvicorn app:app --host 0.0.0.0 --port 8000`
4. Buka `http://IP-SERVER:8000` dari Chrome.

## Penting
- Ini starter MVP, belum layanan publik yang di-host.
- Jangan expose server tanpa autentikasi/rate limit. Jangan simpan API key di kode.
- Link hanya bekerja jika yt-dlp dapat mengaksesnya; tidak semua URL TikTok/YouTube dapat diunduh.
- Gunakan video yang kamu miliki atau punya izin. Aplikasi ini tidak menghapus hak cipta atau menjamin monetisasi.
- V1 menganalisis sampel frame tiap 2 detik. Ini bisa melewatkan gerakan singkat; hasil AI perlu dicek.
- Crop 9:16 versi awal memakai center crop sederhana; belum ada face/subject tracking.
- File sementara tersimpan di folder `work/`; hapus secara berkala.
