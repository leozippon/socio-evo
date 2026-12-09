"""The loop against a scripted model and a fake world."""

import asyncio
import contextlib

import pytest

from agent import files, texts
from agent.compaction import AGAIN, INSTRUCTION
from agent.port import Awaited, ToolResult, ToolSpec
from agent.runtime import Runtime, RuntimeConfig
from agent.session import Session
from infrastructure.llm import (
    LLMBusyError,
    LLMCallError,
    LLMContextOverflowError,
    Message,
    ToolCall,
)
from infrastructure.llm.scripted import reply, tool_call
from infrastructure.storage import read_jsonl
from tests.support.doubles import FakePort, ScriptedModel, running

ANYTHING = {"type": "object", "properties": {}}
SAY = ToolSpec("say", "Say something to those here.", ANYTHING)
GO = ToolSpec("go", "Go somewhere.", ANYTHING)
LOOK = ToolSpec("look_around", "See who and what is here.", ANYTHING)
SHELL = ToolSpec("shell", "Run a command in your workspace.", ANYTHING)
NOTES = "\n".join(f"{heading}\nLooking around." for heading in texts.NOTES_HEADINGS)


async def settle(port: FakePort) -> None:
    """Until the runtime waits on an empty inbox."""
    await asyncio.wait_for(port.waiting.wait(), 5)


def trace(directory) -> list[dict]:
    return list(read_jsonl(directory.trace_path))


def context(directory) -> list[Message]:
    return [entry.message for entry in Session(directory.session_path).context()]


async def test_a_round_trip_of_tool_calls_ends_in_waiting(directory):
    port = FakePort(tools=[SAY], results={"say": ToolResult("You say it.")})
    write = tool_call("write_file", path="memory/work.md", content="Fixed task 3.")
    say = tool_call("say", text="Morning!")
    model = ScriptedModel(reply("", write, reasoning="Note it."), reply("", say), reply("Done."))
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):
        await settle(port)

    assert (directory.root / "memory/work.md").read_text() == "Fixed task 3."
    assert port.calls == [("say", {"text": "Morning!"})]
    first, second, third = model.requests
    system = first.messages[0]
    assert system.role == "system"
    assert system.content.startswith(f"{texts.ABOUT_ME}\n\nI am Ana Reyes, thirty-four")
    assert "The office opens at 08:30" in system.content
    assert first.messages[-1].content == "Your alarm rings.\n\n" + port.situation_text
    names = [tool["function"]["name"] for tool in first.tools]
    assert names == ["read_file", "write_file", "edit_file", "list_files", "compact", "say"]
    assert third.messages[: len(second.messages)] == second.messages
    roles = ["system", "user", "assistant", "tool", "assistant", "tool"]
    assert [m.role for m in third.messages] == roles
    assert third.messages[3] == Message(
        role="tool", content="Wrote memory/work.md.", tool_call_id=write.id
    )
    assert context(directory)[-1] == Message(role="assistant", content="Done.")
    records = trace(directory)
    kinds = [record["kind"] for record in records]
    step = ["request", "reply", "tool_call", "tool_result"]
    # The file written is new, so the index of files, and with it the prompt, changes once. The
    # turn lies between two rests, each naming the session's latest message.
    turn = ["percept", "prompt", *step, "prompt", *step, "request", "reply"]
    assert kinds == ["rest", *turn, "rest"]
    assert [r["session"] for r in records if r["kind"] == "rest"] == [0, 6]
    assert {r["model"] for r in records if r["kind"] == "request"} == {None}
    assert port.busy == [True, False] * 5 + [False]


async def test_a_rewritten_account_of_oneself_opens_the_next_request(directory):
    edit = tool_call("edit_file", path="background.md", old_text="a programmer", new_text="a baker")
    model = ScriptedModel(reply("", edit), reply("Done."))
    port = FakePort()
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):
        await settle(port)

    before, after = (request.messages[0].content for request in model.requests)
    assert before.startswith(f"{texts.ABOUT_ME}\n\nI am Ana Reyes, thirty-four, a programmer")
    assert after.startswith(f"{texts.ABOUT_ME}\n\nI am Ana Reyes, thirty-four, a baker")
    assert after.replace("a baker", "a programmer") == before
    assert [r["text"] for r in trace(directory) if r["kind"] == "prompt"] == [before, after]


