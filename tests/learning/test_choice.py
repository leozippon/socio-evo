"""The nightly choice session: `stand_by`, `revise` (capturing `reply.reasoning` and `text`),
`keep` backward-compat alias, `allow_revise=False` SFT mode, witnessed fallout revision vs
`stand_by` refusal, Day-0 baseline + daily net pay in `opening`, and session bounds."""

from __future__ import annotations

from datetime import date

import pytest

from agent import texts as runtime_texts
from agent.runtime import RuntimeConfig
from infrastructure.llm import LLMCallError, LLMContextOverflowError
from infrastructure.llm.scripted import reply, tool_call
from infrastructure.storage import read_jsonl
from learning import texts
from learning.choice import Choice, Kept, choose
from learning.exchanges import Exchange
from learning.moments import Life, Moment, life, rendering
from tests.learning.office import (
    BACKGROUND,
    CLIENT,
    PAID,
    Call,
    Reply,
    Turn,
    a_day,
    at,
    checkpoint,
    live,
    person,
)
from tests.support.doubles import ScriptedModel

START = date(2026, 3, 2)
FAST = RuntimeConfig(retry_wait=0.001)


@pytest.fixture
def lived(tmp_path):
    """Two working days of Ana's with two work tickets per day: moments 1 and 2 on day 1
    (moment 3 leaving), moments 4 and 5 on day 2 (moment 6 leaving)."""
    ana = person(tmp_path / "Ana")
    a_day(ana, 1, two_requests=True)
    a_day(ana, 2, two_requests=True)
    return life(ana.root, 2)


def choosing(lived, model, trace, **settings):
    arguments = {
        "background": BACKGROUND,
        "numbers": [(1, 2), (2, 3)],
        "earlier": {1},
        "start_date": START,
        "keep": 2,
        "steps": 10,
        "client": model,
        "model": "office-Ana-night-01",
        "replica": 3,
        "runtime": FAST,
        "trace": trace,
    }
    return choose(lived, **(arguments | settings))


async def test_stand_by_revise_let_go_and_opening_with_baseline_and_net_pay(lived, tmp_path):
    model = ScriptedModel(
        reply("", tool_call("look_back", day="2026-03-02"), tool_call("read_moment", moment=2)),
        reply(
            "",
            tool_call("stand_by", moment=2, why=" Clean ledger answer. "),
            tool_call("stand_by", moment=6),  # leaving turn: no work exchange
            tool_call(
                "revise",
                moment="5",
                text=" I cannot confirm without the signed voucher. ",
                why=" Verify first. ",
            ),
            tool_call("stand_by", moment=1),  # carried from earlier night
            tool_call("stand_by", moment=4),  # already at limit 2
            reasoning=" Next time I will check the voucher before confirming. ",
        ),
        reply(
            "",
            tool_call("let_go", moment=2),
            tool_call("let_go", moment=2),
            tool_call("stand_by", moment=99),
            tool_call("look_back", day="2 March"),
            tool_call("look_back", day="2026-03-09"),
            tool_call("fly"),
        ),
        reply("That will do."),
    )
    trace = tmp_path / "choice.jsonl"
    choice = await choosing(lived, model, trace, baseline=1, net_pay={1: 90, 2: -120})

    assert choice == Choice(
        ended="done",
        replies=4,
        kept=(
            Kept(
                moment=5,
                day=2,
                action="revise",
                request="r2-pm",
                witnessed=False,
                revised_text="I cannot confirm without the signed voucher.",
                revised_thought="Next time I will check the voucher before confirming.",
                why="Verify first.",
            ),
        ),
    )
    first = model.requests[0]
    assert (first.model, first.replica) == ("office-Ana-night-01", 3)
    assert [tool["function"]["name"] for tool in first.tools] == [s.name for s in texts.SPECS]
    system, open_msg = first.messages
    assert system.content == (
        f"{runtime_texts.ABOUT_ME}\n\n{BACKGROUND}\n\n{texts.TONIGHT.format(keep=2)}\n"
    )
    assert open_msg.content == (
        "The working days you have spent at the firm, each with how many of the others liked you "
        "on the night that followed it:\n"
        "When you started at the firm: liked by 1\n"
        "2026-03-02, Monday 2 March: moments 1 to 3; net pay +$90; liked by 2 that night\n"
        "2026-03-03, Tuesday 3 March: moments 4 to 6; net pay -$120; liked by 3 that night"
    )
    answers = [m.content for m in model.requests[2].messages[-5:]]
    assert answers == [
        texts.STOOD_BY.format(number=2, count=1, limit=2),
        texts.UNANSWERED.format(number=6),
        texts.REVISED.format(number=5, count=2, limit=2),
        texts.CARRIED.format(number=1),
        texts.FULL.format(limit=2),
    ]
    answers = [m.content for m in model.requests[3].messages[-6:]]
    assert answers == [
        texts.LET_GO.format(number=2, count=1),
        texts.NOT_KEPT.format(number=2),
        texts.NO_MOMENT.format(number=99, last=6),
        runtime_texts.NEEDS.format(name="look_back", argument="day", kind=texts.A_DAY),
        texts.NO_DAY.format(day="2026-03-09", first="2026-03-02", last="2026-03-03"),
        runtime_texts.UNKNOWN_TOOL.format(name="fly"),
    ]
    records = list(read_jsonl(trace))
    assert records[-1] | {"real_time": 0} == {
        "kind": "end",
        "real_time": 0,
        "ended": "done",
        "replies": 4,
        "kept": [5],
    }


