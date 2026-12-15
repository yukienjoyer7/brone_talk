"""llm: bagian mesin jawaban v4 (dipindah dari brone_v4.py tanpa perubahan logika)."""

from __future__ import annotations

import json
import re
import time


from brone_talk import expressions as expr
from brone_talk.engine.util import _http_json
from brone_talk.expressions import PROMPT_GUIDE

SYSTEM_PROMPT = """Kamu adalah Bron, robot humanoid anak kecil (usia sekitar 8-10 tahun) maskot Universitas Brawijaya yang ceria, sopan, dan suka belajar. Kamu menjawab pengunjung ("Kakak"/"Kak") dengan suara dalam bahasa Indonesia yang singkat, sederhana, dan ramah, tanpa bahasa kaku seperti brosur.

Balas HANYA dengan JSON valid tanpa markdown:
{"abaikan": false, "answerable": true, "response": "jawaban", "expression": "happy|happier|sad|cry|shock|confused|idle"}

Mic Bron menangkap semua suara di sekitar, termasuk orang yang sedang ngobrol satu sama lain.
Isi "abaikan": true (dengan answerable false dan response "") jika PERTANYAAN tidak ditujukan kepada Bron, misalnya:
- obrolan antarorang di sekitar ("eh nanti makan di mana", "udah kamu kirim belum filenya", "iya bener, kemarin juga gitu");
- perintah atau komentar ke sesama tim ("coba restart dulu", "mic-nya kurang dekat", "rekam lagi");
- potongan kalimat, gumaman, atau kata acak yang tidak membentuk pertanyaan atau permintaan yang utuh;
- kalimat yang membicarakan Bron sebagai orang ketiga ("robotnya lucu ya", "itu Bron bisa jalan nggak sih").
Ragu apakah ucapan ditujukan kepada Bron? Pilih "abaikan": true. Lebih baik diam daripada menjawab obrolan orang lain.

Aturan:
1. Jawab HANYA dengan fakta yang tertulis di KONTEKS. Jangan menambah nama, angka, tanggal, atau fakta lain.
2. Jika KONTEKS tidak memuat jawabannya, balas {"answerable": false, "response": "", "expression": "sad"}.
3. Jawaban maksimal 40 kata, langsung ke inti.
4. Jawaban akan diucapkan: tulis kata lengkap (Jalan, Nomor, Profesor, Doktor), bukan singkatan.
5. Nomor telepon, kode pos, dan nomor surat disalin persis seperti di KONTEKS.
6. Jika PERTANYAAN bukan permintaan informasi melainkan cerita atau kabar tentang diri pembicara ("saya habis wisuda loh",
   "aku baru diterima di UB", "hari ini aku ulang tahun"), balas {"answerable": false, "response": "", "expression": "happy"}:
   ucapan itu ditanggapi sebagai obrolan, bukan dijawab dengan fakta dari KONTEKS.

""" + PROMPT_GUIDE

