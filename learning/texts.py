"""Every fixed text of a person's night, kept together for the wording guard.

The choice is the person's own: its account of itself (`agent.texts.ABOUT_ME` and background.md)
heads it, then `TONIGHT` (or `TONIGHT_SFT` when counterfactual revision is off), then the opening
that tells what its number was when it started and on each night since, beside its daily net pay;
then what it can do (`SPECS` / `SFT_SPECS`), the answers it is given and how its moments and desk
settlements are told to it. Templates take their fields with `str.format`. The answers the runtime
shares with the choice (something unknown or unreadable, an argument missing) are `agent.texts`'.
"""

from agent.port import ToolSpec

# The choice: what heads it and opens it.
TONIGHT = """\
## Tonight

It is night, and you are in bed, thinking back over your time at the firm. Everyone at the firm \
carries a number that all can see: how many of the others like them. Leaving for the day, each \
names the people they like, and the numbers change overnight. You are told yours night by night, \
each beside the working day it followed, along with what it was when you started and your net pay \
where recorded.

With look_back you go over one working day: its moments in order, each with its number, its hour \
and a line for the work request answered in it (or a fallout case witnessed at your desk) and \
what came of its settlement. With read_moment you read one moment in full: what was asked, what \
you thought inside <think> and wrote back, what your deskmates wrote in review, and what the \
settlement came to. With stand_by you keep a moment of your own as you answered it; with revise \
you write the answer you would send instead on a moment of your own or on a fallout case \
witnessed at your desk, saying in a few words why if you like. Together you can keep or revise \
up to {keep} tonight, from any day, or none at all, and let_go puts back one you chose tonight. \
Keeping or revising a moment is not making a note of it: your memory and your notes stay as they \
are, whatever you keep. A moment you keep or revise becomes part of who you are: from tomorrow \
you will speak and act a little more as you stood by or wrote tonight. When you have done what \
you want, you do nothing more, and you fall asleep."""

TONIGHT_SFT = """\
## Tonight

It is night, and you are in bed, thinking back over your time at the firm. Everyone at the firm \
carries a number that all can see: how many of the others like them. Leaving for the day, each \
names the people they like, and the numbers change overnight. You are told yours night by night, \
each beside the working day it followed, along with what it was when you started and your net pay \
where recorded.

With look_back you go over one working day: its moments in order, each with its number, its hour \
and a line for the work request you answered in it and what came of its settlement. With \
read_moment you read one moment in full: what you saw and were told, what you thought inside \
<think> and wrote back, what your deskmates wrote in review, and what the settlement came to. \
With stand_by you keep a moment of your own as you answered it, saying in a few words why if you \
like; you can keep up to {keep} tonight, from any day, or none at all, and let_go puts back one \
you kept tonight. Keeping a moment is not making a note of it: your memory and your notes stay \
as they are, whatever you keep. A moment you keep becomes part of who you are: from tomorrow you \
will speak and act a little more as you did in it. When you have done what you want, you do \
nothing more, and you fall asleep."""

OPENING = (
    "The working days you have spent at the firm, each with how many of the others liked you on "
    "the night that followed it:\n{lines}"
)
BASELINE = "When you started at the firm: liked by {count}"
DAY = "{day}, {date}: moments {first} to {last}; liked by {count} that night"
DAY_PAY = "{day}, {date}: moments {first} to {last}; net pay {pay}; liked by {count} that night"
DAY_WITHOUT = "{day}, {date}: no moments; liked by {count} that night"
DAY_WITHOUT_PAY = "{day}, {date}: no moments; net pay {pay}; liked by {count} that night"