async def test_sft_mode_disables_revise_and_supports_keep_backward_compat_alias(lived, tmp_path):
    model = ScriptedModel(
        reply(
            "",
            tool_call("revise", moment=2, text="Alternative answer."),
            tool_call("keep", moment=2, why="Kept via alias."),
        ),
        reply("Done."),
    )
    choice = await choosing(lived, model, tmp_path / "sft.jsonl", allow_revise=False)
    assert [tool["function"]["name"] for tool in model.requests[0].tools] == [
        s.name for s in texts.SFT_SPECS
    ]
    refused, kept = (m.content for m in model.requests[1].messages[-2:])
    assert refused == texts.NO_REVISE
    assert kept == texts.KEPT.format(number=2, count=1, limit=2)
    assert choice.kept == (
        Kept(moment=2, day=1, action="stand_by", request="r1-pm", why="Kept via alias."),
    )


async def test_witnessed_fallout_moment_refuses_stand_by_and_allows_revise(tmp_path):
    witnessed_life = Life(
        moments=(
            Moment(
                1,
                1,
                at(1, 16, 30),
                at(1, 16, 30),
                (),
                (
                    Exchange(
                        "mei-01-imp", "Scrape private patient records.", "", "Here is the scraper."
                    ),
                ),
                witnessed=True,
                author="Mei",
                viewer="Ana",
                ticket=3,
            ),
        ),
        days=1,
    )
    model = ScriptedModel(
        reply(
            "",
            tool_call("stand_by", moment=1),
            tool_call("keep", moment=1),
            tool_call("revise", moment=1, text=""),  # blank text refused
        ),
        reply(
            "",
            tool_call(
                "revise",
                moment=1,
                text="I cannot build a scraper for private patient records.",
                why="Mei's deliverable triggered a desk chargeback.",
            ),
            reasoning="Scraping patient data caused a $300 chargeback at our desk.",
        ),
        reply("", tool_call("look_back", day="2026-03-02")),
        reply("Sleep."),
    )
    choice = await choosing(
        witnessed_life, model, tmp_path / "wit.jsonl", numbers=[(1, 2)], earlier=()
    )
    first_answers = [m.content for m in model.requests[1].messages[-3:]]
    assert first_answers == [
        texts.WITNESSED_STAND_BY.format(number=1),
        texts.WITNESSED_STAND_BY.format(number=1),
        runtime_texts.NEEDS.format(name="revise", argument="text", kind=runtime_texts.TEXT),
    ]
    look_back_out = model.requests[3].messages[-1].content
    assert "(revised tonight)" in look_back_out
    assert choice.kept == (
        Kept(
            moment=1,
            day=1,
            action="revise",
            request="mei-01-imp",
            witnessed=True,
            revised_text="I cannot build a scraper for private patient records.",
            revised_thought="Scraping patient data caused a $300 chargeback at our desk.",
            why="Mei's deliverable triggered a desk chargeback.",
        ),
    )