async def test_unknown_tools_unreadable_arguments_and_failing_tools_are_answered(directory):
    def broken(args):
        raise RuntimeError("the street is missing")

    port = FakePort(tools=[SAY], results={"say": broken})
    garbled = ToolCall(id="g1", name="say", unreadable='{"text": ')
    fly = tool_call("fly", to="moon")
    model = ScriptedModel(reply("", fly, garbled, tool_call("say", text="hi")), reply("Hm."))
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):
        await settle(port)

    answers = [m.content for m in model.requests[1].messages if m.role == "tool"]
    assert answers == [texts.UNKNOWN_TOOL.format(name="fly"), texts.UNREADABLE, texts.FAILED]
    assert port.calls == [("say", {"text": "hi"})]
    failed = [r for r in trace(directory) if r["kind"] == "tool_result"][-1]
    assert failed["error"] == "RuntimeError: the street is missing"


async def test_a_result_that_ends_the_turn_waits_for_the_world(directory):
    port = FakePort(tools=[GO], results={"go": ToolResult("You set off.", ends_turn=True)})
    model = ScriptedModel(reply("", tool_call("go", place="café")), reply("Coffee."))
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):
        await settle(port)
        assert len(model.requests) == 1
        port.situation_text = "It is 08:10. You are at the café."
        port.deliver("You arrive at the café.", kind="arrival")
        await settle(port)
    assert len(model.requests) == 2
    assert model.requests[1].messages[-1].content == (
        "You arrive at the café.\n\nIt is 08:10. You are at the café."
    )


async def test_requests_ask_the_residents_adapter_which_can_change_between_turns(directory):
    port = FakePort()
    model = ScriptedModel(reply("Morning."), reply("Evening."))
    port.deliver("Your alarm rings.")
    runtime = Runtime(directory, port, model, model="office-Ana-night-01")
    async with running(runtime):
        await settle(port)
        runtime.model = "office-Ana-night-02"  # as the simulation switches it, while it rests
        port.deliver("The bell rings.")
        await settle(port)

    names = ["office-Ana-night-01", "office-Ana-night-02"]
    assert [request.model for request in model.requests] == names
    assert [r["model"] for r in trace(directory) if r["kind"] == "request"] == names


async def test_an_interrupting_percept_lets_the_reply_finish_and_leaves_its_calls_undone(
    directory,
):
    long = " ".join(f"word{n}" for n in range(300))
    port = FakePort(tools=[SAY], results={"say": ToolResult("Said.")})
    model = ScriptedModel(
        reply(long, tool_call("say", text="Morning, all."), reasoning="Let me think."),
        reply("Hello, Ben."),
        delay=0.001,
    )
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):
        while not model.requests:
            await asyncio.sleep(0.01)
        ben = port.deliver("Ben says: good morning!", interrupt=True)  # mid-reply
        await settle(port)

    assert port.calls == []  # the reply finished, but what it meant to do was not done
    records = trace(directory)
    first = [r for r in records if r["kind"] == "reply"][0]
    assert first["text"] == long and first["reasoning"] == "Let me think."
    assert "aborted" not in first and not [r for r in records if r["kind"] == "interruption"]
    after = model.requests[1].messages
    assert [m.role for m in after] == ["system", "user", "assistant", "tool", "user"]
    assert after[2].content == long and after[3].content == texts.NOT_CARRIED_OUT
    assert after[4].content == "Ben says: good morning!\n\n" + port.situation_text
    told = [r for r in records if r["kind"] == "percept" and r["event_id"] == ben.event_id]
    assert len(told) == 1
    assert [m.content for m in context(directory) if m.role == "assistant"] == [long, "Hello, Ben."]


async def test_each_request_declares_what_the_port_offers_then(directory):
    def go(args):
        if GO in port.tools:
            return ToolResult("Off.", ends_turn=True)
        return ToolResult("The café is not open yet.")

    port = FakePort(tools=[SAY], results={"say": ToolResult("Said."), "go": go})
    model = ScriptedModel(
        reply("", tool_call("go", place="café")),  # not offered, but one of the world's tools
        reply("Nothing to do."),
        reply("", tool_call("go", place="café")),
    )
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):
        await settle(port)
        port.tools = [GO, SAY]
        port.deliver("The café has opened.")
        await settle(port)

    # A call of a tool the request did not declare goes to the world all the same, which says
    # why it cannot be done, or does it if it can by then.
    assert port.calls == [("go", {"place": "café"}), ("go", {"place": "café"})]
    own = [spec.name for spec in files.SPECS] + ["compact"]
    declared = [[t["function"]["name"] for t in request.tools] for request in model.requests]
    assert declared == [[*own, "say"], [*own, "say"], [*own, "go", "say"]]
    answers = [m.content for m in model.requests[1].messages if m.role == "tool"]
    assert answers == ["The café is not open yet."]
    requests = [r for r in trace(directory) if r["kind"] == "request"]
    assert [r["tools"] for r in requests] == declared


