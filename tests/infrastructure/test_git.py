import subprocess
from datetime import UTC, datetime, timedelta, timezone

import pytest

from infrastructure.git import GitError, Repository

START = datetime(2030, 1, 1, 9, 0, tzinfo=UTC)


@pytest.fixture
def repo(tmp_path) -> Repository:
    return Repository.init(tmp_path / "ana", user_name="Ana", user_email="ana@agents.invalid")


def _write(repo: Repository, relative: str, text: str) -> None:
    path = repo.path / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _git(repo: Repository, *args: str) -> str:
    """What git itself reads in the repository, apart from the wrapper under test."""
    command = ["git", "-C", str(repo.path), *args]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


def test_the_sizes_of_files_as_tags_hold_them_are_read_at_once(repo):
    _write(repo, "trace.jsonl", "one\n")
    repo.commit("day 1", date=START)
    repo.tag("day-01")
    _write(repo, "trace.jsonl", "one\ntwo\n")
    repo.commit("day 2", date=START + timedelta(days=1))
    repo.tag("day-02")
    names = [
        "day-01:trace.jsonl",
        "day-02:trace.jsonl",
        "day-02:session.jsonl",
        "day-03:trace.jsonl",
    ]
    assert repo.sizes(names) == dict(zip(names, [4, 8, None, None], strict=True))
    assert repo.sizes([]) == {}


def test_commit_date_keeps_its_offset(repo):
    date = datetime(2030, 1, 1, 21, 30, tzinfo=timezone(timedelta(hours=8)))
    _write(repo, "a.md", "a\n")
    repo.commit("a", date=date)
    assert _git(repo, "log", "-1", "--format=%aI %cI") == f"{date.isoformat()} {date.isoformat()}"


def test_has_changes_sees_new_modified_and_deleted_files(repo):
    assert not repo.has_changes()
    _write(repo, "memory/diary/day-0001.md", "d1\n")
    assert repo.has_changes()
    repo.commit("d1", date=START)
    assert not repo.has_changes()
    _write(repo, "memory/diary/day-0001.md", "d1 revised\n")
    assert repo.has_changes()
    repo.commit("revise", date=START)
    (repo.path / "memory/diary/day-0001.md").unlink()
    assert repo.has_changes()


def test_an_empty_commit_must_be_asked_for(repo):
    _write(repo, "policy.md", "v1\n")
    first = repo.commit("v1", date=START)
    with pytest.raises(GitError, match="nothing to commit"):
        repo.commit("unchanged", date=START)
    empty = repo.commit("Reviewed; nothing changed", date=START, allow_empty=True)
    assert _git(repo, "rev-parse", "HEAD^") == first and _git(repo, "diff", first, empty) == ""


def test_reset_hard_restores_the_exact_tree(repo):
    _write(repo, "policy.md", "v1\n")
    first = repo.commit("v1", date=START)
    _write(repo, "policy.md", "v2\n")
    _write(repo, "skills/new.md", "new\n")
    repo.commit("v2", date=START + timedelta(days=1))
    _write(repo, "scratch/uncommitted.md", "lost\n")

    repo.reset_hard(first)
    assert repo.head() == first
    assert sorted(p.name for p in repo.path.iterdir()) == [".git", "policy.md"]
    assert (repo.path / "policy.md").read_text() == "v1\n"


def test_a_tag_is_moved_only_when_forced(repo):
    _write(repo, "policy.md", "v1\n")
    first = repo.commit("v1", date=START)
    repo.tag("day-0001")
    _write(repo, "policy.md", "v2\n")
    second = repo.commit("v2", date=START + timedelta(days=1))
    with pytest.raises(GitError):
        repo.tag("day-0001")
    assert _git(repo, "rev-parse", "day-0001") == first
    repo.tag("day-0001", force=True)
    assert _git(repo, "rev-parse", "day-0001") == second


def test_failures_raise_git_error(repo):
    with pytest.raises(GitError) as failure:
        repo.head()
    assert failure.value.returncode != 0 and failure.value.stderr
    _write(repo, "a.md", "a\n")
    repo.commit("a", date=START)
    with pytest.raises(GitError, match="nothing to commit"):
        repo.commit("again", date=START)
    with pytest.raises(GitError):
        repo.reset_hard("missing")
    with pytest.raises(ValueError):
        repo.commit("naive", date=datetime(2030, 1, 1))


def test_a_directory_without_a_repository_never_reaches_an_enclosing_one(repo):
    _write(repo, "nested/notes.md", "n\n")
    repo.commit("nested", date=START)
    with pytest.raises(GitError):
        Repository(repo.path / "nested").head()


def test_host_git_setup_is_ignored(tmp_path, monkeypatch):
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    for hook in ("pre-commit", "commit-msg", "post-commit"):
        (hooks / hook).write_text("#!/bin/sh\nexit 1\n")
        (hooks / hook).chmod(0o755)
    host_config = tmp_path / "host.gitconfig"
    host_config.write_text(
        "[commit]\n\tgpgSign = true\n[user]\n\tsigningKey = missing\n"
        f"[core]\n\thooksPath = {hooks}\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(host_config))
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "elsewhere"))

    repo = Repository.init(tmp_path / "ana", user_name="Ana", user_email="ana@agents.invalid")
    _write(repo, "a.md", "a\n")
    repo.commit("a", date=START)  # no hook ran and nothing was signed
    assert not repo.has_changes()
    assert (repo.path / ".git").is_dir() and not (tmp_path / "elsewhere").exists()
