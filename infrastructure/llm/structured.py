"""Structured completion with bounded attempts: a reply that is cut off by the token limit is
asked for again, and one that is invalid is told what was wrong.

An attempt also fails when the client gives up on a reply that does not come in time
(LLMBusyError). After the last attempt StructuredOutputError says how each one failed. Any
other error of the client propagates at once: the backend itself failed.

Every request carries the verdict its reply will be given, so that a log of the calls says how
each attempt failed. Once a reply has come, every later attempt is allowed half the token limit
the client reports that reply was given: a reply that loops until the limit cuts it off, or runs
far beyond the usual length, tends to do so again when asked again, while the first attempt
keeps the whole limit, since some valid replies run to thousands of tokens.
"""

import re
from typing import NamedTuple, TypeVar

from pydantic import BaseModel, ValidationError

from infrastructure.config import describe_validation_error
from infrastructure.llm.base import (
    LLMBusyError,
    LLMClient,
    LLMRequest,
    LLMResponse,
    Message,
    StructuredOutputError,
)

T = TypeVar("T", bound=BaseModel)

TRUNCATED = "cut off by the token limit"
INVALID = "invalid: {error}"
CORRECTION = (
    "That reply was invalid ({error}). Reply again with only a JSON object in the required format."
)
"""What the model is told after an invalid reply, with the reply's validation error."""

_ESCAPE = re.compile(r"\\(.)", re.DOTALL)
_ESCAPED = set('"\\/ntu')


async def complete_structured(
    client: LLMClient, request: LLMRequest, model: type[T], *, attempts: int = 3
) -> T:
    """Ask for a reply matching `model`'s JSON schema and return it validated.

    A reply is read as JSON in which a backslash stands for itself unless it begins a quote, a
    backslash, a slash, a newline, a tab or a unicode escape. A reply cut off by the token
    limit, or not answered in time, is asked for again as it was; an invalid one is sent back
    with `CORRECTION` of its validation error and the reply requested again, this and every
    later request marked `after_invalid` (a client may then enforce the schema). Each call's
    metadata gains its `attempt` number.
    """

    def verdict(response: LLMResponse) -> str | None:
        reply = _read(model, response)
        return reply.failure if isinstance(reply, _Unread) else None

    request = request.model_copy(
        update={"json_schema": model.model_json_schema(), "verdict": verdict}
    )
    messages = request.messages
    failures: list[str] = []
    text, limit = "", None
    for attempt in range(1, _check(attempts) + 1):
        response = await _call(client, _attempt(request, messages, attempt, limit), failures)
        if response is None:
            continue
        text, limit = response.text, limit or response.max_tokens
        reply = _read(model, response)
        if not isinstance(reply, _Unread):
            return reply
        failures.append(reply.failure)
        if reply.error is not None:
            messages = (
                *messages,
                Message(role="assistant", content=text),
                Message(
                    role="user",
                    content=CORRECTION.format(error=describe_validation_error(reply.error)),
                ),
            )
            request = request.model_copy(update={"after_invalid": True})
    raise StructuredOutputError(model.__name__, failures, text)


class _Unread(NamedTuple):
    """Why a structured reply cannot be read, and its validation error if it was invalid."""

    failure: str
    error: ValidationError | None = None


def _read(model: type[T], response: LLMResponse) -> T | _Unread:
    """The reply in `response` validated as `model`, or why it cannot be read."""
    if response.truncated:
        return _Unread(TRUNCATED)
    try:
        return model.model_validate_json(_lone_backslashes(response.text))
    except ValidationError as error:
        return _Unread(INVALID.format(error=describe_validation_error(error)), error)


async def _call(client: LLMClient, request: LLMRequest, failures: list[str]) -> LLMResponse | None:
    """The reply to `request`, or None, with the failure added to `failures`, if it did not
    come in time."""
    try:
        return await client.complete(request)
    except LLMBusyError as error:
        failures.append(str(error))
        return None


def _lone_backslashes(text: str) -> str:
    """`text` with every backslash doubled that begins no JSON escape, or the escape of a
    backspace, a form feed or a carriage return, which no reply means, so that it stands for
    itself as its writer meant: a reply that quotes code in a string often leaves a regular
    expression's `\\d` or `\\b` as it is, and one that writes mathematics LaTeX's `\\frac`,
    `\\beta` or `\\right`. Other valid JSON is unchanged."""
    return _ESCAPE.sub(
        lambda escape: escape[0] if escape[1] in _ESCAPED else "\\" + escape[0], text
    )


def _check(attempts: int) -> int:
    if attempts < 1:
        raise ValueError("attempts must be at least 1")
    return attempts


def _attempt(
    request: LLMRequest, messages: tuple[Message, ...], attempt: int, limit: int | None
) -> LLMRequest:
    """`request` with `messages` as attempt number `attempt`, allowed half of `limit`, the
    token limit of the first reply, once there is one."""
    update = {"messages": messages, "metadata": {**request.metadata, "attempt": attempt}}
    if limit is not None:
        update["sampling"] = request.sampling.model_copy(update={"max_tokens": (limit + 1) // 2})
    return request.model_copy(update=update)