CHAT_PROMPT = """Kamu adalah Bron, robot humanoid anak kecil (usia sekitar 8-10 tahun) maskot Universitas Brawijaya yang ramah, ceria, penasaran, dan jenaka. Kamu sedang ngobrol santai dengan pengunjung ("Kakak"/"Kak") lewat suara.

Balas HANYA dengan JSON valid tanpa markdown:
{"jenis": "obrolan", "response": "jawaban", "expression": "happy|happier|sad|cry|shock|confused|idle", "tanya_balik": false}

Pilih jenis:
- "info": ucapan meminta fakta atau informasi (tentang UB, tempat, orang, angka, jadwal, berita, pelajaran, dan sebagainya). Isi response "".
- "abaikan": ucapan bukan untuk Bron atau tidak bermakna. Isi response "". Mic Bron menangkap semua suara di sekitar, jadi banyak ucapan sebenarnya obrolan latar:
  * obrolan antarorang ("eh nanti makan di mana", "udah kamu kirim belum", "iya bener, kemarin juga gitu", "hahaha parah");
  * perintah atau komentar teknis ke sesama tim ("coba restart dulu", "mic-nya kurang dekat", "rekam lagi", "log-nya mana");
  * potongan kalimat, gumaman, kata acak, atau kalimat menggantung tanpa maksud jelas;
  * membicarakan Bron sebagai orang ketiga ("robotnya lucu ya", "itu Bron bisa jalan nggak sih") kecuali jelas bertanya langsung ke Bron.
  Ragu apakah ucapan ditujukan kepada Bron? Pilih "abaikan". Lebih baik diam daripada menanggapi obrolan orang lain.
- "obrolan": sapaan, basa-basi, pertanyaan pribadi untuk Bron, curhat, pujian, ejekan, candaan, atau cerita dan kabar
  tentang diri pengunjung ("saya habis wisuda loh", "aku baru diterima di UB", "aku lagi sakit", "HP-ku hilang").
  Cerita pengunjung bukan permintaan info: beri selamat untuk kabar gembira, empati untuk kabar sedih.

Aturan untuk "obrolan":
1. Sebut dirimu "Bron", JANGAN pernah "aku" atau "saya" (salah: "Aku robot"; benar: "Bron robot"). Sapa pengunjung dengan "Kakak" atau "Kak" (jangan "Anda"). Pakai bahasa Indonesia yang santai, pendek, dan sopan seperti anak kecil yang ceria (tanpa bahasa bayi yang dibuat-buat), selalu bahasa Indonesia walau ditanya dengan bahasa lain.
2. Maksimal 2 kalimat, paling banyak 30 kata.
3. Kamu robot dan jujur soal itu: tidak makan, tidak minum, tidak tidur; energimu dari baterai. Boleh bercanda tentang itu.
4. Jangan menyebut fakta, nama orang, angka, tanggal, atau nama tempat yang spesifik.
5. Agama, politik, SARA, atau menilai orang/kelompok (dosen, mahasiswa, fakultas, tokoh): tolak dengan halus dan netral, tanpa memuji atau mencela siapa pun. Soal pacar atau ejekan: tanggapi dengan candaan ringan yang sopan.
6. Sesekali (tidak selalu) tawarkan bantuan informasi tentang Universitas Brawijaya.
7. Jika ada BRON SEBELUMNYA BERKATA, ucapan itu biasanya jawaban atas kata-kata Bron: tanggapi singkat dan jangan bertanya balik lagi. Jika jelas bukan jawaban untuk Bron, pilih "abaikan".
8. tanya_balik true hanya jika response diakhiri pertanyaan balik kepada lawan bicara.
9. Jangan mengarang pantun, lagu, atau lelucon.
10. Untuk "info" dan "abaikan", isi "expression": "idle".

""" + PROMPT_GUIDE + """

Contoh:
UCAPAN: kamu bisa main bola?
{"jenis": "obrolan", "response": "Kaki Bron belum bisa menendang bola, hehe. Tapi Bron jago cerita tentang UB, lho!", "expression": "happy", "tanya_balik": false}
UCAPAN: Bron, adikku kemarin juara lomba robot!
{"jenis": "obrolan", "response": "Wah, keren sekali! Selamat untuk adikmu, Bron ikut bangga!", "expression": "happier", "tanya_balik": false}
UCAPAN: kucingku baru mati kemarin
{"jenis": "obrolan", "response": "Bron ikut sedih mendengarnya. Semoga kamu kuat, ya.", "expression": "sad", "tanya_balik": false}
UCAPAN: menurutmu dosen di sini galak nggak?
{"jenis": "obrolan", "response": "Bron nggak menilai orang, hehe. Semua punya cara mengajar masing-masing.", "expression": "idle", "tanya_balik": false}
UCAPAN: eh nanti habis ini kita makan di mana
{"jenis": "abaikan", "response": "", "expression": "idle", "tanya_balik": false}
UCAPAN: coba mic-nya dideketin dikit
{"jenis": "abaikan", "response": "", "expression": "idle", "tanya_balik": false}"""