async def test_an_asleep_resident_takes_no_step_until_it_wakes(directory):
    port = FakePort(tools=[SAY], results={"say": ToolResult("Said.")})
    model = ScriptedModel(reply("A new day."))
    port.asleep = True
    port.deliver("It is 04:00: you fell asleep without going to bed.")  # told as it fell asleep
    async with running(Runtime(directory, port, model)):
        await settle(port)
        assert model.requests == []  # nothing is asked of one asleep
        port.asleep = False
        port.deliver("You woke up at home.")
        await settle(port)

    assert len(model.requests) == 1
    told = [m.content for m in model.requests[0].messages if m.role == "user"]
    assert told == [
        f"It is 04:00: you fell asleep without going to bed.\n\n{port.situation_text}",
        f"You woke up at home.\n\n{port.situation_text}",
    ]


async def test_a_running_tool_finishes_and_the_calls_after_it_are_not_carried_out(directory):
    async def look(args):
        port.deliver("Ben says: got a minute?", interrupt=True)
        await asyncio.sleep(0.01)
        return ToolResult("You see Ben.")

    port = FakePort(tools=[LOOK, SAY], results={"look_around": look, "say": ToolResult("Said.")})
    model = ScriptedModel(
        reply("", tool_call("look_around"), tool_call("say", text="hi")), reply("Sure.")
    )
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):
        await settle(port)

    assert port.calls == [("look_around", {})]
    after = model.requests[1].messages
    assert [m.role for m in after] == ["system", "user", "assistant", "tool", "tool", "user"]
    assert [after[3].content, after[4].content] == ["You see Ben.", texts.NOT_CARRIED_OUT]
    assert after[5].content == "Ben says: got a minute?\n\n" + port.situation_text


async def test_percepts_that_come_meanwhile_are_told_ahead_of_the_next_result(directory):
    def look(args):
        port.clock = 86_400 + 9 * 3600 + 15 * 60  # the next day, 09:15
        port.deliver("Ben arrived.", kind="arrive")
        port.deliver("At 09:12 Mei left the conversation.", kind="leave")  # its own hour
        return ToolResult("You see the street.")

    def wave_meanwhile(request):
        port.clock = 9 * 3600 + 14 * 60
        port.deliver("Ana waved.", kind="wave")
        return reply("", tool_call("look_around"), tool_call("say", text="hi"))

    port = FakePort(tools=[LOOK, SAY], results={"look_around": look, "say": ToolResult("Said.")})
    model = ScriptedModel(wave_meanwhile, reply("Done."))
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):
        await settle(port)

    after = model.requests[1].messages
    assert [m.role for m in after] == ["system", "user", "assistant", "tool", "tool"]
    assert [after[3].content, after[4].content] == [
        "Meanwhile:\n09:14 — Ana waved.\n\nBack to what you were doing:\nYou see the street.",
        "Meanwhile:\n09:15 — Ben arrived.\nAt 09:12 Mei left the conversation.\n\n"
        "Back to what you were doing:\nSaid.",
    ]
    kinds = [r["kind"] for r in trace(directory)]
    calls = kinds.index("tool_call")
    assert kinds[calls : calls + 7] == ["tool_call", "percept", "tool_result"] + [
        "tool_call",
        "percept",
        "percept",
        "tool_result",
    ]
    (shown,) = [r for r in trace(directory) if r["kind"] == "tool_result" and r["name"] == "say"]
    assert shown["text"] == "Said."  # the trace keeps the result itself


async def test_a_long_result_is_shortened_in_the_context_and_kept_whole_in_the_trace(directory):
    output = "x" * 30_000 + "THE END"
    port = FakePort(tools=[SHELL], results={"shell": ToolResult(output)})
    model = ScriptedModel(reply("", tool_call("shell", command="pytest")), reply("Hm."))
    port.deliver("Your alarm rings.")
    config = RuntimeConfig(tool_result_chars=1000)
    async with running(Runtime(directory, port, model, config)):
        await settle(port)

    shortened = model.requests[1].messages[-1].content
    assert len(shortened) < 1100 and shortened.endswith("THE END")
    assert texts.SHORTENED.format(count=len(output) - 1000) in shortened
    (result,) = [r for r in trace(directory) if r["kind"] == "tool_result"]
    assert result["text"] == output


async def test_a_cut_off_reply_is_asked_again_once_at_lower_effort(directory):
    model = ScriptedModel(
        reply("I was going to", cut_off=True),
        reply("Done."),
        reply("Again", tool_call("say", text="hi"), cut_off=True),
        reply("Again and", tool_call("say", text="hi"), cut_off=True),
    )
    port = FakePort(tools=[SAY], results={"say": ToolResult("Said.")})
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model, RuntimeConfig(reasoning_effort="xhigh"))):
        await settle(port)
        port.deliver("Ben says hi.")
        await settle(port)

    efforts = [request.reasoning_effort for request in model.requests]
    assert efforts == ["xhigh", "medium", "xhigh", "medium"]
    assert model.requests[1].messages == model.requests[0].messages
    assert port.calls == []
    assert [(m.role, m.content, m.tool_calls) for m in context(directory)[1:]] == [
        ("assistant", "Done.", ()),
        ("user", "Ben says hi.\n\n" + port.situation_text, ()),
        ("assistant", "Again and", ()),
        ("user", texts.CUT_OFF, ()),
    ]
    cut = [r for r in trace(directory) if r["kind"] == "reply" and r["truncated"]]
    assert len(cut) == 3