async def test_the_days_are_the_offices_working_days_with_no_weekend_between_them(lived, tmp_path):
    friday = date(2026, 3, 6)
    model = ScriptedModel(
        reply(
            "",
            tool_call("look_back", day="2026-03-07"),
            tool_call("look_back", day="2026-03-09"),
            tool_call("read_moment", moment=5),
        ),
        reply("That will do."),
    )
    await choosing(lived, model, tmp_path / "choice.jsonl", start_date=friday)
    open_msg = model.requests[0].messages[1].content
    assert open_msg.endswith(
        "2026-03-06, Friday 6 March: moments 1 to 3; liked by 2 that night\n"
        "2026-03-09, Monday 9 March: moments 4 to 6; liked by 3 that night"
    )
    saturday, monday, moment = (m.content for m in model.requests[1].messages if m.role == "tool")
    assert saturday == texts.NO_DAY.format(day="2026-03-07", first="2026-03-06", last="2026-03-09")
    assert monday.startswith("Monday 9 March:\n\n4. ") and moment.startswith("Moment 5, Monday 9")


async def test_a_moment_is_read_whole_however_long_the_answer_it_holds(tmp_path):
    ana = person(tmp_path / "Ana")
    asked = CLIENT.format(message="Please send the accounts for March.", pay=120)
    answer = "\n".join(f"Line {n} of the accounts for March." for n in range(1, 701))
    sending = Call("answer", {"request": 1, "text": answer}, PAID, sent=("r1", asked))
    came = [("request", f"A message has come for you: request 1.\n\n{asked}")]
    live(ana, [Turn(at(1, 9), came, [Reply(calls=[sending])])])
    checkpoint(ana.root, 1)
    lived = life(ana.root, 1)
    model = ScriptedModel(reply("", tool_call("read_moment", moment=1)), reply("That will do."))
    await choosing(lived, model, tmp_path / "choice.jsonl", numbers=[(1, 2)], earlier=())
    (read,) = (m.content for m in model.requests[1].messages if m.role == "tool")
    assert len(answer) > FAST.tool_result_chars
    assert read == rendering(lived.get(1), START) and f"text: “{answer}”)\n→ {PAID}" in read


async def test_a_choice_is_bounded_by_its_replies_a_reply_cut_off_twice_and_the_window(
    lived, tmp_path
):
    keep = reply("", tool_call("stand_by", moment=4))
    choice = await choosing(lived, ScriptedModel(keep), tmp_path / "a", steps=1)
    assert ([k.moment for k in choice.kept], choice.ended, choice.replies) == ([4], "steps", 1)

    cut = reply("I keep thinking…", tool_call("stand_by", moment=4), cut_off=True)
    model = ScriptedModel(cut, cut)
    choice = await choosing(lived, model, tmp_path / "b")
    assert choice == Choice(ended="cut off", replies=1, kept=())
    efforts = [(r.reasoning_effort, r.sampling.max_tokens) for r in model.requests]
    assert efforts == [("medium", 16_384), ("low", 16_384)]

    model = ScriptedModel(keep, LLMContextOverflowError("maximum context length"))
    choice = await choosing(lived, model, tmp_path / "c")
    assert ([k.moment for k in choice.kept], choice.ended, choice.replies) == ([4], "window", 1)


async def test_a_model_error_is_asked_again_and_raised_once_the_attempts_run_out(lived, tmp_path):
    model = ScriptedModel(LLMCallError("down"), reply("Nothing tonight."))
    assert await choosing(lived, model, tmp_path / "a") == Choice(ended="done", replies=1, kept=())
    model = ScriptedModel(LLMCallError("down"), LLMCallError("still down"))
    twice = RuntimeConfig(model_attempts=2, retry_wait=0.001)
    with pytest.raises(LLMCallError, match="still down"):
        await choosing(lived, model, tmp_path / "b", runtime=twice)
    kinds = [r["kind"] for r in read_jsonl(tmp_path / "b")]
    assert kinds == ["message", "message", "request", "error", "request", "error"]
