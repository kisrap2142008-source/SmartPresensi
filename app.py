"""
SmartPresensi — Sistem Presensi Digital Pesantren
==================================================
File   : app.py
Versi  : 4.0 — Clean Edition
"""

from flask import Flask, render_template_string, request, jsonify
import pandas as pd
import io, re, csv
from datetime import datetime, time, timedelta

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 64 * 1024 * 1024  # 64 MB

SHIFT_RANGES = [
    (5,  9,  "Shift Pagi",  time(7,  0)),
    (13, 16, "Shift Sore",  time(14, 0)),
    (20, 23, "Shift Malam", time(21, 0)),
]

JAM_STANDAR_NON_SHIFT = time(7, 30)
MAX_TERLAMBAT_MENIT   = 600

DATE_PAT = re.compile(r'^(\d{1,2})\s+(Mon|Tue|Wed|Thu|Fri|Sat|Sun)$')
TIME_CELL_PAT = re.compile(
    r'^(\d{1,2})[:\.](\d{2})\s*-\s*(\d{1,2})[:\.](\d{2})$'
)
EMPLOYEE_MARKERS = {'ASN', 'NON ASN'}


def parse_sel_waktu(sel: str) -> tuple[time | None, time | None]:
    if not sel or not isinstance(sel, str):
        return None, None
    sel = sel.strip()
    if not sel:
        return None, None
    m = TIME_CELL_PAT.match(sel)
    if not m:
        return None, None
    try:
        h_in,  m_in  = int(m.group(1)), int(m.group(2))
        h_out, m_out = int(m.group(3)), int(m.group(4))
        if not (0 <= h_in  <= 23 and 0 <= m_in  <= 59):
            return None, None
        if not (0 <= h_out <= 23 and 0 <= m_out <= 59):
            return None, None
        return time(h_in, m_in), time(h_out, m_out)
    except (ValueError, TypeError):
        return None, None


def deteksi_shift(jam_masuk: time) -> tuple[str, time]:
    jam = jam_masuk.hour
    for (batas_bawah, batas_atas, nama_shift, jam_standar) in SHIFT_RANGES:
        if batas_bawah <= jam <= batas_atas:
            return nama_shift, jam_standar
    return "Non-Shift", JAM_STANDAR_NON_SHIFT


def hitung_selisih_menit(jam_masuk: time, jam_standar: time, nama_shift: str) -> int:
    if nama_shift == "Shift Malam":
        if jam_masuk.hour < 12:
            return -1
        base_date = datetime(2000, 1, 1)
        dt_masuk   = datetime.combine(base_date, jam_masuk)
        dt_standar = datetime.combine(base_date, jam_standar)
        selisih_menit = int((dt_masuk - dt_standar).total_seconds() / 60)
    else:
        menit_masuk   = jam_masuk.hour  * 60 + jam_masuk.minute
        menit_standar = jam_standar.hour * 60 + jam_standar.minute
        selisih_menit = menit_masuk - menit_standar

    if selisih_menit < 0:
        return 0
    if selisih_menit > MAX_TERLAMBAT_MENIT:
        return -1
    return selisih_menit


def parse_timetable(csv_text: str, tahun: str, bulan: str) -> list[dict]:
    reader   = csv.reader(io.StringIO(csv_text))
    all_rows = list(reader)

    def parse_date_row(row):
        mapping = {}
        for idx, cell in enumerate(row):
            m = DATE_PAT.match(cell.strip())
            if m:
                mapping[idx] = (int(m.group(1)), m.group(2))
        return mapping

    results      = []
    current_nama = None
    i = 0

    while i < len(all_rows):
        row = all_rows[i]
        if len(row) > 14 and row[2].strip() in EMPLOYEE_MARKERS:
            raw = row[14].strip().replace('\n', ' ').replace('\r', '')
            current_nama = ' '.join(raw.split())
            i += 1
            continue
        date_map = parse_date_row(row)
        if date_map and current_nama:
            if i + 1 < len(all_rows):
                t_row = all_rows[i + 1]
                for col_idx, (day, wday) in date_map.items():
                    if col_idx < len(t_row):
                        cel = t_row[col_idx].strip()
                        jam_in, jam_out = parse_sel_waktu(cel)
                        if jam_in is not None:
                            results.append({
                                'nama':       current_nama,
                                'hari':       wday,
                                'tanggal':    f'{day:02d}-{bulan}-{tahun}',
                                'jam_masuk':  jam_in,
                                'jam_pulang': jam_out,
                            })
            i += 2
            continue
        i += 1

    return [r for r in results if r['nama']]


def baca_file_timetable(file_bytes: bytes, ext: str) -> list[dict]:
    if ext in ('xls', 'xlsx'):
        try:
            engine  = 'xlrd' if ext == 'xls' else 'openpyxl'
            df_raw  = pd.read_excel(io.BytesIO(file_bytes), header=None, engine=engine, dtype=str)
        except Exception:
            df_raw  = pd.read_excel(io.BytesIO(file_bytes), header=None, dtype=str)
        buf = io.StringIO()
        df_raw.to_csv(buf, index=False, header=False)
        csv_text = buf.getvalue()
    else:
        csv_text = file_bytes.decode('utf-8', errors='replace')

    tahun = str(datetime.now().year)
    bulan = f'{datetime.now().month:02d}'
    m = re.search(r'(\d{4})-(\d{2})-\d{2}', csv_text[:500])
    if m:
        tahun, bulan = m.group(1), m.group(2)

    return parse_timetable(csv_text, tahun, bulan)