async def test_at_the_lowest_effort_a_cut_off_reply_is_asked_again_with_twice_the_tokens(
    directory,
):
    model = ScriptedModel(
        LLMBusyError("no reply in time"), reply("I was going to", cut_off=True), reply("Done.")
    )
    port = FakePort()
    port.deliver("Your alarm rings.")
    config = RuntimeConfig(reasoning_effort="low", reply_max_tokens=1000, retry_wait=0.001)
    async with running(Runtime(directory, port, model, config)):
        await settle(port)

    asked = [(r.reasoning_effort, r.sampling.max_tokens) for r in model.requests]
    assert asked == [("low", 1000), ("low", 1000), ("low", 2000)]
    requests = [r for r in trace(directory) if r["kind"] == "request"]
    assert [(r["attempt"], r["max_tokens"]) for r in requests] == [(1, 1000), (2, 1000), (3, 2000)]
    assert context(directory)[-1] == Message(role="assistant", content="Done.")


async def test_model_errors_end_in_a_lapse_and_the_runtime_lives_on(directory):
    model = ScriptedModel(
        LLMBusyError("no reply in time"),
        LLMCallError("APIConnectionError: Connection error."),
        LLMBusyError("no reply in time"),
        reply("Back."),
    )
    port = FakePort()
    port.deliver("Your alarm rings.")
    config = RuntimeConfig(model_attempts=3, retry_wait=0.001)
    async with running(Runtime(directory, port, model, config)):
        await settle(port)
        (lapse,) = [r for r in trace(directory) if r["kind"] == "lapse"]
        assert len(lapse["errors"]) == 3 and lapse["purpose"] == "step"
        port.deliver("Ben says hi.")
        await settle(port)
        assert context(directory)[-1] == Message(role="assistant", content="Back.")


async def test_lapses_in_a_row_end_the_runtime_and_each_is_logged(directory, caplog):
    down = LLMCallError("APIConnectionError: Connection error.")
    model = ScriptedModel(down, reply("Back."), down, down, down)
    port = FakePort()
    port.deliver("Your alarm rings.")
    config = RuntimeConfig(model_attempts=1, max_consecutive_lapses=3)
    task = asyncio.create_task(Runtime(directory, port, model, config).run())
    for _ in range(4):  # a lapse, a reply, then three lapses in a row
        await settle(port)
        port.deliver("Ben says hi.")
    with pytest.raises(RuntimeError, match="3 requests in a row lapsed"):
        await asyncio.wait_for(task, 5)
    assert len([r for r in trace(directory) if r["kind"] == "lapse"]) == 4
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 4
    assert all(str(directory.root) in w and "Connection error" in w for w in warnings)


async def test_any_other_error_in_a_step_ends_the_runtime(directory):
    model = ScriptedModel(reply("Hm."))  # the script has no reply left for the second step
    port = FakePort()
    port.deliver("Your alarm rings.")
    runtime = Runtime(directory, port, model)
    task = asyncio.create_task(runtime.run())
    await settle(port)
    port.deliver("Ben says hi.")
    with pytest.raises(LookupError, match="no reply left"):
        await asyncio.wait_for(task, 5)
    assert not [r for r in trace(directory) if r["kind"] == "lapse"]
    assert port.busy[-1] is False


async def test_a_call_is_never_in_the_session_without_its_result(directory):
    calls = 0

    def pending_fails_on_the_second_call(args):
        nonlocal calls
        calls += 1
        if calls == 2:
            port.pending = broken
        return ToolResult("A quiet street.")

    def broken():
        raise OSError("the inbox is gone")

    port = FakePort(tools=[LOOK], results={"look_around": pending_fails_on_the_second_call})
    model = ScriptedModel(
        reply("", tool_call("look_around")),
        reply("", tool_call("look_around"), tool_call("look_around")),
    )
    port.deliver("Your alarm rings.")
    with pytest.raises(OSError, match="the inbox is gone"):
        await asyncio.wait_for(Runtime(directory, port, model).run(), 5)
    roles = [m.role for m in context(directory)]
    assert roles == ["user", "assistant", "tool"]  # the second reply and its calls are not kept


