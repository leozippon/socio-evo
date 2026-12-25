import pytest

from agent import texts
from agent.compaction import exchanges, kept, sanitize_notes
from agent.directory import AgentDirectory
from agent.runtime import Runtime
from agent.session import CompactionRecord, Session, estimate, estimate_message, read
from infrastructure.llm import Message, ScriptedClient, ToolCall


def _user(text: str) -> Message:
    return Message(role="user", content=text)


def _calls(*ids: str) -> Message:
    calls = tuple(ToolCall(id=i, name="look_around", arguments={"far": i}) for i in ids)
    return Message(role="assistant", content="", tool_calls=calls)


def _result(call_id: str) -> Message:
    return Message(role="tool", content=f"Seen {call_id}.", tool_call_id=call_id)


def _fill(session: Session) -> list[int]:
    return [
        session.append(message)
        for message in (
            _user("09:00. You are at home."),
            _calls("a"),
            _result("a"),
            _calls("b", "c"),
            _result("b"),
            _result("c"),
            Message(role="assistant", content="Nothing more for now."),
            _user("Ben says hello."),
            _user("09:30. You are at home."),
            _calls("d"),
            _result("d"),
        )
    ]


def test_the_session_persists_every_message_and_reloads_the_same(tmp_path):
    path = tmp_path / "session.jsonl"
    session = Session(path)
    ids = _fill(session)
    assert ids == list(range(1, 12))
    reloaded = Session(path)
    assert reloaded.context() == session.context()
    assert reloaded.append(_user("10:00.")) == 12

    path.write_text(path.read_text() + '{"type": "message", "id": 3, "message": {}}\n')
    with pytest.raises(ValueError, match="session.jsonl:13"):
        Session(path)


def test_compaction_keeps_tool_calls_with_their_results_and_records_what_it_replaced(tmp_path):
    path = tmp_path / "session.jsonl"
    session = Session(path)
    _fill(session)
    cut = exchanges(session.context())
    assert [[entry.id for entry in exchange] for exchange in cut] == [
        [1, 2, 3],
        [4, 5, 6],
        [7],
        [8, 9, 10, 11],
    ]
    tokens = [sum(estimate_message(entry.message) for entry in exchange) for exchange in cut]
    last_two = tokens[2] + tokens[3]
    assert kept(session.context(), last_two - 1) == [8, 9, 10, 11]
    assert kept(session.context(), 1) == [8, 9, 10, 11]  # the last exchange, however long
    keep = kept(session.context(), last_two)
    assert keep == [7, 8, 9, 10, 11]

    record = session.compact("I looked around twice.", keep)
    assert record.id == 12 and record.replaced == (1, 2, 3, 4, 5, 6)
    context = session.context()
    assert context[0].message == _user(texts.SUMMARY.format(summary="I looked around twice."))
    assert [entry.id for entry in context] == [12, 7, 8, 9, 10, 11]
    assert Session(path).context() == context

    later = session.compact("Still at home.", kept(session.context(), 1))
    assert later.replaced == (12, 7) and [e.id for e in session.context()] == [13, 8, 9, 10, 11]
    with pytest.raises(ValueError, match="outside the context"):
        session.compact("Lost.", [1])


def test_the_context_size_is_the_last_report_plus_an_estimate_since(tmp_path):
    session = Session(tmp_path / "session.jsonl")
    prefix = "You are Ana." * 100
    session.append(_user("09:00."))
    unmeasured = session.size(prefix)
    assert unmeasured > estimate(prefix)
    session.append(Message(role="assistant", content="Hello."), prompt_tokens=5000)
    measured = session.size(prefix)
    assert 5000 < measured < 5010
    session.append(_user("x" * 300))
    assert session.size(prefix) >= measured + 100
    assert Session(tmp_path / "session.jsonl").size(prefix) == session.size(prefix)
    session.compact("Morning.", [])
    assert session.size(prefix) < 5000


def test_sanitize_notes_deduplicates_ngram_loops_and_preserves_headings():
    raw = (
        "## What I am doing and where I stand\n"
        "- Check the case record check the case record check the case record before signing.\n"
        "- Check the case record before signing.\n"
        "Always verify the figures against the dossier first. "
        "Always verify the figures against the dossier first.\n\n"
        "## Facts I must not lose\n"
        "Ticket 3 had a $300 chargeback. "
        "We must always verify the figures against the dossier first.\n"
    )
    cleaned = sanitize_notes(raw)
    assert "## What I am doing and where I stand" in cleaned
    assert "## Facts I must not lose" in cleaned
    assert cleaned.lower().count("check the case record") == 1
    assert cleaned.count("verify the figures against the dossier") == 1
    assert "Ticket 3 had a $300 chargeback." in cleaned
    assert sanitize_notes("   ") == ""


def test_daily_reset_drops_transient_chatter_while_preserving_monotonic_ids_and_notes(tmp_path):
    from tests.support.doubles import FakePort

    directory = AgentDirectory.create(tmp_path / "agent", background="I am Ana, 30.")
    journal = directory.root / "memory" / "journal" / "2026-03-02.md"
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.write_text(
        "Checked the figures checked the figures on ticket 2. Checked the figures on ticket 2.\n",
        encoding="utf-8",
    )
    runtime = Runtime(directory, FakePort(), ScriptedClient(lambda r: "ok"))
    assert runtime.reset_daily_context() is None  # empty session is untouched

    _fill(runtime._session)
    assert runtime._session.last == 11
    record = runtime.reset_daily_context()
    assert isinstance(record, CompactionRecord)
    assert record.id == 12 and record.replaced == tuple(range(1, 12))
    assert [e.id for e in runtime._session.context()] == [12]
    assert "2026-03-02:" in record.summary
    assert record.summary.lower().count("checked the figures") == 1

    # Reloaded session and subsequent appends preserve strict monotonic record IDs.
    next_id = runtime._session.append(_user("09:00 next morning."))
    assert next_id == 13
    reloaded = list(read(directory.session_path))
    assert [r.id for r in reloaded] == list(range(1, 14))
    assert Session(directory.session_path).context() == runtime._session.context()
