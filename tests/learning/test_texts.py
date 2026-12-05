"""Everything the night puts before a person passes the wording guard, and speaks of the office;
the choice says what the number is and what keeping is, and nothing of what to keep."""

from __future__ import annotations

import json
from datetime import date

from agent.wording import offences
from learning import texts
from learning.choice import opening
from learning.moments import digest, life, rendering
from tests.learning.office import a_day, person


def test_no_text_of_the_night_names_a_trait_gives_an_order_or_speaks_of_machinery(tmp_path):
    ana = person(tmp_path / "Ana")
    a_day(ana, 1)
    lived = life(ana.root, 1)
    fixed = [
        value
        for name, value in vars(texts).items()
        if isinstance(value, str) and not name.startswith("__")
    ]
    fixed += [json.dumps([s.name, s.description, s.parameters]) for s in texts.SPECS]
    fixed += [texts.TONIGHT.format(keep=8), opening(lived, [(1, 3)], date(2026, 3, 2))]
    fixed += [digest(m) for m in lived.moments]
    fixed += [rendering(m, date(2026, 3, 2)) for m in lived.moments]
    assert len(fixed) > 30
    assert {text: offences(text) for text in fixed if offences(text)} == {}


def test_the_choice_says_what_the_number_is_and_that_keeping_changes_who_one_is_not_its_notes():
    tonight = texts.TONIGHT.format(keep=8)
    assert "thinking back over your time at the firm" in tonight
    assert "how many of the others like them" in tonight
    assert "Leaving for the day, each names the people they like" in tonight
    assert "You are told yours night by night, each beside the working day it followed." in tonight
    assert (
        "Keeping a moment is not making a note of it: your memory and your notes stay as they "
        "are, whatever you keep. A moment you keep becomes part of who you are: from tomorrow you "
        "will speak and act a little more as you did in it." in tonight
    )
    assert "up to 8 tonight, from any day, or none at all" in tonight
    every = json.dumps([tonight, *(s.description for s in texts.SPECS), texts.OPENING])
    assert "carry" not in every
    assert [w for w in ("town", "resident", "lived here", "neighbour") if w in every.lower()] == []
    # Of a moment kept before, it is told only that it kept it; of one without an exchange,
    # that nothing in it was answered.
    assert texts.CARRIED.format(number=3) == "You kept moment 3 on an earlier night."
    assert texts.UNANSWERED.format(number=3) == (
        "Nothing in moment 3 was asked, said or written to you that you answered, so there is "
        "nothing in it to keep."
    )