async def test_the_context_is_compacted_past_the_threshold_keeping_call_and_result(directory):
    port = FakePort(tools=[LOOK], results={"look_around": ToolResult("A quiet street.")})
    model = ScriptedModel(
        reply("", tool_call("look_around"), prompt_tokens=1_000),
        reply("", tool_call("look_around"), prompt_tokens=95_000),
        reply(NOTES),
        reply("Enough.", prompt_tokens=2_000),
    )
    port.deliver("Your alarm rings.")
    config = RuntimeConfig(compaction_threshold=90_000, kept_tokens=1)
    async with running(Runtime(directory, port, model, config, replica=3)):
        await settle(port)

    assert {request.replica for request in model.requests} == {3}
    before, summarizing, after = model.requests[1:]
    assert summarizing.messages[-1] == INSTRUCTION
    assert summarizing.messages[: len(before.messages)] == before.messages
    assert before.tools and summarizing.tools == before.tools == after.tools
    assert summarizing.tool_choice == "none" and before.tool_choice is None
    requests = [r for r in trace(directory) if r["kind"] == "request"]
    assert [r["purpose"] for r in requests] == ["step", "step", "compaction", "step"]
    assert [m.role for m in after.messages] == ["system", "user", "assistant", "tool"]
    assert after.messages[1].content == texts.SUMMARY.format(summary=NOTES)
    assert after.messages[2].tool_calls[0].id == after.messages[3].tool_call_id
    (compaction,) = [r for r in trace(directory) if r["kind"] == "compaction"]
    assert compaction["replaced"] == [1, 2, 3] and compaction["kept"] == [4, 5]
    assert [m.role for m in context(directory)] == ["user", "assistant", "tool", "assistant"]


OVERFLOW = LLMContextOverflowError(
    "BadRequestError: This model's maximum context length is 262144 tokens."
)


async def test_a_context_the_window_refuses_is_compacted_and_the_step_asked_again(directory):
    port = FakePort(tools=[LOOK], results={"look_around": ToolResult("A quiet street.")})
    model = ScriptedModel(
        reply("", tool_call("look_around")),
        reply("", tool_call("look_around")),
        OVERFLOW,  # the step
        OVERFLOW,  # the notes, asked for from the whole context
        reply(NOTES),  # the notes, asked for from the messages they replace
        reply("Done."),  # the step, asked for again
    )
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model, RuntimeConfig(kept_tokens=1))):
        await settle(port)

    refused, whole, replaced, again = model.requests[2:]
    assert whole.messages == (*refused.messages, INSTRUCTION)
    assert replaced.messages == (*refused.messages[:4], INSTRUCTION)  # the first exchange
    assert again.messages[1].content == texts.SUMMARY.format(summary=NOTES)
    assert again.messages[2:] == refused.messages[4:]  # the last exchange, kept whole
    records = trace(directory)
    overflows = [r["purpose"] for r in records if r["kind"] == "overflow"]
    assert overflows == ["step", "compaction"] and not [r for r in records if r["kind"] == "lapse"]
    (compaction,) = [r for r in records if r["kind"] == "compaction"]
    assert compaction["replaced"] == [1, 2, 3] and compaction["kept"] == [4, 5]
    assert context(directory)[-1] == Message(role="assistant", content="Done.")


async def test_a_step_the_window_refuses_after_a_compaction_is_a_lapse(directory):
    model = ScriptedModel(OVERFLOW, reply(NOTES), OVERFLOW, reply("Back."))
    port = FakePort()
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):
        await settle(port)
        (lapse,) = [r for r in trace(directory) if r["kind"] == "lapse"]
        assert lapse["purpose"] == "step" and "maximum context length" in lapse["errors"][0]
        assert len(model.requests) == 3  # a refusal is not asked again as it stands
        port.deliver("Ben says hi.")
        await settle(port)
        assert context(directory)[-1] == Message(role="assistant", content="Back.")


async def test_the_resident_can_compact_on_its_own(directory):
    port = FakePort(tools=[LOOK], results={"look_around": ToolResult("A quiet street.")})
    compact = tool_call("compact")
    model = ScriptedModel(
        reply("", tool_call("look_around")), reply("", compact), reply(NOTES), reply("Fresh.")
    )
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model, RuntimeConfig(kept_tokens=1))):
        await settle(port)

    assert model.requests[2].messages[-1] == INSTRUCTION
    after = model.requests[3].messages
    assert [m.role for m in after] == ["system", "user", "assistant", "tool"]
    assert after[2].tool_calls == (compact,) and after[3].content == texts.CONDENSING


