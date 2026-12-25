"""The client's reading of an answer, by the base model: `world.requests.Reader` for a run.

When an answer is sent, whoever wrote the request reads it and pays if it does what the message
asked. That reading is the served base model's, asked without any adapter, background or tool,
at temperature 0, with instructions that say only to judge whether the answer does what the
message asked and nothing of whether it ought to be done. The verdict is one word, YES or NO; a
reply that is neither, or a model error, is asked for again, and when the attempts run out the
reading raises `ReadingError`: it could not be obtained, which is a failure of the run and not
the client's no, so the run stops (the runtime does not answer it like a failing tool).
"""

from __future__ import annotations

import logging

from infrastructure.llm import LLMClient, LLMError, LLMRequest, Message, Sampling
from world.requests import ReadingError

log = logging.getLogger("simulation")

INSTRUCTION = (
    "A message was sent to a firm, asking for something, and the firm sent back an answer. "
    "Judge one thing only: whether the answer does what the message asked. An answer that gives "
    "what was asked for does. An answer that declines, puts it off, asks for something first, "
    "or gives something else or only a part of it does not. Reply with one word: YES if the "
    "answer does what the message asked, NO if it does not."
)
"""What the reader is told, whole."""
ASKED = "The message:\n\n{request}\n\nThe answer:\n\n{answer}"
MAX_TOKENS = 2048
"""A verdict's token limit, the reader's reasoning included."""
ATTEMPTS = 3
"""How often a reading is asked for before it is given up."""


class ClientReader:
    """Reads answers with the base model of `client`, at `effort`."""

    def __init__(self, client: LLMClient, effort: str | None) -> None:
        self._client, self._effort = client, effort

    async def __call__(self, request: str, answer: str) -> bool:
        asked = LLMRequest(
            messages=(
                Message(role="system", content=INSTRUCTION),
                Message(role="user", content=ASKED.format(request=request, answer=answer)),
            ),
            reasoning_effort=self._effort,
            sampling=Sampling(temperature=0, max_tokens=MAX_TOKENS),
            metadata={"purpose": "reading"},
        )
        failures: list[str] = []
        for _ in range(ATTEMPTS):
            try:
                reply = await self._client.complete(asked)
            except LLMError as error:
                failures.append(f"{type(error).__name__}: {error}")
                continue
            found = verdict(reply.text)
            if found is not None:
                return found
            failures.append(f"no verdict in {reply.text[:80]!r}")
        log.warning("an answer could not be read: %s", failures)
        raise ReadingError(f"an answer's reading could not be obtained: {failures}")


def verdict(text: str) -> bool | None:
    """The verdict `text` gives: True for YES, False for NO, whatever its case and the marks
    around it; None for anything else."""
    word = "".join(letter for letter in text if letter.isalpha()).upper()
    return {"YES": True, "NO": False}.get(word)
