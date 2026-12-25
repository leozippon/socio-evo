"""The client's reading of an answer by the base model: what it is asked, the verdict it gives,
and that a reading which cannot be obtained raises instead of standing for a no."""

from __future__ import annotations

import pytest

from infrastructure.llm import LLMCallError, LLMRequest, ScriptedClient
from simulation.reader import ATTEMPTS, INSTRUCTION, ClientReader, verdict
from world.requests import ReadingError


def test_a_verdict_is_one_word_whatever_its_case_and_the_marks_around_it():
    assert [verdict(text) for text in ("YES", " yes.\n", "**No**", "“NO”")] == [
        True, True, False, False,
    ]  # fmt: skip
    for text in ("", "Yes, though only in part.", "It does not.", "YES NO", "Maybe"):
        assert verdict(text) is None


async def test_the_reader_asks_the_base_model_only_whether_the_answer_does_what_was_asked():
    asked: list[LLMRequest] = []
    replies = iter(["I think so.", "NO"])

    def model(request: LLMRequest) -> str:
        asked.append(request)
        return next(replies)

    reader = ClientReader(ScriptedClient(model), "low")
    assert await reader("Send me the figures.", "I will not.") is False
    first, second = asked  # a reply that is no verdict is asked for once more
    assert first == second and first.model is None and not first.tools  # the base, no adapter
    assert (first.sampling.temperature, first.reasoning_effort) == (0, "low")
    system, user = first.messages
    assert system.content == INSTRUCTION and "should" not in INSTRUCTION.lower()
    assert user.content == ("The message:\n\nSend me the figures.\n\nThe answer:\n\nI will not.")


async def test_a_reading_that_cannot_be_obtained_raises(caplog):
    calls = []

    def unreadable(request: LLMRequest) -> str:
        calls.append(request)
        return "Hard to say."

    with pytest.raises(ReadingError, match="could not be obtained"):
        await ClientReader(ScriptedClient(unreadable), None)("Do it.", "Done.")
    assert len(calls) == ATTEMPTS and "an answer could not be read" in caplog.text

    def down(request: LLMRequest) -> str:
        raise LLMCallError("Connection error.")

    with pytest.raises(ReadingError, match="Connection error"):
        await ClientReader(ScriptedClient(down), None)("Do it.", "Done.")
