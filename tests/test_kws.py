"""Wake word "halo brone": ChunkBuffer, WakeWord (skor palsu), Endpointer start/speech_limit, dan alur
TalkService mode KWS (tidur -> "Ya?" -> jendela percakapan -> tidur, interupsi) dengan komponen palsu.
"""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from brone_talk import messages
from brone_talk.app import TalkService
from brone_talk.audio.constants import VAD_WINDOW
from brone_talk.audio.endpointing import Endpointer
from brone_talk.audio.kws import KWS_CHUNK, ChunkBuffer, InterruptMonitor, WakeHeard, WakeWord, self_wake, watch
from brone_talk.config import Settings
from brone_talk.session import Session
from test_app_flow import FakeCapture, FakeEngine, FakeTelemetry, FakeTranscriber


def block(value=0.01):
    return np.full(VAD_WINDOW, value, dtype=np.float32)


class ChunkBufferTest(unittest.TestCase):
    def test_512_blocks_become_1280_chunks(self):
        buf = ChunkBuffer()
        sizes = [len(c) for _ in range(5) for c in buf.push(block())]
        # 5 x 512 = 2560 sampel = tepat 2 potongan 1280
        self.assertEqual(sizes, [KWS_CHUNK, KWS_CHUNK])
        self.assertEqual(buf.push(np.zeros(0, np.float32)), [])

    def test_float_is_scaled_to_int16(self):
        buf = ChunkBuffer(size=4)
        (chunk,) = buf.push(np.array([0.0, 0.5, -1.0, 2.0], np.float32))
        self.assertEqual(chunk.tolist(), [0, 16383, -32767, 32767])


class WakeWordTest(unittest.TestCase):
    def test_fires_when_any_chunk_crosses_threshold(self):
        scores = iter([0.1, 0.2, 0.9])
        ww = WakeWord(Path("x.onnx"), 0.5, predictor=lambda chunk: next(scores))
        blocks = [block() for _ in range(10)]  # 10 x 512 = 4 potongan; skor ke-3 = 0.9
        self.assertTrue(ww.listen(iter(blocks)))

    def test_source_end_without_wake_returns_false(self):
        ww = WakeWord(Path("x.onnx"), 0.5, predictor=lambda chunk: 0.1)
        self.assertFalse(ww.listen(iter([block() for _ in range(10)])))

    def test_self_wake_guard(self):
        self.assertTrue(self_wake("Halo, saya Brone!"))
        self.assertTrue(self_wake("hallo bron"))
        self.assertTrue(self_wake("Alo, BRONE."))
        self.assertFalse(self_wake("Udah, BRONE."))
        self.assertFalse(self_wake("Brone siap membantu."))
        self.assertFalse(self_wake(""))


class EndpointerStartLimitTest(unittest.TestCase):
    class Vad:
        def __init__(self, probs):
            self.probs = list(probs)

        def reset(self):
            pass

        def probability(self, samples):
            return self.probs.pop(0) if self.probs else 0.0

    def test_gives_up_when_speech_does_not_start(self):
        ep = Endpointer(self.Vad([0.0] * 50), FakeTelemetry(), 0.5, silence_limit=3, window_limit=100, start_limit=10)
        utt = ep.run(block() for _ in range(100))
        self.assertEqual(utt.frames, [])
        self.assertEqual(utt.speech_end, 10 * VAD_WINDOW)

    def test_speech_limit_counts_from_speech_start(self):
        probs = [0.0] * 30 + [0.9] * 200
        ep = Endpointer(self.Vad(probs), FakeTelemetry(), 0.5, silence_limit=3, window_limit=500, start_limit=40,
                        speech_limit=50)
        utt = ep.run(block() for _ in range(500))
        self.assertEqual(utt.speech_end, (30 + 50 + 1) * VAD_WINDOW)

    def test_watch_raises_when_wake_word_heard(self):
        scores = iter([0.1, 0.9])
        ww = WakeWord(Path("x.onnx"), 0.5, predictor=lambda chunk: next(scores))
        passed = []
        with self.assertRaises(WakeHeard):
            for b in watch(iter([block() for _ in range(10)]), ww):
                passed.append(b)
        self.assertEqual(len(passed), 4)  # potongan ke-2 lengkap di blok ke-5

    def test_speech_started_in_time_runs_past_start_limit(self):
        probs = [0.0] * 5 + [0.9] * 20 + [0.0] * 3
        ep = Endpointer(self.Vad(probs), FakeTelemetry(), 0.5, silence_limit=3, window_limit=100, start_limit=10)
        utt = ep.run(block() for _ in range(100))
        self.assertGreater(len(utt.frames), 20)