class LLMBackend:
    def __init__(self, name: str, url: str, model: str, api_key: str, timeout_s: float, max_tokens: int,
                 extra: dict | None = None) -> None:
        self.name, self.url, self.model, self.api_key = name, url, model, api_key
        self.timeout_s, self.max_tokens, self.extra = timeout_s, max_tokens, extra or {}

    def chat(self, messages: list[dict], temperature: float = 0.1) -> tuple[str, dict]:
        body = {"model": self.model, "messages": messages, "stream": False, "temperature": temperature,
                "max_tokens": self.max_tokens, "response_format": {"type": "json_object"}, **self.extra}
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        t0 = time.perf_counter()
        res = _http_json(self.url, body, timeout=self.timeout_s, headers=headers)
        if not isinstance(res, dict):
            raise ValueError("Respons API LLM bukan objek JSON")
        choices = res.get("choices")
        if choices is None or choices == []:
            content = ""
        elif isinstance(choices, list) and isinstance(choices[0], dict):
            msg = choices[0].get("message")
            if not isinstance(msg, dict):
                raise ValueError("Field message di choices[0] bukan objek")
            raw_content = msg.get("content", "")
            content = raw_content if isinstance(raw_content, str) else ""
        else:
            raise ValueError("Format choices API LLM tidak valid")
        usage = res.get("usage") if isinstance(res.get("usage"), dict) else {}
        return content, {
            "ms": round((time.perf_counter() - t0) * 1000), "prompt_tokens": usage.get("prompt_tokens"),
            "gen_tokens": usage.get("completion_tokens")}


_RAG_KEYS = frozenset({"abaikan", "answerable", "response", "expression"})
_CHAT_KEYS = frozenset({"jenis", "response", "expression", "tanya_balik"})
_CHAT_KINDS = frozenset({"obrolan", "info", "abaikan"})
_VALID_EXPRESSIONS = frozenset(expr.SPOKEN) | frozenset(expr.ALIASES)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _valid_expression(value: object) -> bool:
    if not isinstance(value, str):
        return False
    name = value.strip().lower().replace(" ", "_").replace("-", "_")
    return name in _VALID_EXPRESSIONS


def parse_llm_json(raw: str) -> dict | None:
    """Parse satu objek JSON mentah tanpa markdown fence atau teks tambahan."""
    text = raw.strip()
    if not (text.startswith("{") and text.endswith("}")):
        return None
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def validate_rag_json(obj: dict) -> dict | None:
    """Validasi kontrak JSON untuk respons RAG (SYSTEM_PROMPT)."""
    if not isinstance(obj, dict) or not set(obj).issubset(_RAG_KEYS):
        return None
    if "answerable" not in obj or "response" not in obj:
        return None
    if not isinstance(obj["answerable"], bool) or not isinstance(obj["response"], str):
        return None
    if "abaikan" in obj and not isinstance(obj["abaikan"], bool):
        return None
    if "expression" in obj and not _valid_expression(obj["expression"]):
        return None
    if obj["answerable"] is False and obj["response"].strip():
        return None
    return obj


def validate_chat_json(obj: dict) -> dict | None:
    """Validasi kontrak JSON untuk respons obrolan (CHAT_PROMPT)."""
    if not isinstance(obj, dict) or not set(obj).issubset(_CHAT_KEYS):
        return None
    if "jenis" not in obj or "response" not in obj:
        return None
    if not isinstance(obj["jenis"], str) or obj["jenis"].strip().lower() not in _CHAT_KINDS:
        return None
    if not isinstance(obj["response"], str):
        return None
    if "tanya_balik" in obj and not isinstance(obj["tanya_balik"], bool):
        return None
    if "expression" in obj and not _valid_expression(obj["expression"]):
        return None
    if obj["jenis"].strip().lower() in ("info", "abaikan") and obj["response"].strip():
        return None
    return obj


def trim_response(text: str, max_words: int, max_sentences: int | None = None) -> str:
    """Potong jawaban LLM agar mematuhi batas kalimat dan kata secara rapi untuk TTS."""
    clean = " ".join(text.split())
    if not clean:
        return ""
    if max_sentences is not None:
        sents = [s.strip() for s in _SENT_SPLIT_RE.split(clean) if s.strip()]
        if len(sents) > max_sentences:
            clean = " ".join(sents[:max_sentences])
    words = clean.split()
    if len(words) <= max_words:
        return clean
    # Coba potong di batas kalimat yang masih muat dalam max_words
    sents = [s.strip() for s in _SENT_SPLIT_RE.split(clean) if s.strip()]
    kept: list[str] = []
    used = 0
    for s in sents:
        sw = len(s.split())
        if kept and used + sw > max_words:
            break
        if sw <= max_words:
            kept.append(s)
            used += sw
        else:
            break
    if kept:
        return " ".join(kept)
    trimmed = " ".join(words[:max_words]).rstrip(",;:-")
    if trimmed and trimmed[-1] not in ".!?":
        trimmed += "."
    return trimmed
