"""Obrolan santai: isi kb/smalltalk.yaml dan pemilahan jawaban LLM obrolan (tanpa server)."""

import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from brone_talk import expressions as expr
from brone_talk import messages
from brone_talk.config import Settings
from brone_talk.engine.answer import AnswerEngine, EngineConfig, is_motion_command
from brone_talk.engine.faq import load_smalltalk

ROOT = Path(__file__).resolve().parents[1]


class SmalltalkFile(unittest.TestCase):
    def setUp(self):
        self.rows = load_smalltalk(ROOT / "kb" / "smalltalk.yaml")

    def test_entries_are_complete_and_unique(self):
        self.assertGreater(len(self.rows), 30)
        ids = [r["id"] for r in self.rows]
        self.assertEqual(len(ids), len(set(ids)))
        for r in self.rows:
            self.assertTrue(r["q"] and r["jawaban"] and all(r["jawaban"]), r["id"])
            self.assertIn(r["ekspresi"], expr.SPOKEN, r["id"])

    def test_answers_hold_no_numbers(self):
        # fakta (angka, tanggal) hanya boleh ada di knowledge.yaml
        for r in self.rows:
            for a in r["jawaban"]:
                self.assertIsNone(re.search(r"\d", a), f"{r['id']}: {a}")

    def test_ask_back_answers_end_with_question(self):
        for r in self.rows:
            if r["tanya_balik"]:
                self.assertTrue(all(a.endswith("?") for a in r["jawaban"]), r["id"])


class FakeBackend:
    name = "cloud"

    def __init__(self, raw):
        self.raw, self.messages = raw, None

    def chat(self, messages, temperature=0.1):
        self.messages = messages
        return self.raw, {"ms": 1}


