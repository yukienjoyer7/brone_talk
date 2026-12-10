"""Streaming Voice Live (10 Des 2026): audio dialirkan selama merekam, commit saat ucapan selesai."""

import base64
import json
import queue
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np
from websockets.exceptions import ConnectionClosed

from brone_talk.audio.constants import SAMPLE_RATE, VAD_WINDOW
from brone_talk.audio.endpointing import Endpointer
from brone_talk.config import MaiConfig, Settings, SttConfig
from brone_talk.stt import stream as st
from brone_talk.stt import transcriber as tr
import test_app_flow as flow
from test_app_flow import FakeTelemetry


class FakeVoiceLive:
    """Koneksi Voice Live palsu: commit -> committed + transkrip, clear -> cleared."""

    def __init__(self, transcript="UB di mana", closed=False):
        self.transcript = transcript
        self.closed_by_server = closed
        self.sent = []
        self.events = queue.Queue()
        self.closed = False

    def send(self, message):
        if self.closed_by_server:
            raise ConnectionClosed(None, None)
        event = json.loads(message)
        self.sent.append(event)
        if event["type"] == "input_audio_buffer.commit":
            self.events.put({"type": "input_audio_buffer.committed", "item_id": "item-1"})
            self.events.put({"type": "conversation.item.input_audio_transcription.completed",
                             "item_id": "item-1", "transcript": f" {self.transcript} "})
        elif event["type"] == "input_audio_buffer.clear":
            self.events.put({"type": "input_audio_buffer.cleared"})

    def recv(self, timeout=None):
        try:
            return json.dumps(self.events.get(timeout=timeout))
        except queue.Empty:
            raise TimeoutError("recv") from None

    def close(self):
        self.closed = True

    def kinds(self):
        return [e["type"] for e in self.sent]

    def audio(self):
        return b"".join(base64.b64decode(e["audio"]) for e in self.sent if e["type"] == "input_audio_buffer.append")


def make(ws, **mai):
    t = tr.Transcriber(SttConfig(backend="mai", fix=False), MaiConfig(api_key="kunci", **mai), FakeTelemetry())
    t._transcribe_whisper = lambda path: "whisper"
    t._vl_ws, t._vl_opened = ws, time.monotonic()
    return t


def speech(n=12, seed=0):
    rng = np.random.default_rng(seed)
    return [rng.uniform(-0.5, 0.5, VAD_WINDOW).astype(np.float32) for _ in range(n)]


class StreamTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)

    def clip(self, blocks):
        """WAV yang sama dengan Recorder._finish untuk blok-blok ini."""
        path = Path(self._tmp.name) / "input.wav"
        pcm = (np.clip(np.concatenate(blocks), -1.0, 1.0) * 32767.0).astype(np.int16)
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(SAMPLE_RATE)
            handle.writeframes(pcm.tobytes())
        return path, pcm.tobytes()

    def assert_lock_free(self, t):
        self.assertTrue(t._vl_lock.acquire(timeout=1.0), "koneksi Voice Live masih dipegang stream")
        t._vl_lock.release()


