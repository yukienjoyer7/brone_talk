"""Kalimat tetap yang diucapkan robot saat menolak atau gagal. Dipindah dari brone_v4.py."""

from __future__ import annotations


MSG_UNCLEAR_AUDIO = "Aduh, telinga Bron kurang jelas dengar nih, Kak. Bisa diulang pelan-pelan?"

MSG_NOT_UNDERSTOOD = "Aduh, Bron agak bingung nih, Kak. Bisa diulang pakai kalimat lain?"

MSG_NO_INFO = "Yah, Bron belum belajar soal itu nih, Kak. Coba cek di www.ub.ac.id ya!"

MSG_MOTION = "Hehe, tangan sama kaki Bron belum boleh gerak dulu nih, Kak."

MSG_SERVICE_DOWN = "Aduh, otak Bron lagi agak pusing nih, Kak. Tunggu sebentar ya!"

# jawaban obrolan dari LLM menyebut nama/angka yang tidak ada di ucapan (lihat AnswerEngine._chat_or_refuse)
MSG_CHAT_FALLBACK = "Hehe, Bron belum bisa jawab yang itu, Kak. Kalau soal Universitas Brawijaya, tanya Bron saja!"

# Kalimat yang diucapkan saat alur percakapan (bukan penolakan mesin jawaban).
SAY_CONFIRM = "Ya?"
# 9 Nov 2026: sapaan saat "halo brone" membangunkan Bron; sesi aktif sampai "selesai brone".
SAY_WAKE_SESSION = "hai, Brone di sini. kalau selesai tinggal bilang 'selesai brone'."
SAY_CALL_HINT = "Ya, Kak? Sebut nama Bron di awal atau akhir pertanyaan, ya!"  # bila jendela susulan mati
SAY_STOP = "Oke, sampai jumpa!"  # 20 Nov 2026: jawaban "selesai brone"
SAY_SERVICE_ERROR = "Aduh, otak Bron lagi agak pusing nih, Kak. Tunggu sebentar ya!"
SAY_FALLBACK = "Hmm, Bron belum nangkep nih, Kak. Bisa diulang?"  # jawaban kosong dari mesin