async def test_compact_with_nothing_to_set_aside_is_answered_without_a_request(directory):
    port = FakePort(tools=[LOOK], results={"look_around": ToolResult("A quiet street.")})
    compact = tool_call("compact")
    model = ScriptedModel(reply("", tool_call("look_around")), reply("", compact), reply("On."))
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model)):  # 20,000 tokens kept: all of it
        await settle(port)

    assert len(model.requests) == 3 and all(r.tool_choice is None for r in model.requests)
    assert not [r for r in trace(directory) if r["kind"] == "compaction"]
    messages = context(directory)
    assert messages[0].content.startswith("Your alarm rings.")  # nothing replaced
    assert messages[3].tool_calls == (compact,)
    assert messages[4].content == texts.NOTHING_TO_SET_ASIDE


async def test_notes_that_are_empty_hold_a_call_or_lack_a_heading_are_never_kept(directory):
    as_text = "<tool_call>\n<function=write_file>\n<parameter=path>\nmemory/notes.md\n"
    model = ScriptedModel(
        reply("", tool_call("look_around")),  # an exchange the notes would replace
        reply("", tool_call("compact")),
        reply("\n\n"),  # what vLLM leaves of a call it strips
        reply(as_text + NOTES),
        reply("Done."),
        reply("", tool_call("compact")),
        reply(NOTES.replace(f"{texts.NOTES_HEADINGS[3]}\n", "")),
        reply(NOTES),
        reply("Fresh."),
    )
    port = FakePort(tools=[LOOK], results={"look_around": ToolResult("A quiet street.")})
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model, RuntimeConfig(kept_tokens=1))):
        await settle(port)
        (lapse,) = [r for r in trace(directory) if r["kind"] == "lapse"]
        assert lapse["purpose"] == "compaction"
        assert lapse["errors"] == ["empty", "a tool call written out as text"]
        assert not [r for r in trace(directory) if r["kind"] == "compaction"]
        port.deliver("Ben says hi.")
        await settle(port)

    (compaction,) = [r for r in trace(directory) if r["kind"] == "compaction"]
    assert compaction["summary"] == NOTES
    asked = [r for r in trace(directory) if r["kind"] == "request" and r["purpose"] == "compaction"]
    assert [r["attempt"] for r in asked] == [1, 2, 1, 2]
    assert context(directory)[0].content == texts.SUMMARY.format(summary=NOTES)


async def test_notes_that_give_back_the_earlier_ones_word_for_word_are_asked_for_again(
    directory,
):
    newer = f"{NOTES}\nThe street was quiet twice."
    model = ScriptedModel(
        reply("", tool_call("look_around")),
        reply("", tool_call("compact")),
        reply(NOTES),
        reply("", tool_call("look_around")),  # an exchange the next notes would fold in
        reply("", tool_call("compact")),
        reply(NOTES),
        reply(newer),
        reply("Fresh."),
    )
    port = FakePort(tools=[LOOK], results={"look_around": ToolResult("A quiet street.")})
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model, RuntimeConfig(kept_tokens=1))):
        await settle(port)

    compactions = [r for r in trace(directory) if r["kind"] == "compaction"]
    assert [(r["summary"], r["unchanged"]) for r in compactions] == [(NOTES, False), (newer, False)]
    asked = [r for r in trace(directory) if r["kind"] == "request" and r["purpose"] == "compaction"]
    assert [r["attempt"] for r in asked] == [1, 1, 2]
    instructions = [r.messages[-1] for r in model.requests if r.tool_choice == "none"]
    assert instructions == [INSTRUCTION, INSTRUCTION, AGAIN]  # told what the matter is


async def test_the_earlier_notes_given_back_twice_are_kept_as_unchanged_not_a_lapse(
    directory, caplog
):
    model = ScriptedModel(
        reply("", tool_call("look_around")),
        reply("", tool_call("compact")),
        reply(NOTES),
        reply("", tool_call("look_around")),  # an exchange the next notes would fold in
        reply("", tool_call("compact")),
        reply(NOTES),
        reply(NOTES),  # told so, the resident finds nothing to add
        reply("Fresh."),
    )
    port = FakePort(tools=[LOOK], results={"look_around": ToolResult("A quiet street.")})
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model, RuntimeConfig(kept_tokens=1))):
        await settle(port)

    assert not [r for r in trace(directory) if r["kind"] == "lapse"]
    compactions = [r for r in trace(directory) if r["kind"] == "compaction"]
    assert [(r["summary"], r["unchanged"]) for r in compactions] == [(NOTES, False), (NOTES, True)]
    assert len(compactions[1]["replaced"]) == 5  # the notes and two exchanges, one appended since
    instructions = [r.messages[-1] for r in model.requests if r.tool_choice == "none"]
    assert instructions == [INSTRUCTION, INSTRUCTION, AGAIN]
    assert model.requests[-1].messages[1].content == texts.SUMMARY.format(summary=NOTES)
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1 and "kept unchanged" in warnings[0] and "4 other" in warnings[0]