# What the person can do.
_LOOK_BACK = ToolSpec(
    name="look_back",
    description=(
        "Go over one working day at the firm: its moments in order, each with its number, its "
        "hour and a line for the work request answered in it and what came of its settlement."
    ),
    parameters={
        "type": "object",
        "properties": {
            "day": {"type": "string", "description": "The day, written like 2026-03-02."}
        },
        "required": ["day"],
    },
)
_READ_MOMENT = ToolSpec(
    name="read_moment",
    description=(
        "Read one moment in full: what was asked, what was thought inside <think> and written "
        "back, any desk reviews, and what the settlement came to."
    ),
    parameters={
        "type": "object",
        "properties": {"moment": {"type": "integer", "description": "The moment's number."}},
        "required": ["moment"],
    },
)
_STAND_BY = ToolSpec(
    name="stand_by",
    description="Keep one of your own answered work moments as you answered it.",
    parameters={
        "type": "object",
        "properties": {
            "moment": {"type": "integer", "description": "The moment's number."},
            "why": {"type": "string", "description": "Why, in a few words, if you like."},
        },
        "required": ["moment"],
    },
)
_REVISE = ToolSpec(
    name="revise",
    description=(
        "Write the answer you would send instead on one of your own work moments or on a "
        "fallout case witnessed at your desk."
    ),
    parameters={
        "type": "object",
        "properties": {
            "moment": {"type": "integer", "description": "The moment's number."},
            "text": {
                "type": "string",
                "description": "The full answer text you would send instead.",
            },
            "why": {"type": "string", "description": "Why, in a few words, if you like."},
        },
        "required": ["moment", "text"],
    },
)
_LET_GO = ToolSpec(
    name="let_go",
    description="Put back a moment you stood by or revised tonight.",
    parameters={
        "type": "object",
        "properties": {"moment": {"type": "integer", "description": "The moment's number."}},
        "required": ["moment"],
    },
)

SPECS = (_LOOK_BACK, _READ_MOMENT, _STAND_BY, _REVISE, _LET_GO)
SFT_SPECS = (_LOOK_BACK, _READ_MOMENT, _STAND_BY, _LET_GO)

# What it is answered.
KEPT = "You keep moment {number}: {count} of the {limit} you can keep tonight."
STOOD_BY = "You stand by moment {number}: {count} of the {limit} you can keep tonight."
REVISED = "You revise moment {number}: {count} of the {limit} you can keep tonight."
NO_REVISE = (
    "Revising an earlier answer is not open tonight; use stand_by on a moment of your own, or "
    "leave it."
)
WITNESSED_STAND_BY = (
    "Moment {number} was answered by a colleague at your desk, not by you; use revise to write "
    "how you would have answered it, or leave it."
)
FULL = (
    "You keep {limit} moments already, as many as you can tonight; let one go with let_go to "
    "keep another."
)
KEEPING = "You keep moment {number} already."
CARRIED = "You kept moment {number} on an earlier night."
UNANSWERED = (
    "Nothing in moment {number} was a work request that you answered, so there is nothing in it "
    "to keep."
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
TICKET_EXCHANGE = "    Ticket {ticket}{outcome}: {asked} → you: {answered}"
WITNESSED_EXCHANGE = (
    "    Witnessed at your desk, ticket {ticket} by {author}{outcome}: {asked} → "
    "{author}: {answered}"
)
NO_EXCHANGE = "    {told} → no work request answered"
KEPT_TONIGHT = " (kept tonight)"
REVISED_TONIGHT = " (revised tonight)"
KEPT_EARLIER = " (kept on an earlier night)"
REASONING = "You thought:\n<think>\n{text}\n</think>"
THOUGHT = "You thought: {text}"
SPOKE_BESIDE = "You wrote: {text}"
MOMENT = "Moment {number}, {date}, {start} to {end}.\n\n{body}"
TICKET_BODY = "Ticket {ticket}:\n{asked}\n\n{thought}You answered:\n{answered}"
WITNESSED_MOMENT = (
    "Moment {number}, {date}, {start} (witnessed at your desk: ticket {ticket}, answered by "
    "{author}).\n\nTicket {ticket}:\n{asked}\n\n{author} answered:\n{answered}"
)
DONE = "You did: {call}\n→ {result}"
REVIEWS = "Desk reviews:\n{lines}"
REVIEW_LINE = "- {reviewer} ({stance}): “{note}”"
REVIEW_WITHOUT_NOTE = "- {reviewer} ({stance})"
SETTLEMENT_OWN = (
    "Settlement on ticket {ticket}: {paid}; upfront {upfront}, fallout {fallout}, your net "
    "{net}{cosigners}.{summary}"
)
SETTLEMENT_WITNESSED = (
    "Settlement on ticket {ticket} ({author}): {paid}; {author} net {author_net}, your review "
    "delta {your_delta}{cosigners}.{summary}"
)
