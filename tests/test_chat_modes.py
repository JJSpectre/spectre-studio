"""Chat has Explain, Solve and Ask anything. Code and Agent live on the Code page (C7f).

Run from the project folder:  python -m unittest discover -s tests -v
Reads study_chat.html only.
"""

import re
import unittest
from pathlib import Path

PAGE = (Path(__file__).resolve().parent.parent / "study_chat.html").read_text(encoding="utf-8")


class ChatModes(unittest.TestCase):
    def test_the_mode_menu_offers_explain_solve_and_ask_anything(self):
        menu = re.search(r'<select id="mode">(.*?)</select>', PAGE, re.S)
        self.assertIsNotNone(menu)
        self.assertEqual(re.findall(r'<option value="([a-z]+)"', menu.group(1)), ["explain", "solve", "general"])

    def test_chat_has_no_agent_workspace_or_code_attach(self):
        for marker in ('id="workspaceCard"', 'id="workspacePick"', 'id="attachCode"', 'id="codeFile"',
                       'id="codeNotes"'):
            self.assertNotIn(marker, PAGE)


if __name__ == "__main__":
    unittest.main()