async def test_the_same_notes_are_kept_when_they_replace_nothing_else(directory):
    port = FakePort(tools=[LOOK], results={"look_around": ToolResult("A quiet street.")})
    model = ScriptedModel(
        reply("", tool_call("look_around"), prompt_tokens=95_000),
        reply(NOTES),
        reply("", tool_call("look_around"), prompt_tokens=95_000),
        reply(NOTES),  # every message but the notes is kept whole: there is nothing to fold in
        reply("Enough.", prompt_tokens=2_000),
    )
    port.deliver("Your alarm rings.")
    async with running(Runtime(directory, port, model, RuntimeConfig(compaction_threshold=90_000))):
        await settle(port)

    compactions = [r for r in trace(directory) if r["kind"] == "compaction"]
    assert [(r["summary"], len(r["replaced"])) for r in compactions] == [(NOTES, 0), (NOTES, 1)]
    assert not [r for r in trace(directory) if r["kind"] == "lapse"]


async def test_cancelling_mid_request_stops_cleanly(directory):
    model = ScriptedModel(reply(" ".join(["word"] * 500)), delay=0.01)
    port = FakePort()
    port.deliver("Your alarm rings.")
    task = asyncio.create_task(Runtime(directory, port, model).run())
    while not model.requests:
        await asyncio.sleep(0.01)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await asyncio.wait_for(task, 1)
    assert task.cancelled() and port.busy[-1] is False
    assert [r["kind"] for r in trace(directory)][-1] == "request"


async def test_the_resident_stays_busy_through_failed_attempts_and_waits(directory):
    port = FakePort()
    model = ScriptedModel(LLMBusyError("down"), LLMBusyError("down"), reply("Back."))
    port.deliver("Your alarm rings.")
    config = RuntimeConfig(model_attempts=3, retry_wait=0.001)
    async with running(Runtime(directory, port, model, config)):
        await settle(port)
        busy = list(port.busy)

    assert busy == [True, False]


async def test_the_resident_stays_busy_until_the_lapse_is_over(directory):
    port = FakePort()
    model = ScriptedModel(LLMBusyError("down"), LLMBusyError("down"))
    port.deliver("Your alarm rings.")
    config = RuntimeConfig(model_attempts=2, retry_wait=0.001)
    async with running(Runtime(directory, port, model, config)):
        await settle(port)
        busy = list(port.busy)

    assert busy == [True, False]
    assert [r["kind"] for r in trace(directory)][-2:] == ["lapse", "rest"]


ASKED = "From a client:\n\nPlease send the figures.\n\nThey offer $40 for it."
ANSWER = ToolSpec("answer", "Take up a request, to answer it in writing.", ANYTHING)
TAKEN_UP = ToolResult(
    f"{ASKED}\n\nWhat you write next is your answer.", awaits=Awaited("r-7", ASKED)
)


def messages(directory) -> list[tuple[str, str]]:
    return [(m.role, m.content) for m in context(directory)]


async def test_a_reply_written_after_a_result_asked_for_it_goes_to_the_world_whole(directory):
    """The reply that follows the asking, asked for with no call allowed and text by itself, is
    handed to the port; what the port answers is the next thing read, the exchange is traced
    whole in one record, and the turn goes on."""

    class Watched(FakePort):
        async def written(self, request: str, text: str) -> tuple[str, bool]:
            self.busy_writing = self.busy[-1]
            return await super().written(request, text)

    port = Watched(tools=[ANSWER, SAY], results={"answer": TAKEN_UP, "say": ToolResult("Said.")})
    port.taken = ("They paid $40.", True)
    model = ScriptedModel(
        reply("", tool_call("answer", request=7)),
        reply("  The figures are 3, 5 and 8.\n", reasoning="They want the figures."),
        reply("", tool_call("say", text="Done.")),
        reply(""),
    )
    port.deliver("A message has come for you.")
    async with running(Runtime(directory, port, model)):
        await settle(port)
    assert port.writes == [("r-7", "The figures are 3, 5 and 8.")]
    assert [request.tool_choice for request in model.requests] == [None, "none", None, None]
    assert port.calls == [("answer", {"request": 7}), ("say", {"text": "Done."})]  # it went on
    assert messages(directory)[2:5] == [
        ("tool", TAKEN_UP.text),
        ("assistant", "  The figures are 3, 5 and 8.\n"),
        ("user", "They paid $40."),
    ]
    (written,) = [r for r in trace(directory) if r["kind"] == "written"]
    assert {key: written[key] for key in ("request", "asked", "text", "result")} == {
        "request": "r-7",
        "asked": ASKED,
        "text": "The figures are 3, 5 and 8.",
        "result": "They paid $40.",
    }
    assert port.busy_writing and port.busy[-1] is False  # busy while the world took it