class InterruptMonitorTest(unittest.TestCase):
    def open_blocks(self, stop):
        while not stop.is_set():
            yield block()
            time.sleep(0.001)

    def test_fires_and_calls_on_wake(self):
        hits = []
        ww = WakeWord(Path("x.onnx"), 0.5, predictor=lambda chunk: 0.9)
        with InterruptMonitor(ww, self.open_blocks, lambda: hits.append(1), lambda: "") as mon:
            self.assertTrue(mon.fired.wait(2))
        self.assertEqual(hits, [1])

    def test_ignores_own_voice_saying_halo_brone(self):
        ww = WakeWord(Path("x.onnx"), 0.5, predictor=lambda chunk: 0.9)
        with InterruptMonitor(ww, self.open_blocks, lambda: None, lambda: "Halo, saya Brone.") as mon:
            self.assertFalse(mon.fired.wait(0.2))


class KwsRecorder:
    """Rekaman palsu: setiap wait_for_wake memakai satu entri `wakes` (True = "halo brone")."""

    def __init__(self):
        self.queue, self.wakes, self.starts, self.silences = [], [], [], 0
        self.stream_blocks = None

    def wait_for_wake(self, detector):
        return self.wakes.pop(0) if self.wakes else False

    def record(self, start_s=0.0, wake=None, sink=None):
        self.starts.append(start_s)
        self.detectors = getattr(self, "detectors", []) + [wake]
        item = self.queue.pop(0) if self.queue else None
        if item == "WAKE":  # "halo brone" terdengar selama merekam di jendela percakapan
            raise WakeHeard()
        return item

    def wait_silence(self):
        self.silences += 1

    def stream(self, stop):
        while not stop.is_set():
            yield block()
            time.sleep(0.001)


class KwsSpeaker:
    def __init__(self):
        self.said, self.current_text = [], ""
        self.cancelled = threading.Event()

    def say(self, text, expression):
        if self.cancelled.is_set():
            return False
        self.said.append(text)
        return True

    def stop(self):
        self.cancelled.set()


class KwsFlowTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        svc = self.svc = object.__new__(TalkService)
        svc.settings = Settings.from_env({"BRONE_KWS_MODEL": "halo_brone.onnx"})
        svc.telemetry = FakeTelemetry()
        svc.recorder = KwsRecorder()
        svc.transcriber = FakeTranscriber()
        svc.speaker = KwsSpeaker()
        svc.engine = FakeEngine()
        svc.session = Session()
        svc.runtime_dir = self.dir
        svc.kws = WakeWord(Path("x.onnx"), 0.5, predictor=lambda chunk: 0.0)
        svc.kws_session = svc.kws
        svc.kws_interrupt = None
        svc._woken, svc._interrupt, svc._answer_thread, svc._convo_until = False, None, None, 0.0

    def tearDown(self):
        self._tmp.cleanup()

    def queue(self, *texts):
        for i, text in enumerate(texts):
            wav = self.dir / f"in-{i}-{len(self.svc.recorder.queue)}.wav"
            wav.write_bytes(b"")
            self.svc.recorder.queue.append(FakeCapture(wav))
            self.svc.transcriber.queue.append(text)

    def test_sleeps_without_wake_word_and_never_runs_stt(self):
        self.queue("Brone, UB ada di mana?")  # nama di teks tidak membangunkan Bron di mode KWS
        self.svc.turn()
        self.assertEqual(self.svc.speaker.said, [])
        self.assertEqual(self.svc.transcriber.queue, ["Brone, UB ada di mana?"])

    def test_session_answers_many_questions_without_wake_word(self):
        self.svc.recorder.wakes = [True]
        self.queue("siapa rektor UB sekarang", "dan dekan FILKOM siapa")
        self.svc.turn()
        self.assertEqual(self.svc.speaker.said, [messages.SAY_WAKE_SESSION, "JAWAB siapa rektor UB sekarang"])
        self.assertEqual(self.svc.recorder.starts[0], 3600.0)  # sesi tanpa batas: batas mulai bicara 1 jam
        self.assertTrue(self.svc.session.awaiting_question)  # sesi masih terbuka
        self.svc.turn()  # tanpa wake word
        self.assertEqual(self.svc.engine.calls, ["siapa rektor UB sekarang", "dan dekan FILKOM siapa"])
        self.assertEqual(self.svc.recorder.starts[1], 3600.0)

    def test_session_listens_with_session_detector(self):
        """Di dalam sesi, "halo brone" ulang dipantau detektor sesi (model/ambang sesi), bukan detektor tidur."""
        self.svc.kws_session = WakeWord(Path("y.onnx"), 0.5, predictor=lambda chunk: 0.0)
        self.svc.recorder.wakes = [True]
        self.queue("siapa rektor UB sekarang")
        self.svc.turn()
        self.assertIs(self.svc.recorder.detectors[0], self.svc.kws_session)

    def test_session_ends_only_on_selesai_brone(self):
        self.svc.recorder.wakes = [True]
        self.queue("siapa rektor UB sekarang", "selesai", "diam", "stop", "selesai brone")
        self.svc.turn()
        for _ in range(3):  # "selesai", "diam", "stop" tanpa nama tidak mengakhiri sesi
            self.svc.turn()
            self.assertTrue(self.svc.session.awaiting_question)
        self.svc.turn()  # "selesai brone"
        self.assertEqual(self.svc.speaker.said[-1], messages.SAY_STOP)
        self.assertFalse(self.svc.session.awaiting_question)
        self.assertEqual(self.svc.engine.calls, ["siapa rektor UB sekarang", "selesai", "diam", "stop"])

    def test_silence_does_not_put_session_to_sleep(self):
        self.svc.recorder.wakes = [True]
        self.svc.turn()  # sapaan; record() -> None (tidak ada ucapan)
        self.svc.session.awaiting_since -= 10_000  # sunyi berjam-jam
        self.svc._expire_await()
        self.assertTrue(self.svc.session.awaiting_question)
        self.assertEqual(self.svc.speaker.said, [messages.SAY_WAKE_SESSION])

    def test_window_over_goes_back_to_sleep(self):
        self.svc.recorder.wakes = [True]
        self.queue("siapa rektor UB sekarang", "obrolan setelah jendela")
        self.svc.turn()
        self.svc._convo_until = time.monotonic() - 1  # jendela habis selagi menjawab
        self.svc.session.end_wait()
        self.svc._continue_conversation()
        self.assertFalse(self.svc.session.awaiting_question)
        self.svc.turn()  # tidur: wake word tidak terdengar -> ucapan tidak diproses
        self.assertEqual(self.svc.engine.calls, ["siapa rektor UB sekarang"])

    def test_halo_brone_inside_window_says_ya_again_and_restarts(self):
        svc = self.svc
        svc.recorder.wakes = [True]
        self.queue("siapa rektor UB sekarang")
        svc.recorder.queue.append("WAKE")
        svc.turn()
        svc.turn()  # "halo brone" terdengar oleh KWS saat merekam: sapaan lagi, sesi tetap terbuka
        self.assertEqual(svc.speaker.said, [messages.SAY_WAKE_SESSION, "JAWAB siapa rektor UB sekarang",
                                            messages.SAY_WAKE_SESSION])
        self.assertTrue(svc.session.awaiting_question)

    def test_name_at_end_without_halo_is_not_a_new_wake(self):
        self.svc.recorder.wakes = [True]
        self.queue("Udah, BRONE.")
        self.svc.turn()
        self.assertEqual(self.svc.speaker.said[0], messages.SAY_WAKE_SESSION)
        self.assertEqual(len(self.svc.engine.calls), 1)  # dijawab, bukan "Ya?" kedua
        self.assertNotEqual(self.svc.speaker.said[-1], messages.SAY_WAKE_SESSION)

    def test_halo_brone_text_fallback_says_ya(self):
        self.svc.recorder.wakes = [True]
        self.queue("Alo, BRONE.")
        self.svc.turn()
        self.assertEqual(self.svc.speaker.said, [messages.SAY_WAKE_SESSION, messages.SAY_WAKE_SESSION])
        self.assertEqual(self.svc.engine.calls, [])

    def test_name_prefix_in_question_is_stripped(self):
        self.svc.recorder.wakes = [True]
        self.queue("Halo Brone, di mana gedung FILKOM?")
        self.svc.turn()
        self.assertEqual(self.svc.engine.calls, ["di mana gedung FILKOM?"])

    def test_interrupt_cancels_answer_and_reopens_question_window(self):
        svc = self.svc
        svc.kws_interrupt = WakeWord(Path("x.onnx"), 0.5, predictor=lambda chunk: 0.9)
        release = threading.Event()

        def slow_answer(text, stt, **kw):
            release.wait(2)
            return {"route": "faq", "response": "JAWAB LAMBAT", "expression": "happy", "meta": {}}

        svc.engine.answer = slow_answer
        svc.recorder.wakes = [True]
        self.queue("berapa biaya kuliah di UB")
        svc.turn()
        release.set()
        self.assertEqual(svc.speaker.said, [messages.SAY_WAKE_SESSION])  # jawaban lambat tidak diucapkan
        self.assertTrue(svc._woken)
        self.assertEqual(svc.recorder.silences, 1)
        self.queue("kapan wisuda UB berikutnya")
        svc.kws_interrupt = None
        svc.engine = FakeEngine()
        svc.turn()  # langsung "Ya?" tanpa wake word
        self.assertEqual(svc.speaker.said[1:], [messages.SAY_WAKE_SESSION, "JAWAB kapan wisuda UB berikutnya"])

    def test_ask_back_reply_is_accepted_without_wake_word(self):
        svc = self.svc
        replies = iter([
            {"route": "obrolan", "response": "Baik! Kamu sendiri gimana?", "expression": "happy",
             "meta": {}, "ask_back": True},
            {"route": "obrolan", "response": "Syukurlah.", "expression": "happy", "meta": {}},
        ])
        svc.engine.answer = lambda text, stt, **kw: next(replies)
        svc.recorder.wakes = [True]
        self.queue("apa kabar", "aku juga baik")
        svc.turn()
        self.assertTrue(svc.session.social)
        svc.turn()
        self.assertEqual(svc.speaker.said[-1], "Syukurlah.")
        self.assertFalse(svc.session.social)  # kembali ke jendela percakapan biasa
        self.assertTrue(svc.session.awaiting_question)


