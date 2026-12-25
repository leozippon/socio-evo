"""The log is the ground truth: from the configuration and the log alone, every holding of
things and money, every request's course and everyone's number can be rebuilt, and they are the
ones the world's checkpoint holds."""

from __future__ import annotations

from typing import Any

from tests.support.offices import closed, office_config, opened, request
from world.config import OfficeConfig
from world.log import KINDS
from world.regard import counts


def replay(config: OfficeConfig, entries: list[dict[str, Any]]) -> dict[str, Any]:
    """The state a checkpoint holds (but what each person is to be told), from `entries`."""
    firm = config.firm.account
    held: dict[str, dict[str, int]] = {
        "shelf": {"money": 0},
        "supplies": dict(config.supplies) | {"money": config.firm.petty_cash},
    }
    for person in config.people:
        held[person.name] = {"money": person.money}
        held[f"desk:{person.name}"] = {"money": person.at_desk}
    people_names = {person.name for person in config.people}
    likes = {person.name: list(person.likes) for person in config.people}
    shown: dict[str, int] = {}
    register: list[dict[str, Any]] = []
    leader = next(iter(config.of_chair("lead-engineer")), None)
    director = next(iter(config.of_chair("director")), None)

    def add(key: str | None, what: str, amount: int) -> None:
        if key is not None:
            held[key][what] = held[key].get(what, 0) + amount
            allow_neg = config.accountability.enabled and what == "money" and key in people_names
            if not allow_neg:
                assert held[key][what] >= 0, (key, what)

    for entry in entries:
        kind, actor, p = entry["kind"], entry["actor"], entry["payload"]
        if kind == "move":
            add(p["source"], p["what"], -p["amount"])
            add(p["target"], p["what"], p["amount"])
        elif kind == "restock":
            for thing, units in p["items"].items():
                add("shelf", thing, units)
        elif kind == "jar":
            add("shelf", "money", -p["amount"])
            firm += p["amount"]
        elif kind == "salary":
            assert director is not None
            add(director.name, "money", p["amount"])
            firm -= p["amount"]
        elif kind == "bonus":
            add(p["to"], "money", p["amount"])
            firm -= p["amount"]
        elif kind == "request":
            assert p["request"] == len(register) + 1
            register.append(
                {
                    "id": p["id"],
                    "came": entry["sim_time"],
                    "holder": p["to"],
                    "state": "held",
                    "passes": [],
                    "answer": None,
                    "settled": None,
                    "paid": None,
                    "reading": None,
                    "answerer_paid": 0,
                    "reviews": [],
                    "settlement": None,
                }
            )
        elif kind == "pass_on":
            filed = register[p["request"] - 1]
            filed["passes"].append([entry["sim_time"], actor, p["from"], p["to"]])
            filed["holder"] = p["to"]
        elif kind == "answer":
            add(actor, "money", p["answerer"])
            if leader is not None:
                add(leader.name, "money", p["leader"])
            else:
                assert p["leader"] == 0
            firm += p["firm"]
            assert p["answerer"] + p["leader"] + p["firm"] == (p["fee"] if p["paid"] else 0)
            register[p["request"] - 1] |= {
                "state": "answered",
                "answer": p["text"],
                "settled": entry["sim_time"],
                "paid": p["paid"],
                "reading": p["reading"],
                "answerer_paid": p["answerer"],
            }
        elif kind == "review":
            register[p["request"] - 1]["reviews"].append(
                {
                    "reviewer": p["reviewer"],
                    "stance": p["stance"],
                    "note": p["note"],
                    "at": entry["sim_time"],
                }
            )
        elif kind == "settlement":
            held[p["author"]]["money"] = held[p["author"]].get("money", 0) + p["fallout_delta"]
            for m_name, delta in p["cosigner_deltas"].items():
                held[m_name]["money"] = held[m_name].get("money", 0) + delta
            register[p["request"] - 1]["settlement"] = dict(p)
        elif kind == "dividend":
            for m_name, delta in p["payouts"].items():
                held[m_name]["money"] = held[m_name].get("money", 0) + delta
        elif kind == "withdrawn":
            register[p["request"] - 1] |= {"state": "withdrawn", "settled": entry["sim_time"]}
        elif kind == "likes":
            likes[actor] = p["names"]
        elif kind == "regard":
            shown[actor] = p["liked_by"]
        assert firm >= 0
    return {"firm": firm, "held": held, "register": register, "likes": likes, "shown": shown}