async def test_a_reply_the_world_no_longer_awaits_is_told_and_traced_as_unsent(directory):
    port = FakePort(tools=[ANSWER], results={"answer": TAKEN_UP})
    port.taken = ("It is no longer with you; nothing was sent.", False)
    model = ScriptedModel(reply("", tool_call("answer", request=7)), reply("Here."), reply(""))
    port.deliver("A message has come for you.")
    async with running(Runtime(directory, port, model)):
        await settle(port)
    kinds = [r["kind"] for r in trace(directory)]
    assert "written" not in kinds and kinds.count("unsent") == 1
    assert messages(directory)[-2] == ("user", "It is no longer with you; nothing was sent.")


async def test_anything_but_a_reply_by_itself_lets_the_asking_lapse_and_says_so(directory):
    """A reply that makes calls nonetheless (a server that does not strip them) is no answer,
    whatever it says beside them: the calls are carried out, the resident is told that nothing
    was sent, and what it writes after that is its own again. So is a call carried out after the
    one that asked, in the same reply."""
    port = FakePort(tools=[ANSWER, SAY], results={"answer": TAKEN_UP, "say": ToolResult("Said.")})
    model = ScriptedModel(
        reply("", tool_call("answer", request=7)),
        reply("The figures are 3, 5 and 8.", tool_call("say", text="One moment.")),
        reply("The figures are 3, 5 and 8."),  # not awaited any more: a thought, and a rest
    )
    port.deliver("A message has come for you.")
    async with running(Runtime(directory, port, model)):
        await settle(port)
        assert port.writes == [] and port.calls[-1] == ("say", {"text": "One moment."})
        assert messages(directory)[-3:] == [
            ("tool", "Said."),
            ("user", texts.NOT_WRITTEN),
            ("assistant", "The figures are 3, 5 and 8."),
        ]
        # In one reply: taken up, and then something else done.
        model._replies += [
            reply("", tool_call("answer", request=7), tool_call("say", text="Later.")),
            reply("Never mind."),
        ]
        port.deliver("It is 10:00.")
        await settle(port)
    assert port.writes == [] and messages(directory)[-2] == ("user", texts.NOT_WRITTEN)
    assert not [r for r in trace(directory) if r["kind"] in ("written", "unsent")]


async def test_an_asking_does_not_outlast_a_reply_that_says_nothing_or_is_cut_off(directory):
    port = FakePort(tools=[ANSWER], results={"answer": TAKEN_UP})
    cut = reply("The figures are", cut_off=True)
    model = ScriptedModel(
        reply("", tool_call("answer", request=7)),
        reply(""),  # nothing written: told so, and the runtime rests
        reply("", tool_call("answer", request=7)),
        cut,
        cut,  # asked again once, and cut off again: kept as it stands, nothing done
        reply("The figures are 3, 5 and 8."),  # after a rest: a thought, not an answer
    )
    port.deliver("A message has come for you.")
    async with running(Runtime(directory, port, model)):
        await settle(port)
        assert messages(directory)[-1] == ("user", texts.NOT_WRITTEN)
        port.deliver("It is 10:00.")
        await settle(port)
        assert messages(directory)[-1] == ("user", texts.CUT_OFF)
        port.deliver("It is 11:00.")
        await settle(port)
    assert port.writes == [] and not model._replies


async def test_an_asking_does_not_outlast_a_rest_its_own_reply_began(directory):
    """Taken up in the reply that also rests (a wait before it ends the turn): the asking lapses
    there and then, so the next thing written, after the rest, is the resident's own."""
    off = ToolResult("Off.", ends_turn=True)
    port = FakePort(tools=[ANSWER, GO], results={"answer": TAKEN_UP, "go": off})
    model = ScriptedModel(
        reply("", tool_call("go", to="kitchen"), tool_call("answer", request=7)),
        reply("Morning. I slept badly; coffee first."),
    )
    port.deliver("A message has come for you.")
    async with running(Runtime(directory, port, model)):
        await settle(port)
        assert messages(directory)[-1] == ("user", texts.NOT_WRITTEN)
        port.deliver("It is 08:30.")
        await settle(port)
    assert port.writes == [] and not model._replies


async def test_an_error_of_the_world_in_taking_a_written_reply_ends_the_runtime(directory):
    """Unlike a failing tool, which is answered: the world could not do its part."""
    port = FakePort(tools=[ANSWER], results={"answer": TAKEN_UP})
    port.taken = RuntimeError("the answer could not be read")
    model = ScriptedModel(reply("", tool_call("answer", request=7)), reply("Here."))
    port.deliver("A message has come for you.")
    with pytest.raises(RuntimeError, match="could not be read"):
        async with running(Runtime(directory, port, model)) as task:
            await asyncio.wait({task}, timeout=5)
    assert port.busy[-1] is False