def normalkan_kolom(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [str(c).strip().lower() for c in df.columns]
    aliases = {
        "nama":       ["nama","name","pegawai","karyawan","employee"],
        "tanggal":    ["tanggal","date","tgl","hari"],
        "jam_masuk":  ["jam masuk","jam_masuk","check in","checkin","masuk","in","time in","clock in"],
        "jam_pulang": ["jam pulang","jam_pulang","check out","checkout","pulang","out","time out","clock out"],
    }
    rmap = {}
    for std, vlist in aliases.items():
        for col in df.columns:
            if col in vlist and col != std:
                rmap[col] = std
                break
    df.rename(columns=rmap, inplace=True)
    return df


def parse_time_generic(val) -> time | None:
    if val is None:
        return None
    try:
        if pd.isna(val):
            return None
    except Exception:
        pass
    if isinstance(val, time):
        return val
    if isinstance(val, datetime):
        return val.time()
    for fmt in ('%H:%M:%S', '%H:%M', '%I:%M %p', '%H.%M'):
        try:
            return datetime.strptime(str(val).strip(), fmt).time()
        except ValueError:
            continue
    m = re.match(r'^(\d{1,2})[:\.](\d{2})', str(val).strip())
    if m:
        try:
            return time(int(m.group(1)), int(m.group(2)))
        except ValueError:
            pass
    return None


def rekap_keterlambatan(records: list[dict]) -> tuple[list[dict], list[dict]]:
    rekap_dict: dict[str, dict] = {}
    detail_list: list[dict]     = []

    for rec in records:
        nama = str(rec.get('nama', '')).strip()
        if not nama or nama.lower() in ('nan', '', 'none'):
            continue

        raw_masuk = rec.get('jam_masuk')
        jam_masuk = raw_masuk if isinstance(raw_masuk, time) else parse_time_generic(raw_masuk)
        if jam_masuk is None:
            continue

        tanggal = rec.get('tanggal', '')
        if isinstance(tanggal, datetime):
            tanggal = tanggal.strftime('%d-%m-%Y')
        else:
            tanggal = str(tanggal).strip()

        hari = rec.get('hari', '')
        nama_shift, jam_standar = deteksi_shift(jam_masuk)
        selisih = hitung_selisih_menit(jam_masuk, jam_standar, nama_shift)

        if selisih == -1:
            continue

        if selisih > 0:
            if nama not in rekap_dict:
                rekap_dict[nama] = {'tipe': nama_shift, 'jumlah': 0, 'total_menit': 0}
            rekap_dict[nama]['jumlah']      += 1
            rekap_dict[nama]['total_menit'] += selisih
            detail_list.append({
                'nama':       nama,
                'tanggal':    tanggal,
                'hari':       hari,
                'jam_masuk':  jam_masuk.strftime('%H:%M'),
                'seharusnya': jam_standar.strftime('%H:%M'),
                'shift':      nama_shift,
                'selisih':    selisih,
            })

    rekap_list = [{'nama': k, **v} for k, v in rekap_dict.items()]
    rekap_list.sort(key=lambda x: (-x['jumlah'], -x['total_menit']))
    detail_list.sort(key=lambda x: (x['nama'], x['tanggal']))
    return rekap_list, detail_list


def fmt_menit(menit: int) -> str:
    if menit < 60:
        return f"{menit} menit"
    jam  = menit // 60
    sisa = menit % 60
    if sisa == 0:
        return f"{jam} jam"
    return f"{jam} jam {sisa} menit"


HTML = r"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1.0"/>
<title>SmartPresensi</title>
<link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet"/>
<link href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.css" rel="stylesheet"/>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&display=swap" rel="stylesheet"/>
<style>
:root{
  --bg:#0d1117; --surface:#161b22; --card:#1c2333; --border:#30363d;
  --blue:#388bfd; --blue-dk:#1f6feb; --green:#3fb950; --yellow:#d29922;
  --red:#f85149; --orange:#db6d28; --purple:#8957e5; --cyan:#39c5cf;
  --t1:#e6edf3; --t2:#8b949e; --t3:#484f58;
  --r:10px; --r2:7px;
}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-behavior:smooth}
body{font-family:'Inter',sans-serif;background:var(--bg);color:var(--t1);min-height:100vh}

/* TOPBAR */
.topbar{
  background:rgba(22,27,34,.97);
  border-bottom:1px solid var(--border);
  padding:0 20px; height:52px;
  display:flex; align-items:center;
  position:sticky; top:0; z-index:100;
}
.brand{display:flex;align-items:center;gap:10px}
.brand-logo{
  width:30px;height:30px;border-radius:8px;
  background:linear-gradient(135deg,var(--blue-dk),var(--purple));
  display:flex;align-items:center;justify-content:center;font-size:14px;flex-shrink:0
}
.brand-name{font-weight:700;font-size:.92rem;color:var(--t1)}
.brand-sub{font-size:.63rem;color:var(--t3)}

