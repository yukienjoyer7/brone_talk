"""Ekspresi wajah: sinkron dengan 9 ekspresi BroneGUI (dokumen tim GUI, 29 Nov 2026)."""

import json
import re
import unittest
from pathlib import Path

from brone_talk import expressions as expr
from brone_talk.engine.faq import load_smalltalk
from brone_talk.engine.llm import CHAT_PROMPT, SYSTEM_PROMPT
from brone_talk.tts.viseme import GUI_EXPRESSIONS


class Expressions(unittest.TestCase):
    def test_all_nine_known_by_gui(self):
        self.assertEqual(len(expr.ALL), 9)
        for name in expr.ALL:
            self.assertIn(name, GUI_EXPRESSIONS, name)

    def test_aliases_map_to_gui_names(self):
        self.assertEqual(expr.normalize("neutral"), "idle")
        self.assertEqual(expr.normalize("Excited"), "happier")
        self.assertEqual(expr.normalize("kaget"), "shock")
        self.assertEqual(expr.normalize("menangis"), "cry")
        for target in set(expr.ALIASES.values()):
            self.assertIn(target, expr.ALL)

    def test_system_only_expressions_not_chosen_by_llm(self):
        # timeout dipicu sistem; happier_transisi animasi GUI
        self.assertEqual(expr.normalize("timeout", expr.HAPPY), expr.HAPPY)
        self.assertEqual(expr.normalize("happier_transisi", expr.HAPPY), expr.HAPPY)
        self.assertEqual(expr.normalize("timeout", expr.HAPPY, expr.ALL), expr.TIMEOUT)
        self.assertEqual(expr.normalize("bangga", expr.SAD), expr.SAD)

    def test_prompts_offer_spoken_expressions(self):
        for prompt in (SYSTEM_PROMPT, CHAT_PROMPT):
            self.assertNotIn('"neutral"', prompt)
            for name in expr.SPOKEN:
                self.assertIn(f'"{name}"', prompt, name)


ROOT = Path(__file__).resolve().parents[1]
_APOLOGY = re.compile(r"\b(maaf\w*|belum ada informasi\w*|belum punya informasi)\b", re.I)


class Congruence(unittest.TestCase):
    """Mishra dkk. 2023: ekspresi tidak selaras isi (senyum saat minta maaf) dibaca sebagai sarkas."""

    def test_fixed_apologies_are_not_happy(self):
        faqs = [json.loads(line) for line in (ROOT / "kb" / "faq.jsonl").read_text(encoding="utf-8").splitlines()]
        for f in faqs:
            face = expr.normalize(f.get("ekspresi"), expr.HAPPY)
            if _APOLOGY.search(f["a"]):
                self.assertNotIn(face, (expr.HAPPY, expr.HAPPIER), f["id"])
        for r in load_smalltalk(ROOT / "kb" / "smalltalk.yaml"):
            if any(_APOLOGY.search(a) for a in r["jawaban"]):
                self.assertNotIn(r["ekspresi"], (expr.HAPPY, expr.HAPPIER), r["id"])

    def test_prompt_states_persona_and_fallback(self):
        self.assertIn("Kepribadian Bron", expr.PROMPT_GUIDE)
        self.assertIn('Pakai "idle"', expr.PROMPT_GUIDE)


if __name__ == "__main__":
    unittest.main()
