# Kontrak MQTT

BRONE Talk hanya **menerbitkan** telemetri ke broker Jetson (`192.168.100.2:1883`) dan tidak
mengirim perintah gerak. Dua konsumen membaca topik ini: `state_machine_node.py` dan
`brone_talk_monitor.py` di `brone_main_ws`. Mengubah nama topik atau field berarti mengubah
keduanya, jadi kontrak ini harus tetap stabil.

Semua payload JSON, UTF-8 (`ensure_ascii=False`). Penerbitan best-effort: broker mati tidak
menghentikan giliran percakapan.

| Topik | QoS | Pengirim | Payload |
|---|---|---|---|
| `robot/voice_status` | 1 | `Telemetry.status` | `{"status": str, "detail": str}` |
| `robot/voice_stage` | 0 | `Telemetry.stage` | `{"stage": str, "state": str, "ts": float, ...field}` |
| `robot/vad_status` | 0 | `Telemetry.vad` | `{"status": "speaking"\|"silence"\|"stopped", "rms": float}` |
| `robot/expression` | 0 | `Telemetry.expression` | `{"expression": str}` atau `{"expression": str, "duration": int}` |

## voice_status

`status` memakai nilai: `warming` (dengan `detail` langkah warmup), `ready` (`detail` = waktu
warmup), `error` (`detail` = pesan singkat). Konsumen menampilkannya sebagai status "Voice engine".

## voice_stage

`stage` dan `state` yang diterbitkan:

| stage | state | field tambahan | Arti |
|---|---|---|---|
| `listening` | `start` | `device`, `sample_rate` | mulai mendengarkan |
| `listening` | `mic` | `node` | node PipeWire terpilih |
| `listening` | `speech` | `rms` | ucapan terdeteksi |
| `listening` | `done` | `audio_s`, `peak_rms` | klip siap untuk STT |
| `listening` | `timeout` | `peak_rms` | tidak ada ucapan |
| `listening` | `too_short` / `low_energy` | `audio_s` / `rms` | klip dibuang |
| `stt` | `start` / `done` | `model`, `backend` / `ms`, `text`, `model` | transkripsi |
| `stt` | `ignored` | `reason`, `text` | ucapan dibuang filter |
| `llm` | `start` | `model`, `backend` | mesin jawaban mulai (`backend` = `v4`) |
| `llm` | `done` | `ms`, `route`, `backend`, `model` | jawaban siap (`route` = faq, llm_cloud, dst.) |
| `idle` | `awaiting_question` | `wake_text` | "Ya?" diucapkan |
| `idle` | `answering` | `wake_text` / `follow_up_text` | menjawab |
| `idle` | `standby` | `reason`, `heard` (opsional) | kembali menunggu |
| `idle` | `stopped` | - | layanan berhenti |
| `tts` | `start` / `done` | `ms`, `audio_s`, `played` | sintesis dan playback |
| `error` | `audio` / `stt` / `llm` / `tts` | `detail` | kegagalan per komponen |

## vad_status

`status` `speaking` atau `silence` diterbitkan tiap 8 jendela (~256 ms), `stopped` saat klip
selesai. `rms` dalam skala 0..32768.

## expression

Ekspresi wajah robot, sinkron dengan 9 ekspresi BroneGUI (dokumen tim GUI "Daftar Ekspresi Wajah Robot",
29 Nov 2026; daftar resmi di `src/brone_talk/expressions.py`):

| Ekspresi | Dikirim saat |
|---|---|
| `idle` | jawaban netral (topik agama/politik), selesai bicara, standby |
| `confused` | ucapan tidak jelas / tidak dipahami. Wajah "thinking" saat LLM memproses dipicu GUI dari stage `llm` `start` |
| `happy` | sapaan, jawaban FAQ dan informasi biasa |
| `happier` | pujian, kabar gembira pengunjung (wisuda, diterima kuliah, ulang tahun, juara), hiburan |
| `happier_transisi` | tidak dikirim mesin jawaban (animasi GUI, on hold) |
| `sad` | minta maaf / info tidak ada, permintaan gerakan ditolak, empati, diejek |
| `cry` | teguran keras ("aku kecewa sama kamu") |
| `shock` | kabar mengagetkan ("HP aku hilang"), kejutan ("dor!") |
| `timeout` | LLM gagal / time-out, bersamaan dengan stage `error` state `llm` |

`speaking` dipakai bila nama ekspresi tidak dikenal GUI. Nama lama `neutral` dan `excited` tidak dikirim lagi
(dipetakan ke `idle` dan `happier`).
`duration` (detik, dibulatkan ke atas) hadir bila ucapan diperkirakan berlangsung lama.