/* LAYOUT */
.wrap{max-width:1100px;margin:0 auto;padding:28px 16px 72px}

/* HERO */
.hero{text-align:center;margin-bottom:32px}
.hero h1{
  font-size:clamp(1.3rem,3.5vw,2rem);font-weight:700;
  background:linear-gradient(135deg,#e6edf3,#79c0ff);
  -webkit-background-clip:text;-webkit-text-fill-color:transparent
}
.hero p{color:var(--t2);font-size:.85rem;margin-top:6px}

/* CARD */
.card-d{background:var(--card);border:1px solid var(--border);border-radius:var(--r)}
.card-hd{padding:13px 16px;border-bottom:1px solid var(--border);display:flex;align-items:center;gap:9px}
.card-hd-ico{width:26px;height:26px;border-radius:6px;display:flex;align-items:center;justify-content:center;font-size:13px;flex-shrink:0}
.card-hd h5{font-size:.8rem;font-weight:600;margin:0}
.card-hd small{font-size:.67rem;color:var(--t3)}

/* UPLOAD */
.dz{
  border:1.5px dashed var(--border);border-radius:var(--r);
  padding:32px 16px;text-align:center;cursor:pointer;
  position:relative;transition:all .2s;background:rgba(255,255,255,.01)
}
.dz:hover,.dz.drag{border-color:var(--blue);background:rgba(56,139,253,.04)}
.dz.ok{border-color:var(--green);border-style:solid}
.dz-ico{
  width:48px;height:48px;border-radius:12px;
  background:rgba(56,139,253,.1);color:var(--blue);
  display:flex;align-items:center;justify-content:center;font-size:20px;
  margin:0 auto 10px;transition:transform .2s
}
.dz:hover .dz-ico{transform:translateY(-3px)}
.dz h6{font-size:.85rem;font-weight:600;margin-bottom:3px}
.dz p{font-size:.73rem;color:var(--t3);margin:0}
input[type=file]{position:absolute;inset:0;opacity:0;cursor:pointer}
.fi-ok{
  display:none;align-items:center;gap:8px;
  background:rgba(63,185,80,.08);border:1px solid rgba(63,185,80,.2);
  border-radius:7px;padding:7px 12px;margin-top:10px;font-size:.76rem
}
.fi-ok.show{display:flex}
.err{
  display:none;align-items:flex-start;gap:7px;
  background:rgba(248,81,73,.08);border:1px solid rgba(248,81,73,.25);
  border-radius:7px;padding:9px 13px;margin-top:9px;
  font-size:.78rem;color:#ff7b72
}
.prog{display:none;margin-top:11px}
.prog-bar{
  height:2px;border-radius:1px;
  background:linear-gradient(90deg,var(--blue-dk),var(--cyan),var(--purple));
  background-size:200% 100%;animation:slide 1.5s linear infinite
}
@keyframes slide{0%{background-position:200% 0}100%{background-position:-200% 0}}
.prog-txt{font-size:.71rem;color:var(--t2);display:flex;align-items:center;gap:6px;margin-top:5px}

/* BUTTON */
.btn-main{
  width:100%;padding:11px;margin-top:14px;
  background:linear-gradient(135deg,var(--blue-dk),var(--blue));
  border:none;border-radius:var(--r2);color:#fff;
  font-size:.86rem;font-weight:600;cursor:pointer;transition:all .2s;
  font-family:'Inter',sans-serif
}
.btn-main:hover{box-shadow:0 4px 16px rgba(56,139,253,.3);transform:translateY(-1px)}
.btn-main:disabled{opacity:.4;cursor:not-allowed;transform:none;box-shadow:none}

/* RULES */
.rules-g{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.rule-item{background:rgba(255,255,255,.02);border:1px solid var(--border);border-radius:var(--r2);padding:10px 12px}
.rule-lbl{font-size:.62rem;text-transform:uppercase;letter-spacing:1px;color:var(--t3);margin-bottom:4px}
.rule-val{font-family:'JetBrains Mono',monospace;font-size:.78rem;color:#79c0ff;font-weight:600}
.rule-sub{font-size:.67rem;color:var(--t2);margin-top:2px}
.info-note{
  padding:9px 12px;background:rgba(255,255,255,.02);
  border:1px solid var(--border);border-radius:var(--r2);
  font-size:.7rem;color:var(--t3);margin-top:10px;line-height:1.65
}

/* STAT */
.stat-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px;margin-bottom:16px}
.stat{
  background:var(--card);border:1px solid var(--border);
  border-radius:var(--r);padding:16px 18px;
  position:relative;overflow:hidden;transition:all .2s
}
.stat::before{content:'';position:absolute;top:0;left:0;right:0;height:2px}
.stat.c-b::before{background:linear-gradient(90deg,var(--blue-dk),var(--cyan))}
.stat.c-r::before{background:linear-gradient(90deg,var(--red),var(--orange))}
.stat.c-y::before{background:linear-gradient(90deg,var(--yellow),var(--green))}
.stat.c-p::before{background:linear-gradient(90deg,var(--purple),var(--blue))}
.stat:hover{border-color:rgba(56,139,253,.3);transform:translateY(-2px)}
.stat-lbl{font-size:.62rem;font-weight:600;text-transform:uppercase;letter-spacing:.9px;color:var(--t3);margin-bottom:5px}
.stat-val{font-family:'JetBrains Mono',monospace;font-size:1.65rem;font-weight:700;line-height:1}
.stat.c-b .stat-val{color:#79c0ff}
.stat.c-r .stat-val{color:#ff7b72}
.stat.c-y .stat-val{color:#e3b341}
.stat.c-p .stat-val{color:#d2a8ff}
.stat-sub{font-size:.65rem;color:var(--t3);margin-top:3px}

/* TABS */
.tab-nav{display:flex;gap:3px;background:rgba(255,255,255,.03);border-radius:7px;padding:3px}
.tab-btn{
  flex:1;padding:6px 12px;background:transparent;border:none;
  border-radius:5px;cursor:pointer;font-size:.73rem;font-weight:600;
  color:var(--t3);transition:all .2s;font-family:'Inter',sans-serif
}
.tab-btn.on{background:var(--card);color:var(--t1);box-shadow:0 1px 6px rgba(0,0,0,.4)}
.tab-pane{display:none}
.tab-pane.on{display:block}

/* TABLE */
.tbl{width:100%;border-collapse:collapse;font-size:.79rem}
.tbl thead tr{background:rgba(255,255,255,.03);border-bottom:1px solid var(--border)}
.tbl thead th{
  padding:9px 13px;font-size:.63rem;font-weight:600;
  text-transform:uppercase;letter-spacing:.8px;color:var(--t3);
  white-space:nowrap;position:sticky;top:0;background:var(--card)
}
.tbl tbody tr{border-bottom:1px solid rgba(255,255,255,.035);transition:background .12s}
.tbl tbody tr:nth-child(even){background:rgba(255,255,255,.015)}
.tbl tbody tr:hover{background:rgba(56,139,253,.07)!important}
.tbl tbody td{padding:10px 13px;vertical-align:middle}
.tbl tbody tr:last-child{border-bottom:none}

/* RANK */
.rk{width:25px;height:25px;border-radius:6px;font-size:.73rem;font-weight:700;font-family:'JetBrains Mono',monospace;display:inline-flex;align-items:center;justify-content:center}
.rk-1{background:rgba(210,153,34,.18);color:#e3b341}
.rk-2{background:rgba(139,148,158,.12);color:#8b949e}
.rk-3{background:rgba(219,109,40,.15);color:#db6d28}
.rk-n{background:rgba(255,255,255,.05);color:var(--t3)}

/* BADGES */
.badge-shift{display:inline-block;padding:2px 8px;border-radius:100px;font-size:.67rem;font-weight:600;border:1px solid transparent}
.sh-pagi {background:rgba(56,139,253,.12);color:#79c0ff;border-color:rgba(56,139,253,.22)}
.sh-sore {background:rgba(57,197,207,.1);color:#56d4dc;border-color:rgba(57,197,207,.2)}
.sh-malam{background:rgba(137,87,229,.12);color:#d2a8ff;border-color:rgba(137,87,229,.22)}
.sh-non  {background:rgba(139,148,158,.1);color:#8b949e;border-color:rgba(139,148,158,.2)}
.badge-n{display:inline-block;padding:2px 8px;border-radius:100px;font-size:.67rem;font-weight:600;border:1px solid transparent}
.bn-red{background:rgba(248,81,73,.1);color:#ff7b72;border-color:rgba(248,81,73,.2)}
.bn-yel{background:rgba(210,153,34,.1);color:#e3b341;border-color:rgba(210,153,34,.2)}
.bn-grn{background:rgba(63,185,80,.1);color:#56d364;border-color:rgba(63,185,80,.2)}

/* MINI BAR */
.mbar-wrap{display:flex;align-items:center;gap:6px}
.mbar{height:5px;border-radius:3px;min-width:3px;background:linear-gradient(90deg,var(--blue-dk),var(--cyan));transition:width .8s ease}

/* TABLE FOOTER */
.tbl-foot{
  padding:8px 14px;border-top:1px solid var(--border);
  display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:7px
}
.tbl-foot span{font-size:.68rem;color:var(--t3)}
.btn-exp{
  background:rgba(56,139,253,.08);border:1px solid rgba(56,139,253,.2);
  border-radius:6px;padding:4px 11px;font-size:.68rem;color:#79c0ff;
  cursor:pointer;font-weight:600;transition:all .2s;font-family:'Inter',sans-serif
}
.btn-exp:hover{background:rgba(56,139,253,.18)}
.row-warn td:first-child{border-left:3px solid var(--red)}

/* SCROLLBAR */
::-webkit-scrollbar{width:5px;height:5px}
::-webkit-scrollbar-track{background:var(--bg)}
::-webkit-scrollbar-thumb{background:var(--border);border-radius:3px}

/* FOOTER */
.footer{text-align:center;padding:16px;color:var(--t3);font-size:.65rem;border-top:1px solid var(--border)}

/* RESPONSIVE */
@media(max-width:576px){
  .rules-g{grid-template-columns:1fr}
  .topbar{padding:0 12px}
  .wrap{padding:18px 12px 56px}
  .stat-val{font-size:1.35rem}
  .tbl thead th,.tbl tbody td{padding:8px 10px}
  .card-hd{flex-wrap:wrap;gap:7px}
}
@media(max-width:400px){
  .hero h1{font-size:1.15rem}
  .btn-main{font-size:.8rem;padding:10px}
}
</style>
</head>
<body>

<header class="topbar">
  <div class="brand">
    <div class="brand-logo">&#9201;</div>
    <div>
      <div class="brand-name">SmartPresensi</div>
      <div class="brand-sub">Sistem Presensi Digital Pesantren</div>
    </div>
  </div>
</header>

<main class="wrap">

  <div class="hero">
    <h1>Rekap Keterlambatan Pegawai</h1>
    <p>Upload file fingerprint — sistem mendeteksi shift otomatis dan menghasilkan laporan instan.</p>
  </div>

  <div class="row g-3 mb-4">
    <div class="col-lg-7">
      <div class="card-d h-100">
        <div class="card-hd">
          <div class="card-hd-ico" style="background:rgba(56,139,253,.12);color:#79c0ff">
            <i class="bi bi-cloud-arrow-up-fill"></i>
          </div>
          <div>
            <h5>Import File Fingerprint</h5>
            <small>.xls &nbsp;•&nbsp; .xlsx &nbsp;•&nbsp; .csv &nbsp;|&nbsp; Maks 64 MB</small>
          </div>
        </div>
        <div class="p-3">
          <div class="dz" id="dz">
            <input type="file" id="fi" accept=".xls,.xlsx,.csv" onchange="onPick(this)"/>
            <div class="dz-ico"><i class="bi bi-file-earmark-spreadsheet-fill"></i></div>
            <h6>Drag &amp; drop atau klik untuk memilih</h6>
            <p>.xlsx &nbsp;•&nbsp; .xls &nbsp;•&nbsp; .csv</p>
          </div>
          <div class="fi-ok" id="fi-ok">
            <i class="bi bi-check-circle-fill" style="color:var(--green)"></i>
            <span id="fi-name" style="font-weight:500"></span>
            <span id="fi-size" style="color:var(--t3);margin-left:auto"></span>
          </div>
          <div class="err" id="err-box">
            <i class="bi bi-exclamation-triangle-fill" style="flex-shrink:0"></i>
            <span id="err-msg"></span>
          </div>
          <div class="prog" id="prog">
            <div class="prog-bar"></div>
            <div class="prog-txt">
              <div class="spinner-border spinner-border-sm text-primary" style="width:12px;height:12px" role="status"></div>
              Menganalisis data fingerprint&hellip;
            </div>
          </div>
          <button class="btn-main" id="btn-run" onclick="jalankan()">
            <i class="bi bi-play-fill me-1"></i>Mulai Analisis
          </button>
          <div class="info-note" style="margin-top:12px">
            <i class="bi bi-info-circle me-1" style="color:var(--blue)"></i>
            <strong style="color:var(--t2)">Format yang didukung:</strong><br>
            &#9654; <strong>Timetable Fingerprint</strong> — format "Staff's On-Duty/Off-Duty Timetable"<br>
            &#9654; <strong>Tabel Biasa</strong> — kolom: Nama, Tanggal, Jam Masuk
          </div>
        </div>
      </div>
    </div>

    <div class="col-lg-5">
      <div class="card-d h-100">
        <div class="card-hd">
          <div class="card-hd-ico" style="background:rgba(210,153,34,.12);color:var(--yellow)">
            <i class="bi bi-shield-check-fill"></i>
          </div>
          <div>
            <h5>Aturan Jam Kerja</h5>
            <small>Shift terdeteksi otomatis dari jam masuk</small>
          </div>
        </div>
        <div class="p-3">
          <div class="rules-g">
            <div class="rule-item">
              <div class="rule-lbl">Non-Shift</div>
              <div class="rule-val">07:30</div>
              <div class="rule-sub">jam masuk lain (default)</div>
            </div>
            <div class="rule-item">
              <div class="rule-lbl">Shift Pagi</div>
              <div class="rule-val">07:00</div>
              <div class="rule-sub">masuk 05:00–09:59</div>
            </div>
            <div class="rule-item">
              <div class="rule-lbl">Shift Sore</div>
              <div class="rule-val">14:00</div>
              <div class="rule-sub">masuk 13:00–16:59</div>
            </div>
            <div class="rule-item" style="grid-column:1/-1">
              <div class="rule-lbl">Shift Malam</div>
              <div class="rule-val">21:00</div>
              <div class="rule-sub">masuk 20:00–23:59</div>
            </div>
          </div>
          <div class="info-note">
            <i class="bi bi-lightbulb me-1" style="color:var(--yellow)"></i>
            Deteksi shift berdasarkan <strong>jam masuk aktual</strong> — tidak perlu mengatur nama pegawai secara manual.
          </div>
        </div>
      </div>
    </div>
  </div>

  <div id="hasil" style="display:none">
    <div class="stat-grid" id="stat-grid"></div>
    <div class="card-d">
      <div class="card-hd" style="justify-content:space-between;flex-wrap:wrap;gap:9px">
        <div style="display:flex;align-items:center;gap:9px">
          <div class="card-hd-ico" style="background:rgba(56,139,253,.12);color:#79c0ff">
            <i class="bi bi-table"></i>
          </div>
          <div>
            <h5>Laporan Keterlambatan</h5>
            <small id="laporan-sub">-</small>
          </div>
        </div>
        <div class="tab-nav">
          <button class="tab-btn on" onclick="pilihTab('rekap',this)">
            <i class="bi bi-bar-chart-steps me-1"></i>Rekap
          </button>
          <button class="tab-btn" onclick="pilihTab('detail',this)">
            <i class="bi bi-list-ul me-1"></i>Detail
          </button>
        </div>
      </div>

      <div class="tab-pane on" id="tp-rekap">
        <div style="overflow-x:auto;max-height:500px;overflow-y:auto">
          <table class="tbl">
            <thead><tr>
              <th style="width:44px">Rank</th>
              <th>Nama Pegawai</th>
              <th>Shift</th>
              <th>Kejadian</th>
              <th>Total Waktu</th>
              <th>Rata-rata</th>
              <th style="min-width:110px">Proporsi</th>
            </tr></thead>
            <tbody id="tb-rekap"></tbody>
          </table>
        </div>
      </div>

      <div class="tab-pane" id="tp-detail">
        <div style="overflow-x:auto;max-height:500px;overflow-y:auto">
          <table class="tbl">
            <thead><tr>
              <th>Nama</th>
              <th>Tanggal</th>
              <th>Hari</th>
              <th>Shift</th>
              <th>Jam Masuk</th>
              <th>Jadwal</th>
              <th>Terlambat</th>
            </tr></thead>
            <tbody id="tb-detail"></tbody>
          </table>
        </div>
      </div>

      <div class="tbl-foot">
        <span id="tbl-info">-</span>
        <button class="btn-exp" onclick="exportCSV()">
          <i class="bi bi-download me-1"></i>Export CSV
        </button>
      </div>
    </div>
  </div>

</main>

<footer class="footer">
  SmartPresensi &nbsp;&mdash;&nbsp; Sistem Presensi Digital Pesantren &nbsp;&bull;&nbsp; &copy; 2026
</footer>

<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
<script>
const dz = document.getElementById('dz');
dz.addEventListener('dragover',  e => { e.preventDefault(); dz.classList.add('drag'); });
dz.addEventListener('dragleave', ()  => dz.classList.remove('drag'));
dz.addEventListener('drop', e => {
  e.preventDefault(); dz.classList.remove('drag');
  const f = e.dataTransfer.files[0]; if (f) applyFile(f);
});

function onPick(el){ if (el.files[0]) applyFile(el.files[0]); }

function applyFile(f){
  document.getElementById('fi-name').textContent = f.name;
  document.getElementById('fi-size').textContent = fmtBytes(f.size);
  document.getElementById('fi-ok').classList.add('show');
  dz.classList.add('ok'); hideErr();
  const dt = new DataTransfer(); dt.items.add(f);
  document.getElementById('fi').files = dt.files;
}

function fmtBytes(b){
  if (b<1024) return b+' B';
  if (b<1048576) return (b/1024).toFixed(1)+' KB';
  return (b/1048576).toFixed(1)+' MB';
}

let REKAP = [], DETAIL = [];

async function jalankan(){
  const f = document.getElementById('fi').files[0];
  if (!f){ showErr('Pilih file terlebih dahulu.'); return; }
  hideErr(); setLoad(true);
  const fd = new FormData(); fd.append('file', f);
  try {
    const res  = await fetch('/proses', { method:'POST', body:fd });
    const data = await res.json();
    if (!res.ok || data.error){ showErr(data.error || 'Kesalahan server.'); return; }
    REKAP  = data.rekap;
    DETAIL = data.detail;
    tampilkan(data);
  } catch(e){
    showErr('Gagal menghubungi server: ' + e.message);
  } finally {
    setLoad(false);
  }
}

function tampilkan(d){
  const { rekap, detail, total_kejadian, total_menit_str,
          total_menit_raw, total_pegawai, rata_str, format_file } = d;
  const maxJ = rekap.length ? rekap[0].jumlah : 1;

  document.getElementById('stat-grid').innerHTML = `
    <div class="stat c-b">
      <div class="stat-lbl"><i class="bi bi-people-fill me-1"></i>Pegawai Terlambat</div>
      <div class="stat-val">${rekap.length}</div>
      <div class="stat-sub">dari ${total_pegawai} terdeteksi</div>
    </div>
    <div class="stat c-r">
      <div class="stat-lbl"><i class="bi bi-exclamation-circle-fill me-1"></i>Total Kejadian</div>
      <div class="stat-val">${total_kejadian}</div>
      <div class="stat-sub">keterlambatan tercatat</div>
    </div>
    <div class="stat c-y">
      <div class="stat-lbl"><i class="bi bi-clock-fill me-1"></i>Total Waktu Terlambat</div>
      <div class="stat-val" style="font-size:1.2rem">${total_menit_str}</div>
      <div class="stat-sub">${total_menit_raw} menit total</div>
    </div>
    <div class="stat c-p">
      <div class="stat-lbl"><i class="bi bi-graph-up me-1"></i>Rata-rata per Kejadian</div>
      <div class="stat-val" style="font-size:1.2rem">${rata_str}</div>
      <div class="stat-sub">per keterlambatan</div>
    </div>`;

  const tbr = document.getElementById('tb-rekap'); tbr.innerHTML = '';
  rekap.forEach((row, i) => {
    const rcls = i===0?'rk-1':i===1?'rk-2':i===2?'rk-3':'rk-n';
    const rico = i===0?'&#129351;':i===1?'&#129352;':i===2?'&#129353;':(i+1);
    const pct  = Math.max(3, Math.round(row.jumlah / maxJ * 100));
    const rata = row.jumlah > 0 ? Math.round(row.total_menit / row.jumlah) : 0;
    const rataStr = row.rata_fmt || rata + ' mnt';
    const warnCls = rata > 60 ? 'row-warn' : '';
    const sTipe = row.tipe.toLowerCase();
    const sCls  = sTipe.includes('pagi') ? 'sh-pagi' : sTipe.includes('sore') ? 'sh-sore' : sTipe.includes('malam') ? 'sh-malam' : 'sh-non';
    tbr.innerHTML += `<tr class="${warnCls}">
      <td><span class="rk ${rcls}">${rico}</span></td>
      <td style="font-weight:600">${row.nama}</td>
      <td><span class="badge-shift ${sCls}">${row.tipe}</span></td>
      <td><span class="badge-n bn-red">${row.jumlah}&times;</span></td>
      <td style="font-family:'JetBrains Mono',monospace;font-size:.76rem">${row.total_fmt}</td>
      <td>${rata > 60 ? `<span class="badge-n bn-red">${rataStr}</span>` : rata > 30 ? `<span class="badge-n bn-yel">${rataStr}</span>` : `<span class="badge-n bn-grn">${rataStr}</span>`}</td>
      <td><div class="mbar-wrap"><div class="mbar" style="width:${pct}%"></div><span style="font-size:.65rem;color:var(--t3)">${row.jumlah}</span></div></td>
    </tr>`;
  });

  const tbd = document.getElementById('tb-detail'); tbd.innerHTML = '';
  const dayID = {Mon:'Senin',Tue:'Selasa',Wed:'Rabu',Thu:'Kamis',Fri:'Jumat',Sat:'Sabtu',Sun:'Minggu'};
  detail.forEach(d => {
    const sTipe = d.shift.toLowerCase();
    const sCls  = sTipe.includes('pagi') ? 'sh-pagi' : sTipe.includes('sore') ? 'sh-sore' : sTipe.includes('malam') ? 'sh-malam' : 'sh-non';
    tbd.innerHTML += `<tr>
      <td style="font-weight:500">${d.nama}</td>
      <td style="font-family:'JetBrains Mono',monospace;font-size:.75rem;color:var(--t2)">${d.tanggal}</td>
      <td><span style="font-size:.73rem;color:var(--t2)">${dayID[d.hari]||d.hari||'—'}</span></td>
      <td><span class="badge-shift ${sCls}">${d.shift}</span></td>
      <td style="font-family:'JetBrains Mono',monospace;font-size:.78rem">${d.jam_masuk}</td>
      <td style="font-family:'JetBrains Mono',monospace;font-size:.78rem;color:var(--t3)">${d.seharusnya}</td>
      <td><span class="badge-n ${d.selisih>60?'bn-red':d.selisih>30?'bn-yel':'bn-grn'}">+${d.selisih} mnt</span></td>
    </tr>`;
  });

  document.getElementById('laporan-sub').textContent = `${rekap.length} pegawai • ${total_kejadian} kejadian • ${format_file}`;
  document.getElementById('tbl-info').textContent = `${rekap.length} pegawai terlambat • ${detail.length} kejadian detail`;
  document.getElementById('hasil').style.display = 'block';
  document.getElementById('hasil').scrollIntoView({ behavior:'smooth', block:'start' });
}

function pilihTab(nama, btn){
  document.querySelectorAll('.tab-pane').forEach(e => e.classList.remove('on'));
  document.querySelectorAll('.tab-btn').forEach(e  => e.classList.remove('on'));
  document.getElementById('tp-' + nama).classList.add('on');
  btn.classList.add('on');
}

function exportCSV(){
  if (!REKAP.length) return;
  const header = ['Rank','Nama','Tipe Shift','Jumlah Terlambat','Total Menit','Rata-rata Menit'];
  const rows   = REKAP.map((r,i) => [i+1, `"${r.nama}"`, r.tipe, r.jumlah, r.total_menit, r.jumlah > 0 ? Math.round(r.total_menit / r.jumlah) : 0]);
  const csv    = [header, ...rows].map(r => r.join(',')).join('\n');
  const blob   = new Blob(['\uFEFF' + csv], { type:'text/csv;charset=utf-8' });
  const a      = document.createElement('a');
  a.href       = URL.createObjectURL(blob);
  a.download   = 'SmartPresensi_Rekap.csv';
  a.click();
}

function setLoad(on){
  document.getElementById('prog').style.display = on ? 'block' : 'none';
  document.getElementById('btn-run').disabled   = on;
  document.getElementById('btn-run').innerHTML  = on
    ? '<i class="bi bi-hourglass-split me-1"></i>Memproses\u2026'
    : '<i class="bi bi-play-fill me-1"></i>Mulai Analisis';
}
function showErr(m){ document.getElementById('err-msg').textContent = m; document.getElementById('err-box').style.display = 'flex'; }
function hideErr(){ document.getElementById('err-box').style.display = 'none'; }
</script>
</body>
</html>"""


@app.route('/')
def index():
    return render_template_string(HTML)


@app.route('/proses', methods=['POST'])
def proses():
    if 'file' not in request.files:
        return jsonify({'error': 'Tidak ada file yang dikirim.'}), 400
    file = request.files['file']
    if not file.filename:
        return jsonify({'error': 'Nama file kosong.'}), 400
    ext = file.filename.rsplit('.', 1)[-1].lower() if '.' in file.filename else ''
    if ext not in ('xls', 'xlsx', 'csv'):
        return jsonify({'error': f'Format ".{ext}" tidak didukung. Gunakan .xls, .xlsx, atau .csv.'}), 400
    try:
        file_bytes = file.read()
    except Exception as e:
        return jsonify({'error': f'Gagal membaca file: {e}'}), 400

    records      = []
    format_label = ''

    try:
        if ext in ('xls', 'xlsx'):
            engine = 'xlrd' if ext == 'xls' else 'openpyxl'
            df_sniff = pd.read_excel(io.BytesIO(file_bytes), header=None, engine=engine, dtype=str, nrows=3)
            header_txt = ' '.join(str(v) for v in df_sniff.values.flatten()).lower()
        else:
            header_txt = file_bytes.decode('utf-8', errors='replace')[:300].lower()
        is_timetable = any(k in header_txt for k in ('timetable', 'on-duty', 'off-duty'))
    except Exception:
        is_timetable = False

    try:
        if is_timetable:
            records      = baca_file_timetable(file_bytes, ext)
            format_label = f'Timetable Fingerprint • {len(records)} absensi terbaca'
            total_pegawai = len(set(r['nama'] for r in records))
            if not records:
                return jsonify({'error': 'Format timetable terdeteksi, tetapi tidak ada data jam absensi. Pastikan sel berisi format HH.MM-HH.MM (contoh: 07.25-15.41).'}), 400
        else:
            if ext == 'csv':
                df = pd.read_csv(io.BytesIO(file_bytes), dtype=str)
            else:
                engine = 'xlrd' if ext == 'xls' else 'openpyxl'
                df     = pd.read_excel(io.BytesIO(file_bytes), dtype=str, engine=engine)
            df = normalkan_kolom(df)
            missing = [k for k in ['nama', 'jam_masuk'] if k not in df.columns]
            if missing:
                return jsonify({'error': f'Kolom tidak ditemukan: {", ".join(missing)}. Kolom tersedia: {", ".join(df.columns.tolist())}.'}), 400
            records       = df.to_dict('records')
            format_label  = f'Tabel Biasa • {len(records)} baris'
            total_pegawai = df['nama'].nunique() if 'nama' in df.columns else 0
    except Exception as e:
        return jsonify({'error': f'Gagal memproses file: {e}'}), 500

    try:
        rekap, detail = rekap_keterlambatan(records)
    except Exception as e:
        return jsonify({'error': f'Gagal menghitung keterlambatan: {e}'}), 500

    total_kejadian  = sum(r['jumlah'] for r in rekap)
    total_menit_raw = sum(r['total_menit'] for r in rekap)
    rata_raw        = round(total_menit_raw / total_kejadian) if total_kejadian else 0

    for r in rekap:
        r['total_fmt'] = fmt_menit(r['total_menit'])
        r['rata_fmt']  = fmt_menit(round(r['total_menit'] / r['jumlah'])) if r['jumlah'] else '0 menit'

    return jsonify({
        'rekap':           rekap,
        'detail':          detail,
        'total_kejadian':  total_kejadian,
        'total_menit_raw': total_menit_raw,
        'total_menit_str': fmt_menit(total_menit_raw),
        'rata_str':        fmt_menit(rata_raw),
        'total_pegawai':   total_pegawai,
        'format_file':     format_label,
    })


if __name__ == '__main__':
    app.run(debug=True)