class MaiStreamTest(StreamTestBase):
    def test_streamed_audio_equals_clip_and_gives_transcript(self):
        ws = FakeVoiceLive()
        t = make(ws)
        stream = t.open_stream()
        blocks = speech()
        for block in blocks:
            stream.push(block)
        path, pcm = self.clip(blocks)
        self.assertEqual(t.transcribe(path, stream), "UB di mana")
        self.assertEqual((t.last_engine, t.last_upload), ("mai", "stream"))
        self.assertEqual(ws.audio(), pcm)
        self.assertEqual(ws.kinds()[-1], "input_audio_buffer.commit")
        self.assertEqual(ws.kinds().count("input_audio_buffer.commit"), 1)
        self.assert_lock_free(t)

    def test_batches_are_at_most_one_second(self):
        ws = FakeVoiceLive()
        t = make(ws)
        stream = t.open_stream()
        with t._vl_lock:  # blok menumpuk selama kunci dipegang, lalu dikirim berkelompok
            blocks = speech(80)
            for block in blocks:
                stream.push(block)
            time.sleep(0.05)
        path, pcm = self.clip(blocks)
        self.assertEqual(t.transcribe(path, stream), "UB di mana")
        sizes = [len(base64.b64decode(e["audio"])) for e in ws.sent if e["type"] == "input_audio_buffer.append"]
        self.assertLessEqual(max(sizes), st.MAX_BATCH + VAD_WINDOW * 2)
        self.assertEqual(ws.audio(), pcm)

    def test_cancel_clears_server_buffer_and_keeps_connection(self):
        ws = FakeVoiceLive()
        t = make(ws)
        stream = t.open_stream()
        for block in speech(4):
            stream.push(block)
        stream.cancel()
        self.assertTrue(stream.done.wait(1.0))
        self.assertEqual(ws.kinds()[-1], "input_audio_buffer.clear")
        self.assertNotIn("input_audio_buffer.commit", ws.kinds())
        self.assertFalse(ws.closed)
        self.assertIs(t._vl_ws, ws)
        self.assert_lock_free(t)

    def test_unconfirmed_clear_closes_connection(self):
        ws = FakeVoiceLive()
        ws.events.put({"type": "error", "error": {"message": "buffer kosong"}})
        ws.send = lambda message: ws.sent.append(json.loads(message))  # server tidak menjawab clear
        t = make(ws, probe_timeout_s=0.2)
        stream = t.open_stream()
        stream.push(speech(1)[0])
        stream.cancel()
        self.assertTrue(stream.done.wait(1.0))
        self.assertTrue(ws.closed)
        self.assertIsNone(t._vl_ws)
        self.assert_lock_free(t)

    def test_cancel_without_audio_sends_nothing(self):
        ws = FakeVoiceLive()
        t = make(ws)
        stream = t.open_stream()
        stream.cancel()
        stream.push(speech(1)[0])  # diabaikan setelah cancel
        self.assertFalse(stream.started)
        self.assertEqual(ws.sent, [])

    def test_closed_reused_connection_reopens_and_resends(self):
        old, new = FakeVoiceLive(closed=True), FakeVoiceLive("FILKOM di mana")
        t = make(old)

        def reopen(timeout):
            t._vl_ws, t._vl_opened = new, time.monotonic()
            return new

        t._voicelive_open = reopen
        stream = t.open_stream()
        blocks = speech()
        for block in blocks:
            stream.push(block)
        path, pcm = self.clip(blocks)
        self.assertEqual(t.transcribe(path, stream), "FILKOM di mana")
        self.assertEqual(t.last_upload, "stream")
        self.assertEqual(new.audio(), pcm)
        self.assert_lock_free(t)

    def test_busy_connection_falls_back_to_clip(self):
        ws = FakeVoiceLive()
        t = make(ws)
        stream = t.open_stream()
        blocks = speech()
        with mock.patch.object(st, "LOCK_WAIT_S", 0.05):
            with t._vl_lock:  # probe penjaga sedang membuka koneksi
                for block in blocks:
                    stream.push(block)
                self.assertTrue(stream.done.wait(1.0))
        path, pcm = self.clip(blocks)
        self.assertEqual(t.transcribe(path, stream), "UB di mana")
        self.assertEqual((t.last_engine, t.last_upload), ("mai", "klip"))
        self.assertEqual(ws.audio(), pcm)
        self.assertIn(("stt", "stream_failed"), t.telemetry.stages)

    def test_whisper_path_releases_stream(self):
        ws = FakeVoiceLive()
        t = make(ws)
        stream = t.open_stream()
        blocks = speech(4)
        for block in blocks:
            stream.push(block)
        t.cloud_online = False  # internet putus di tengah ucapan
        path, _pcm = self.clip(blocks)
        self.assertEqual(t.transcribe(path, stream), "whisper")
        self.assertTrue(stream.done.wait(1.0))
        self.assertEqual(ws.kinds()[-1], "input_audio_buffer.clear")
        self.assert_lock_free(t)

    def test_open_stream_only_for_voicelive_online(self):
        ws = FakeVoiceLive()
        self.assertIsNone(make(ws, stream=False).open_stream())
        self.assertIsNone(make(ws, provider="azure").open_stream())
        offline = make(ws)
        offline.cloud_online = False
        self.assertIsNone(offline.open_stream())
        cooling = make(ws)
        cooling.mai_skip_until = time.monotonic() + 30
        self.assertIsNone(cooling.open_stream())
        whisper = tr.Transcriber(SttConfig(backend="whisper"), MaiConfig(api_key="kunci"), FakeTelemetry())
        self.assertIsNone(whisper.open_stream())
        self.assertIsInstance(make(ws).open_stream(), st.MaiStream)

    def test_env_flag(self):
        self.assertTrue(Settings.from_env({}).mai.stream)
        self.assertFalse(Settings.from_env({"BRONE_MAI_STREAM": "0"}).mai.stream)


