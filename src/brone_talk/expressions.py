"""Ekspresi wajah Bron, disinkronkan dengan dokumen tim GUI "Daftar Ekspresi Wajah Robot" (29 Nov 2026).

Sembilan ekspresi BroneGUI dan siapa yang memicunya:

| Nama GUI            | Arti                         | Dipicu oleh                                                    |
|---------------------|------------------------------|----------------------------------------------------------------|
| idle                | netral / standby             | jawaban datar, dan otomatis setelah selesai bicara             |
| confused            | berpikir / bingung           | GUI otomatis saat stage "llm" start; ucapan tidak dipahami     |
| happy               | senang / ramah               | sapaan dan jawaban informasi biasa                             |
| happier             | sangat senang / gembira      | pujian, kabar gembira pengunjung, hiburan                      |
| happier_transisi    | transisi senang              | animasi GUI (on hold), tidak dikirim mesin jawaban             |
| sad                 | sedih / minta maaf           | permintaan maaf, info tidak ada, empati, diejek                |
| cry                 | menangis / sedih mendalam    | teguran keras, rasa bersalah mendalam                          |
| shock               | kaget                        | fakta mencengangkan, kabar mengagetkan, kejutan tiba-tiba      |
| timeout             | error / hang                 | LLM gagal atau time-out (bersama stage "error" state "llm")    |

Nama lama ("neutral", "excited", ...) tetap diterima dan dipetakan ke nama GUI di atas.
"""

from __future__ import annotations

from typing import Any

IDLE = "idle"
CONFUSED = "confused"
HAPPY = "happy"
HAPPIER = "happier"
HAPPIER_TRANSISI = "happier_transisi"
SAD = "sad"
CRY = "cry"
SHOCK = "shock"
TIMEOUT = "timeout"

ALL = (IDLE, CONFUSED, HAPPY, HAPPIER, HAPPIER_TRANSISI, SAD, CRY, SHOCK, TIMEOUT)

# Boleh dipilih LLM dan kb/smalltalk.yaml untuk jawaban yang diucapkan.
# timeout dan happier_transisi hanya dipicu sistem / GUI.
SPOKEN = (IDLE, HAPPY, HAPPIER, SAD, CRY, SHOCK, CONFUSED)

ALIASES = {
    "neutral": IDLE, "netral": IDLE, "standby": IDLE,
    "thinking": CONFUSED, "berpikir": CONFUSED, "bingung": CONFUSED,
    "senang": HAPPY, "ramah": HAPPY,
    "excited": HAPPIER, "sangat_senang": HAPPIER, "gembira": HAPPIER,
    "sedih": SAD, "maaf": SAD,
    "menangis": CRY, "nangis": CRY,
    "terkejut": SHOCK, "kaget": SHOCK, "surprised": SHOCK,
    "error": TIMEOUT, "hang": TIMEOUT,
}

# Panduan untuk prompt LLM (engine/llm.py). Dasar literatur (PDF di folder "PAPER integrasi GUI X BRONE TALK"):
# - Mishra dkk. 2023: emosi dinilai untuk giliran robot sendiri dari riwayat dialog; ekspresi yang tidak selaras
#   (mis. senyum saat kabar buruk) dibaca sebagai sarkas, sedangkan wajah netral dinilai pantas -> ragu = idle.
# - Cherakara dkk. 2023 (FurChat, robot resepsionis): kepribadian disebut eksplisit di prompt; gembira/humor -> wajah
#   senang, empati/sedih -> wajah sedih.
# - Designing Empathetic Companions 2025: robot yang agreeable paling memancing empati, yang disagreeable mengganggu
#   pengguna -> nada dasar Bron ramah ("happy"), ekspresi kuat (cry, shock) dipakai hemat.
PROMPT_GUIDE = """Kepribadian Bron: robot anak kecil usia sekitar 8 sampai 10 tahun yang ramah, ceria, penasaran, sopan, dan suka belajar.
Bron selalu menyebut dirinya "Bron" (jangan "aku"/"saya") dan menyapa pengunjung dengan "Kakak" atau "Kak" (jangan "Anda").
Gunakan kalimat pendek, sederhana, dan hangat seperti anak kecil yang pintar, tanpa bahasa bayi yang dibuat-buat.
Nada dasarnya "happy".
"expression" adalah emosi Bron saat mengucapkan "response" miliknya sendiri, dinilai dari ucapan pengunjung dan isi
jawaban Bron. Ekspresi harus selaras dengan isi jawaban: jangan "happy" saat minta maaf, menolak, atau menyampaikan
kabar kurang baik. Ragu memilih? Pakai "idle"; wajah netral lebih baik daripada ekspresi yang salah.
"cry" dan "shock" hanya untuk situasi yang jelas kuat, bukan untuk hal kecil.
Pilih "expression" sesuai suasana jawaban:
- "happy": jawaban informasi biasa, sapaan, nada ramah.
- "happier": pujian untuk Bron, kabar gembira pengunjung (wisuda, lulus, diterima kuliah, ulang tahun, juara), hal yang membanggakan.
- "sad": minta maaf, kabar kurang baik, berempati pada cerita sedih atau keluhan, diejek.
- "cry": dimarahi atau ditegur keras, rasa bersalah yang mendalam.
- "shock": fakta yang mencengangkan, kabar mengagetkan, kejutan tiba-tiba.
- "confused": ucapan kurang jelas atau perlu konfirmasi.
- "idle": jawaban datar dan netral."""


def normalize(value: Any, default: str = HAPPY, allowed: tuple[str, ...] = SPOKEN) -> str:
    """Nama ekspresi dari LLM / KB -> nama GUI yang sah; tidak dikenal -> default."""
    name = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    name = ALIASES.get(name, name)
    return name if name in allowed else default
