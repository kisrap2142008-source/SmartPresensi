"""
SmartPresensi - db.py
=====================
File ini sengaja tidak digunakan karena aplikasi SmartPresensi
bekerja sepenuhnya di memori (in-memory processing).

Tidak ada database yang diperlukan karena:
- File fingerprint diproses sementara tanpa disimpan ke disk.
- Hasil rekap ditampilkan langsung ke browser.
- Tidak ada riwayat atau akun pengguna.

Jika di masa depan Anda ingin menambahkan penyimpanan (misalnya
menyimpan riwayat rekap), Anda dapat menggunakan file ini sebagai
titik awal dengan SQLite + Flask-SQLAlchemy.

Contoh struktur yang bisa dikembangkan:
---------------------------------------
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

class RiwayatRekap(db.Model):
    id          = db.Column(db.Integer, primary_key=True)
    tanggal_upload = db.Column(db.DateTime)
    nama_file   = db.Column(db.String(200))
    total_pegawai = db.Column(db.Integer)
    total_menit   = db.Column(db.Integer)
"""

# Tidak ada kode aktif di file ini.
# db.py hanya disertakan sesuai permintaan struktur project.