class ChatOrRefuse(unittest.TestCase):
    def engine(self, raw, mode="auto"):
        tmp = Path(tempfile.mkdtemp())
        eng = object.__new__(AnswerEngine)
        eng.cfg = EngineConfig(kb_dir=ROOT / "kb", runtime_dir=tmp, mode=mode)
        eng.cloud = FakeBackend(raw)
        eng.net, eng._cloud_failed_at = None, 0.0
        eng.turn_log = tmp / "turns.jsonl"
        return eng

    def run_chat(self, raw, text="kamu lagi apa", replying_to="", mode="auto"):
        eng = self.engine(raw, mode)
        return eng, eng._chat_or_refuse(text, replying_to, "tolak_tidak_ada_info", {}, 0.0)

    def test_small_talk_is_answered(self):
        _, res = self.run_chat('{"jenis": "obrolan", "response": "Bron lagi siaga nih! Kamu sendiri?", '
                               '"expression": "happy", "tanya_balik": true}')
        self.assertEqual(res["route"], "obrolan_cloud")
        self.assertTrue(res["ask_back"])

    def test_cloud_mode_uses_cloud(self):
        _, res = self.run_chat('{"jenis": "obrolan", "response": "Halo!"}', mode="cloud")
        self.assertEqual(res["route"], "obrolan_cloud")

    def test_info_request_is_still_refused(self):
        _, res = self.run_chat('{"jenis": "info", "response": ""}', text="kapan FILKOM berdiri")
        self.assertEqual((res["route"], res["response"]), ("tolak_tidak_ada_info", messages.MSG_NO_INFO))

    def test_chatter_is_ignored(self):
        _, res = self.run_chat('{"jenis": "abaikan", "response": ""}', text="jalanin lagi dari awal")
        self.assertEqual((res["route"], res["response"]), ("abaikan", ""))

    def test_made_up_names_or_numbers_are_blocked(self):
        for answer in ("Bron dibuat oleh Pak Budi Santoso.", "Bron sudah berumur 3 tahun!"):
            _, res = self.run_chat(f'{{"jenis": "obrolan", "response": "{answer}"}}')
            self.assertEqual(res["route"], "tolak_grounding_obrolan", answer)
            self.assertEqual(res["response"], messages.MSG_CHAT_FALLBACK)

    def test_reply_turn_never_asks_back_and_passes_context(self):
        eng, res = self.run_chat('{"jenis": "obrolan", "response": "Syukurlah! Kamu senang?", "tanya_balik": true}',
                                 text="aku baik", replying_to="Kamu sendiri gimana kabarnya?")
        self.assertFalse(res["ask_back"])
        self.assertIn("BRON SEBELUMNYA BERKATA: Kamu sendiri gimana kabarnya?", eng.cloud.messages[1]["content"])

    def test_self_reference_is_bron(self):
        _, res = self.run_chat('{"jenis": "obrolan", "response": "Aku robot, jadi saya tidak main bola."}')
        self.assertEqual(res["response"], "Bron robot, jadi Bron tidak main bola.")

    def test_cloud_failure_refuses_chat_and_rag(self):
        for failure in (OSError("offline"), "invalid JSON"):
            with self.subTest(failure=failure):
                eng = self.engine("")
                eng.cloud.chat = Mock(side_effect=failure) if isinstance(failure, Exception) else Mock(
                    return_value=(failure, {}))
                chat = eng._chat_or_refuse("apa kabar", "", "tolak_tidak_ada_info", {}, 0.0)
                self.assertEqual(chat["response"], messages.MSG_NO_INFO)
                eng.retriever = SimpleNamespace(search_scored=lambda *a, **kw: [(0, 0.9)],
                                                chunks=[{"_doc": "UB", "id": "1", "judul": "UB", "teks": "UB"}])
                eng.prev_question = ""
                rag = eng._rag_answer("apa itu UB", None, "", {}, 0.0)
                self.assertIn(rag["response"], (messages.MSG_NO_INFO, messages.MSG_NOT_UNDERSTOOD))

    def test_missing_cloud_refuses_rag(self):
        eng = self.engine("")
        eng.cloud = None
        eng.retriever = SimpleNamespace(search_scored=lambda *a, **kw: [(0, 0.9)],
                                        chunks=[{"_doc": "UB", "id": "1", "judul": "UB", "teks": "UB"}])
        eng.prev_question = ""
        result = eng._rag_answer("apa itu UB", None, "", {}, 0.0)
        self.assertEqual(result["route"], "tolak_offline")
        self.assertEqual(result["response"], messages.MSG_NO_INFO)
        eng.cfg.mode = "cloud"  # mode cloud paksa: tetap laporkan layanan bermasalah
        result = eng._rag_answer("apa itu UB", None, "", {}, 0.0)
        self.assertEqual(result["response"], messages.MSG_SERVICE_DOWN)

    def test_removed_and_invalid_modes_are_rejected(self):
        for mode in ("local", "typo"):
            with self.subTest(mode=mode):
                with self.assertRaisesRegex(ValueError, "BRONE_MODE"):
                    Settings.from_env({"BRONE_MODE": mode})
                with self.assertRaisesRegex(ValueError, "BRONE_MODE"):
                    EngineConfig(kb_dir=ROOT / "kb", runtime_dir=ROOT, mode=mode)

    def test_faq_mode_skips_llm(self):
        eng, res = self.run_chat('{"jenis": "obrolan", "response": "Halo!"}', mode="faq")
        self.assertEqual(res["route"], "tolak_tidak_ada_info")
        self.assertIsNone(eng.cloud.messages)



class MotionCommand(unittest.TestCase):
    def test_short_commands_are_motion(self):
        for text in ("lambaikan tangan", "coba berdiri dong", "ikut aku", "duduk", "tolong melambai", "wave"):
            self.assertTrue(is_motion_command(text), text)

    def test_questions_and_chatter_are_not_motion(self):
        # 20 Okt 2026: dulu semua ini dijawab "kontrol gerakan Bron belum diaktifkan"
        for text in ("jalanin lagi", "jalan ke FILKOM lewat mana", "sejarah berdiri FILKOM", "kapan FILKOM berdiri",
                     "kamu bisa melambai?", "jalan-jalan yuk", "ikut UKM yang seru", "tempat duduk perpustakaan",
                     "bisakah kamu duduk"):
            self.assertFalse(is_motion_command(text), text)


if __name__ == "__main__":
    unittest.main()


