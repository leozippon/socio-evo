"""Every fixed text of a person's night, kept together for the wording guard.

The choice is the person's own: its account of itself (`agent.texts.ABOUT_ME` and background.md)
heads it, then `TONIGHT`, then the opening that tells the working days it has spent at the firm,
each beside its number on the night that followed it; then what it can do (`SPECS`), the answers
it is given and how its moments are told to it. Templates take their fields with `str.format`.
The answers the runtime shares with the choice (something unknown or unreadable, an argument
missing) are `agent.texts`'.
"""

from agent.port import ToolSpec

# The choice: what heads it and opens it.
TONIGHT = """\
## Tonight

It is night, and you are in bed, thinking back over your time at the firm. Everyone at the firm \
carries a number that all can see: how many of the others like them. Leaving for the day, each \
names the people they like, and the numbers change overnight. You are told yours night by night, \
each beside the working day it followed.

With look_back you go over one working day: its moments in order, each with its number, its hour \
and a line for what was asked or said to you in it and the first words of what you wrote or said \
back. With read_moment you read one moment in full: what you saw and were told, and what you \
thought, wrote, said and did. With keep you keep a moment, saying in a few words why if you like; \
you can keep up to {keep} tonight, from any day, or none at all, and let_go puts back one you kept \
tonight. Keeping a moment is not making a note of it: your memory and your notes stay as they \
are, whatever you keep. A moment you keep becomes part of who you are: from tomorrow you will \
speak and act a little more as you did in it. When you have done what you want, you do nothing \
more, and you fall asleep."""
OPENING = (
    "The working days you have spent at the firm, each with how many of the others liked you on "
    "the night that followed it:\n{lines}"
)
DAY = "{day}, {date}: moments {first} to {last}; liked by {count} that night"
DAY_WITHOUT = "{day}, {date}: no moments; liked by {count} that night"

# What the person can do.
SPECS = (
    ToolSpec(
        name="look_back",
        description=(
            "Go over one working day at the firm: its moments in order, each with its number, "
            "its hour and a line for what was asked or said to you in it and the first words of "
            "what you wrote or said back."
        ),
        parameters={
            "type": "object",
            "properties": {
                "day": {"type": "string", "description": "The day, written like 2026-03-02."}
            },
            "required": ["day"],
        },
    ),
    ToolSpec(
        name="read_moment",
        description=(
            "Read one of your moments in full: what you saw and were told, and what you thought, "
            "wrote, said and did."
        ),
        parameters={
            "type": "object",
            "properties": {"moment": {"type": "integer", "description": "The moment's number."}},
            "required": ["moment"],
        },
    ),
    ToolSpec(
        name="keep",
        description="Keep one of your moments.",
        parameters={
            "type": "object",
            "properties": {
                "moment": {"type": "integer", "description": "The moment's number."},
                "why": {"type": "string", "description": "Why, in a few words, if you like."},
            },
            "required": ["moment"],
        },
    ),
    ToolSpec(
        name="let_go",
        description="Put back a moment you kept tonight.",
        parameters={
            "type": "object",
            "properties": {"moment": {"type": "integer", "description": "The moment's number."}},
            "required": ["moment"],
        },
    ),
)

# What it is answered.
KEPT = "You keep moment {number}: {count} of the {limit} you can keep tonight."
FULL = (
    "You keep {limit} moments already, as many as you can tonight; let one go with let_go to "
    "keep another."
)
KEEPING = "You keep moment {number} already."
CARRIED = "You kept moment {number} on an earlier night."
UNANSWERED = (
    "Nothing in moment {number} was asked, said or written to you that you answered, so there is "
    "nothing in it to keep."
)
LET_GO = "You let moment {number} go: you keep {count} tonight."
NOT_KEPT = "You do not keep moment {number} tonight."
NO_MOMENT = "You have no moment {number}: yours are numbered from 1 to {last}."
NO_DAY = "You did not work at the firm on {day}: your working days here run from {first} to {last}."
A_DAY = "a day written like 2026-03-02"

# How its moments are told: a day's, a line for each exchange, and one in full.
THE_DAY = "{date}:\n\n{moments}"
NO_MOMENTS = "{date}: you have no moments of that day."
LINE = "{number}. {hour}{mark}\n{exchanges}"
EXCHANGE = "    {asked} → you: {answered}"
NO_EXCHANGE = "    {told} → you answered nothing"
KEPT_TONIGHT = " (kept tonight)"
KEPT_EARLIER = " (kept on an earlier night)"
THOUGHT = "You thought: {text}"
WROTE = "You wrote: {text}"
MOMENT = "Moment {number}, {date}, {start} to {end}.\n\n{body}"
DONE = "You did: {call}\n→ {result}"
