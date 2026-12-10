"""Streaming Voice Live: audio ucapan dikirim ke MAI-Transcribe-2 sambil penutur masih bicara.

10 Des 2026. Sebelumnya klip WAV utuh baru dikirim setelah endpointing selesai, jadi waktu unggah
seluruh audio ke japanwest ikut menambah latensi STT. Sekarang perekam meneruskan setiap jendela VAD
ke MaiStream sejak ucapan terdeteksi (preroll ikut); saat ucapan selesai tinggal commit dan menunggu
transkrip. Model tetap MAI-Transcribe-2.

Satu thread pengirim per ucapan memegang koneksi Voice Live (kunci _vl_lock milik Transcriber) dari
blok pertama sampai transkrip diterima atau ucapan dibatalkan, jadi perekam tidak pernah menunggu
jaringan. Stream gagal (koneksi putus, kunci sedang dipakai probe, error server) -> StreamFailed dan
Transcriber mengirim klip utuh seperti dulu, lalu whisper bila cloud tetap gagal.
"""

from __future__ import annotations

import base64
import json
import logging
import queue
import time
from threading import Event, Thread
from typing import TYPE_CHECKING, Any

import numpy as np

from brone_talk.audio.constants import SAMPLE_RATE

if TYPE_CHECKING:
    from brone_talk.stt.transcriber import Transcriber

LOG = logging.getLogger("brone-talk")
LOCK_WAIT_S = 1.0  # probe penjaga bisa sedang memegang koneksi; lebih lama dari ini -> kirim klip utuh
IDLE_S = 30.0  # tidak ada blok/commit/cancel selama ini -> stream dianggap ditinggalkan
MAX_BATCH = 2 * SAMPLE_RATE  # byte PCM16 per pesan append: 1 detik audio

_COMMIT = "commit"
_CANCEL = "cancel"


class StreamFailed(Exception):
    """Stream tidak bisa memberi transkrip; pemanggil mengirim klip utuh."""


def pcm16(samples: np.ndarray) -> bytes:
    """Blok float32 -> PCM16 little-endian, konversi yang sama dengan WAV di Recorder._finish."""
    return (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


class MaiStream:
    """Satu ucapan yang dialirkan ke Voice Live. Dibuat lewat Transcriber.open_stream().

    push() dipanggil perekam untuk setiap blok ucapan; finish() dipanggil Transcriber saat ucapan
    selesai; cancel() saat ucapan dibuang (terlalu pendek, "halo brone" di tengah, mic putus).
    Setelah finish() atau cancel(), push() diabaikan. cancel() setelah finish() tidak berpengaruh.
    """

    def __init__(self, owner: Transcriber) -> None:
        self.owner = owner
        self._queue: queue.Queue[bytes | str] = queue.Queue()
        self._thread: Thread | None = None
        self._closed = False
        self._sent: list[str] = []  # pesan append yang sudah terkirim (dikirim ulang bila koneksi lama putus)
        self.audio_s = 0.0  # detik audio yang diterima dari perekam
        self.done = Event()
        self.text = ""
        self.error: BaseException | None = None

    @property
    def started(self) -> bool:
        return self._thread is not None

    def push(self, samples: np.ndarray) -> None:
        if self._closed:
            return
        if self._thread is None:
            self._thread = Thread(target=self._run, name="mai-stream", daemon=True)
            self._thread.start()
        self.audio_s += len(samples) / SAMPLE_RATE
        self._queue.put(pcm16(samples))

    def cancel(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._thread is not None:
            self._queue.put(_CANCEL)

    def finish(self, timeout_s: float) -> str:
        """Commit lalu tunggu transkrip paling lama timeout_s."""
        if self._closed or self._thread is None:
            raise StreamFailed("stream tidak berisi audio")
        self._closed = True
        self._queue.put(_COMMIT)
        if not self.done.wait(timeout_s):
            raise TimeoutError(f"Voice Live stream: tidak ada transkrip dalam {timeout_s:.1f} s")
        if self.error is not None:
            raise StreamFailed(str(self.error)[:200] or type(self.error).__name__) from self.error
        return self.text

    # -- thread pengirim --------------------------------------------------------------
    def _run(self) -> None:
        owner = self.owner
        if not owner._vl_lock.acquire(timeout=LOCK_WAIT_S):
            self._end(error=StreamFailed("koneksi Voice Live sedang dipakai"))
            return
        try:
            self._end(text=self._session())
        except BaseException as exc:  # noqa: BLE001 - diteruskan lewat finish()
            owner._voicelive_close()
            self._end(error=exc)
        finally:
            owner._vl_lock.release()

    def _end(self, text: str = "", error: BaseException | None = None) -> None:
        self.text, self.error = text, error
        self.done.set()

    def _session(self) -> str:
        from websockets.exceptions import ConnectionClosed

        owner = self.owner
        ws, reused = owner._voicelive_connection(owner.mai_timeout_s)
        while True:
            audio, end = self._next_batch()
            try:
                if audio:
                    self._append(ws, audio)
                if end == _COMMIT:
                    ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
            except ConnectionClosed:
                owner._voicelive_close()
                if not reused:
                    raise
                # Koneksi lama ditutup server saat menganggur: buka baru sekali, kirim ulang semua audio.
                ws, reused = owner._voicelive_open(owner.mai_timeout_s), False
                for message in self._sent:
                    ws.send(message)
                if end == _COMMIT:
                    ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
            if end == _COMMIT:
                return owner._voicelive_receive(ws)
            if end == _CANCEL:
                self._clear(ws)
                return ""

    def _next_batch(self) -> tuple[bytes, str | None]:
        """Blok yang menumpuk digabung (maks MAX_BATCH) supaya pesan append tidak terlalu banyak."""
        try:
            item = self._queue.get(timeout=IDLE_S)
        except queue.Empty:
            raise StreamFailed(f"stream ditinggalkan ({IDLE_S:.0f} s tanpa audio)") from None
        audio = bytearray()
        while isinstance(item, bytes):
            audio += item
            if len(audio) >= MAX_BATCH:
                return bytes(audio), None
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                return bytes(audio), None
        return bytes(audio), item

    def _append(self, ws: Any, audio: bytes) -> None:
        message = json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(audio).decode("ascii")})
        self._sent.append(message)
        ws.send(message)

    def _clear(self, ws: Any) -> None:
        """Buang audio di buffer server. Tanpa konfirmasi, koneksi ditutup supaya event sisa (mis. error)
        tidak terbaca sebagai hasil ucapan berikutnya."""
        if not self._sent:
            return
        ws.send(json.dumps({"type": "input_audio_buffer.clear"}))
        deadline = time.monotonic() + self.owner.mai_probe_timeout_s
        while (left := deadline - time.monotonic()) > 0:
            kind = json.loads(ws.recv(timeout=left)).get("type")
            if kind == "input_audio_buffer.cleared":
                return
            if kind == "error":
                break
        self.owner._voicelive_close()