class SinkVad:
    def __init__(self, probs):
        self.probs = iter(probs)

    def reset(self):
        pass

    def probability(self, samples):
        return next(self.probs)


class RecordingSink:
    def __init__(self):
        self.frames, self.cancelled = [], False

    def push(self, samples):
        self.frames.append(samples)

    def cancel(self):
        self.cancelled = True


class EndpointerSinkTest(unittest.TestCase):
    def test_sink_gets_exactly_the_utterance_frames(self):
        probs = [0.0] * 10 + [0.9] * 5 + [0.0] * 3 + [0.0] * 4
        blocks = speech(len(probs), seed=1)
        sink = RecordingSink()
        utt = Endpointer(SinkVad(probs), FakeTelemetry(), threshold=0.5, silence_limit=3,
                         window_limit=len(probs)).run(iter(blocks), sink)
        self.assertEqual(len(sink.frames), len(utt.frames))
        for got, want in zip(sink.frames, utt.frames, strict=True):
            self.assertIs(got, want)

    def test_no_speech_pushes_nothing(self):
        sink = RecordingSink()
        Endpointer(SinkVad([0.0] * 6), FakeTelemetry(), threshold=0.5, silence_limit=3,
                   window_limit=6).run(iter(speech(6)), sink)
        self.assertEqual(sink.frames, [])


class AppStreamTest(unittest.TestCase):
    """Stream dibatalkan bila ucapan tidak sampai ke STT, dan diteruskan ke transcribe bila sampai."""

    setUp, tearDown, hear = flow.TurnFlowTest.setUp, flow.TurnFlowTest.tearDown, flow.TurnFlowTest.hear

    def use_stream(self):
        sink = RecordingSink()
        calls = []
        self.svc.transcriber.open_stream = lambda: sink
        original = self.svc.transcriber.transcribe

        def transcribe(path, stream=None):
            calls.append(stream)
            return original(path, stream)

        self.svc.transcriber.transcribe = transcribe
        return sink, calls

    def test_stream_passed_to_transcribe(self):
        sink, calls = self.use_stream()
        self.hear("Brone, UB ada di mana?")
        self.assertEqual(calls, [sink])

    def test_no_capture_cancels_stream(self):
        sink, calls = self.use_stream()
        self.svc.turn()  # record() -> None
        self.assertTrue(sink.cancelled)
        self.assertEqual(calls, [])

    def test_noise_reduce_disables_stream(self):
        sink, calls = self.use_stream()
        self.svc.settings = Settings.from_env({"BRONE_AWAIT_SECONDS": "15", "BRONE_NOISE_REDUCE": "1"})
        self.hear("Brone, UB ada di mana?")
        self.assertEqual(calls, [None])



if __name__ == "__main__":
    unittest.main()