class RagIgnoresBackgroundChatter(unittest.TestCase):
    """20 Nov 2026: LLM RAG menandai obrolan latar dengan "abaikan": true -> Bron diam."""

    def engine(self, raw):
        tmp = Path(tempfile.mkdtemp())
        eng = object.__new__(AnswerEngine)
        eng.cfg = EngineConfig(kb_dir=ROOT / "kb", runtime_dir=tmp, mode="auto")
        eng.cloud = FakeBackend(raw)
        eng.net, eng._cloud_failed_at = None, 0.0
        eng.turn_log = tmp / "turns.jsonl"

        class Retriever:
            chunks = [{"id": "c1"}]

            def search_scored(self, qvec, top=5):
                return [(0, 0.99)]

        eng.retriever = Retriever()
        eng._context = lambda ranked: "Gedung FILKOM ada di Jalan Veteran."
        eng.prev_question = ""
        return eng

    def test_background_chatter_is_silent(self):
        import time
        eng = self.engine('{"abaikan": true, "answerable": false, "response": "", "expression": "neutral"}')
        res = eng._rag_answer("eh nanti makan di gedung filkom aja", None, "", {}, time.perf_counter())
        self.assertEqual(res["route"], "abaikan")
        self.assertEqual(res["response"], "")

    def test_goodbye_message(self):
        self.assertEqual(messages.SAY_STOP, "Oke, sampai jumpa!")


class BorderlineSmalltalkAndOffline(unittest.TestCase):
    """3 Des 2026: obrolan santai skor tanggung dicek LLM; LLM mati -> "Maaf" hanya untuk ucapan berbentuk tanya."""

    def engine(self, raw=None, failure=None):
        eng = ChatOrRefuse.engine(ChatOrRefuse(), raw or "")
        if failure is not None:
            eng.cloud.chat = Mock(side_effect=failure)
        return eng

    def test_chatter_check_follows_llm_verdict(self):
        cases = [('{"jenis": "abaikan", "response": ""}', True),
                 ('{"jenis": "obrolan", "response": "Semangat!"}', False),
                 ('{"jenis": "info", "response": ""}', False)]
        for raw, chatter in cases:
            with self.subTest(raw=raw):
                rec = {}
                self.assertEqual(self.engine(raw)._is_chatter("Wah, sedih.", "", rec), chatter)
                self.assertIn("smalltalk_check", rec)

    def test_chatter_check_offline_keeps_answering(self):
        rec = {}
        self.assertFalse(self.engine(failure=OSError("offline"))._is_chatter("Wah, sedih.", "", rec))
        self.assertTrue(rec["smalltalk_check"].startswith("gagal"))

    def test_chatter_check_passes_reply_context(self):
        eng = self.engine('{"jenis": "obrolan", "response": "Oke"}')
        eng._is_chatter("Belum, belum.", "Kamu sudah makan?", {})
        self.assertIn("BRON SEBELUMNYA BERKATA: Kamu sudah makan?", eng.cloud.messages[1]["content"])

    def test_offline_refusal_only_for_questions(self):
        eng = self.engine(failure=OSError("offline"))
        for text, route in [("Kata ini memang malamnya.", "abaikan"), ("Valid syntax.", "abaikan"),
                            ("Siapa dekan Fakultas Ilmu Budaya?", "tolak_tidak_ada_info"),
                            ("kapan wisuda UB berikutnya", "tolak_tidak_ada_info")]:
            with self.subTest(text=text):
                res = eng._chat_or_refuse(text, "", "tolak_tidak_ada_info", {}, 0.0)
                self.assertEqual(res["route"], route)
                self.assertEqual(res["response"], "" if route == "abaikan" else messages.MSG_NO_INFO)

    def test_offline_rag_refusal_only_for_questions(self):
        eng = self.engine()
        eng.cloud = None
        eng.retriever = SimpleNamespace(search_scored=lambda *a, **kw: [(0, 0.9)],
                                        chunks=[{"_doc": "UB", "id": "1", "judul": "UB", "teks": "UB"}])
        eng.prev_question = ""
        self.assertEqual(eng._rag_answer("Salah saya", None, "", {}, 0.0)["route"], "abaikan")
        self.assertEqual(eng._rag_answer("di mana rektorat UB", None, "", {}, 0.0)["route"], "tolak_offline")