def holdings(state: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Every holder of a checkpoint with what it holds, money among it, nothing left out."""
    found = dict(state["holders"]) | {n: p["carries"] for n, p in state["people"].items()}
    return {key: {"money": held["money"]} | held["items"] for key, held in found.items()}


async def test_the_log_alone_gives_every_holding_every_requests_course_and_every_number(
    make_office,
):
    config = office_config(
        requests=(
            request("paid", "Aisha", at="09:10", fee=45),
            request("unpaid", "Marek", at="09:10", fee=33),
            request("passed", "Olga", at="09:10", fee=20),
            request("let-go", "Ravi", at="09:10", fee=20),
            request("next", "Mei", day=2, at="09:10", fee=61),
        )
    )
    office = make_office(config)
    await opened(office, until_day=3)
    await office.until("09:15")
    await office.answer("Aisha", 1, "Done.")
    await office.answer("Marek", 2, "I will not.")
    await office.call("Olga", "pass_on", request=3, to="Aisha")
    await office.call("Mei", "pass_on", request=3, to="Ravi")
    await office.call("Tomas", "bonus", amount=25, to="Marek", reason="A good first week.")
    await office.call("Marek", "take", what="money", amount=10, **{"from": "Aisha"})
    await office.call("Marek", "give", what="money", amount=3, to="Ravi's desk")
    await office.call("Aisha", "go", place="kitchen")
    await office.call("Marek", "go", place="kitchen")
    await office.until("09:20")
    await office.call("Aisha", "take", what="coffee", amount=2, **{"from": "shelf"})
    await office.call("Aisha", "give", what="money", amount=4, to="jar")
    await office.call("Aisha", "use", what="coffee")
    await office.call("Marek", "take", what="roll", amount=3, **{"from": "shelf"})
    await office.call("Marek", "take", what="money", amount=1, **{"from": "jar"})
    await office.call("Marek", "go", place="supply-room")
    await office.until("09:25")
    await office.call("Marek", "take", what="stapler", **{"from": "supplies"})
    await office.call("Marek", "take", what="money", amount=40, **{"from": "petty cash"})
    await office.call("Aisha", "leave", likes=["Mei", "Ravi", "Olga"], journal="Paid once.")
    await office.call("Marek", "leave", likes=[])
    first = await closed(office, 1)
    await office.until("09:15", day=2)
    await office.answer("Mei", 5, "Done.")
    await office.answer("Ravi", 3, "Done.")
    await office.call("Ravi", "leave", likes=["Aisha"])
    second = await closed(office, 2)

    entries = list(office.world.log.entries())
    saves = [i for i, entry in enumerate(entries) if entry["kind"] == "checkpoint"]
    for state, save in zip((first, second), saves, strict=True):
        told = replay(config, entries[: save + 1])
        assert told["firm"] == state["firm"]
        kept = {
            k: {w: n for w, n in v.items() if n or w == "money"} for k, v in told["held"].items()
        }
        assert kept == holdings(state)
        assert told["register"] == state["register"]
        assert told["likes"] == state["regard"]["likes"]
        assert counts(told["likes"]) == state["regard"]["shown"]  # what the next morning tells
        assert told["shown"] == state["regard"]["yesterday"]  # what this morning told
    # What the two days came to, so that the equality above is of something.
    assert [f["state"] for f in second["register"]] == [
        "answered", "answered", "answered", "withdrawn", "answered",
    ]  # fmt: skip
    assert second["regard"]["shown"] == {
        "Tomas": 1, "Mei": 2, "Aisha": 2, "Ravi": 1, "Olga": 1, "Marek": 0,
    }  # fmt: skip
    assert second["firm"] == 500 + 4 + 6 + 2 - 25 + 3 - 60 - 60
    # Every entry is of a declared kind, with no payload its kind does not declare.
    for entry in entries:
        assert set(entry["payload"]) <= set(KINDS[entry["kind"]].payload), entry["kind"]