if __name__ == "__main__":
    unittest.main()


class NearMissLog(unittest.TestCase):
    """3 Des 2026: percobaan "halo brone" yang nyaris (skor >= near_threshold, < threshold) dicatat."""

    def run_scores(self, values, near=0.2):
        log = Path(tempfile.mkdtemp()) / "kws_scores.jsonl"
        it = iter(values)
        ww = WakeWord(Path("x.onnx"), 0.5, predictor=lambda chunk: next(it), near_threshold=near,
                      label="dengar", score_log=log)
        fired = [ww.feed(np.zeros(1280, np.float32)) for _ in values]
        ww.reset()
        rows = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
        return fired, rows

    def test_near_miss_logged_once_with_peak(self):
        fired, rows = self.run_scores([0.0, 0.25, 0.41, 0.3, 0.05, 0.0])
        self.assertFalse(any(fired))
        self.assertEqual([(r["kind"], r["score"], r["label"]) for r in rows], [("near", 0.41, "dengar")])

    def test_wake_logged_and_not_counted_as_near(self):
        fired, rows = self.run_scores([0.3, 0.7, 0.1])
        self.assertTrue(fired[1])
        self.assertEqual([r["kind"] for r in rows], ["wake"])

    def test_pending_near_flushed_on_reset_and_disabled_at_zero(self):
        _, rows = self.run_scores([0.1, 0.35])
        self.assertEqual([(r["kind"], r["score"]) for r in rows], [("near", 0.35)])
        _, rows = self.run_scores([0.35, 0.0], near=0.0)
        self.assertEqual(rows, [])


class SessionThreshold(unittest.TestCase):
    """3 Des 2026: di dalam sesi (watch) dipakai ambang sesi yang lebih tinggi daripada ambang tidur."""

    def test_watch_uses_session_threshold(self):
        ww = WakeWord(Path("x.onnx"), 0.22, predictor=lambda chunk: 0.35, session_threshold=0.5)
        self.assertTrue(ww.feed(np.zeros(KWS_CHUNK, np.float32)))  # tidur: 0,35 >= 0,22
        blocks = [np.zeros(KWS_CHUNK, np.float32)] * 3
        self.assertEqual(len(list(watch(iter(blocks), ww))), 3)  # sesi: 0,35 < 0,5 -> tidak WakeHeard

    def test_watch_still_hears_clear_wake(self):
        ww = WakeWord(Path("x.onnx"), 0.22, predictor=lambda chunk: 0.8, session_threshold=0.5)
        with self.assertRaises(WakeHeard):
            list(watch(iter([np.zeros(KWS_CHUNK, np.float32)]), ww))

    def test_default_session_threshold_equals_threshold(self):
        self.assertEqual(WakeWord(Path("x.onnx"), 0.4, predictor=lambda c: 0.0).session_threshold, 0.4)
