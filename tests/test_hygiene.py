"""Generic-by-construction enforcement (AGENTS.md hard rules).

Three screens, and none of them can pass by not running:

1. `test_no_machine_absolute_paths` -- the objective check: no `/Users/` or
   `/Volumes/` prefix anywhere in tracked text. Unconditional, always.
2. `test_screening_terms_absent` -- the term screen over tracked text. It runs
   in two layers: a tracked, generic default list (`tests/hygiene_terms.txt`,
   category patterns only -- no names of any kind) that always applies, plus the
   gitignored `.hygiene_blocklist` at the repo root, applied additively when
   present so real client/site/person names screen locally without ever being
   committed. Which layers ran is named in the assertion message and, when the
   private layer is absent, raised as a warning -- the earlier version skipped
   the whole screen when that file was missing, i.e. did nothing on every fresh
   clone and in CI while reporting green.
3. `test_commit_messages_are_clean` -- the same two layers plus the path
   prefixes, over `git log --format=%B`. AGENTS.md says the rule covers commit
   messages; nothing enforced that until this test. It skips only when the
   checkout is not a git repository (a source tarball), and says so.

A third, optional layer is the central private list shared by every repo on a
machine: `$HYGIENE_BLOCKLIST`, else `$SRCDIR/env/agents/hygiene_blocklist.txt`
(`~/src` when SRCDIR is unset). Like the repo layer it is additive and its
absence is a warning, never a silent pass.

Template provenance: copied from geocalval tests/test_hygiene.py (27caa12,
2026-10-27) into env agents/templates/hygiene/; env is the canonical copy
from here on. Fix here first, then re-copy into repos on their next touch.
2026-10-28 (coincident adoption): layer-absent notices go through logging,
not warnings.warn, so repos with filterwarnings=error stay green on a fresh
clone; a line carrying "hygiene: reviewed" is skipped by the term screen
only; typed and lint-clean (ruff, mypy strict, codespell markers).

All term files use the same format: one case-insensitive Python regex per
line, `#` comments, blank lines ignored. A line that does not compile as a
regex is screened as a literal substring, so a plain name in the private layer
keeps working exactly as it did.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
from collections.abc import Iterable, Iterator
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TERMS = ROOT / "tests" / "hygiene_terms.txt"
PRIVATE_TERMS = ROOT / ".hygiene_blocklist"
CENTRAL_TERMS = Path(
    os.environ.get(
        "HYGIENE_BLOCKLIST",
        Path(os.environ.get("SRCDIR", Path.home() / "src"))
        / "env/agents/hygiene_blocklist.txt",
    )
)

SCAN_SUFFIXES = {
    ".py",
    ".md",
    ".toml",
    ".cfg",
    ".txt",
    ".yml",
    ".yaml",
    ".sh",
    ".env",
    ".lock",
}
# drop "sandbox" here if the repo wants its sandbox/ scripts and notes screened too
SKIP_PARTS = {
    ".git",
    ".pixi",
    ".tools",
    "sandbox",
    "__pycache__",
    ".pytest_cache",
    "build",
    "dist",
    ".egg-info",
}
#: the enforcement itself carries the patterns, so it cannot screen itself
SELF = {".hygiene_blocklist", "hygiene_terms.txt", "test_hygiene.py"}

PATH_PREFIXES = ("/Volumes/", "/Users/")


def _candidates() -> Iterable[Path]:
    """Tracked files in a git checkout -- an untracked local file (a `.env` holding
    credentials, a scratch note) is not this repository's content and is never read (PR #6
    review); every file under ROOT in a source tarball, which has no index to ask."""
    if (ROOT / ".git").exists():
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True
        ).stdout.decode()
        return [ROOT / f for f in out.split("\0") if f]
    return ROOT.rglob("*")


def _tracked_texts() -> Iterator[tuple[Path, str]]:
    for p in _candidates():
        # the basename too: a file named exactly `.env` has no suffix (Path('.env').suffix
        # is ''), so a suffix test alone let it pass every screen (PR #6 Copilot pass 3)
        if (
            p.is_dir()
            or not p.exists()
            or (p.suffix not in SCAN_SUFFIXES and p.name not in SCAN_SUFFIXES)
        ):
            continue
        if any(part in SKIP_PARTS or part.endswith(".egg-info") for part in p.parts):
            continue
        if p.name in SELF:
            continue
        yield p, p.read_text(errors="replace")


def _compile(path: Path) -> list[tuple[str, re.Pattern[str]]]:
    """[(raw_line, compiled_pattern)] from a terms file; non-regex lines are literals."""
    out: list[tuple[str, re.Pattern[str]]] = []
    for line in path.read_text().splitlines():
        t = line.strip()
        if not t or t.startswith("#"):
            continue
        try:
            rx = re.compile(t, re.IGNORECASE)
        except re.error:
            rx = re.compile(re.escape(t), re.IGNORECASE)
        out.append((t, rx))
    return out


def screening_layers() -> tuple[list[tuple[str, re.Pattern[str]]], str]:
    """([(raw, rx), ...], description) -- the term layers in force, and what ran.

    The default layer is tracked and therefore always present; its absence is an
    error, not a skip. The private layer is additive and optional.
    """
    if not DEFAULT_TERMS.exists():
        msg = (
            f"the tracked default screening list is missing: "
            f"{DEFAULT_TERMS.relative_to(ROOT)}. It is the layer that runs on a "
            "fresh clone and in CI; without it the term screen checks nothing."
        )
        raise AssertionError(msg)
    pats = _compile(DEFAULT_TERMS)
    desc = f"default {DEFAULT_TERMS.relative_to(ROOT)} ({len(pats)} patterns)"
    if PRIVATE_TERMS.exists():
        priv = _compile(PRIVATE_TERMS)
        pats += priv
        desc += f" + private {PRIVATE_TERMS.name} ({len(priv)} patterns)"
    else:
        desc += (
            f" ONLY -- private {PRIVATE_TERMS.name} absent, so client/site/person "
            "names are NOT screened in this checkout"
        )
        logging.getLogger(__name__).warning(desc)
    if CENTRAL_TERMS.exists():
        cen = _compile(CENTRAL_TERMS)
        pats += cen
        desc += f" + central {CENTRAL_TERMS.name} ({len(cen)} patterns)"
    else:
        logging.getLogger(__name__).warning(
            "central blocklist absent (%s); set HYGIENE_BLOCKLIST or deploy env -- "
            "cross-repo private terms are NOT screened",
            CENTRAL_TERMS,
        )
    return pats, desc


#: a line a human has read and accepted (a prompt for a password, an env var name) carries
#: this marker and is skipped by the TERM screen only; the path screen stays unconditional
REVIEWED = "hygiene: reviewed"


def _hits(text: str, pats: list[tuple[str, re.Pattern[str]]]) -> list[str]:
    text = "\n".join(line for line in text.splitlines() if REVIEWED not in line)
    return sorted({raw for raw, rx in pats if rx.search(text)})


# ---------------------------------------------------------------------------
# 1. objective: machine-specific absolute paths
# ---------------------------------------------------------------------------
def test_no_machine_absolute_paths() -> None:
    bad = []
    for p, txt in _tracked_texts():
        for needle in PATH_PREFIXES:
            if needle in txt:
                bad.append(f"{p.relative_to(ROOT)}: contains '{needle}'")
    assert not bad, "machine-specific absolute paths in tracked content:\n" + "\n".join(
        bad
    )


# ---------------------------------------------------------------------------
# 1b. American English in tracked text (dshean 2026-09-17: meters, colors, center, gray,
#     labeled, -ize). The stems are assembled from halves so this file passes its own screen.
# ---------------------------------------------------------------------------
_BRITISH = [
    a + b
    for a, b in (
        ("met", "re"),
        ("cent", "re"),
        ("cent", "red"),
        ("cent", "ring"),
        ("col", "our"),
        ("neighb", "our"),
        ("behavi", "our"),
        ("flav", "our"),
        ("hon", "our"),
        ("gr", "ey"),
        ("label", "led"),
        ("label", "ling"),
        ("model", "led"),
        ("model", "ling"),
        ("travel", "led"),
        ("arte", "fact"),
        ("progra", "mme"),
        ("defe", "nce"),  # codespell:ignore
        ("lice", "nce"),  # codespell:ignore
        ("analo", "gue"),
        ("catalo", "gue"),
        ("normal", "is"),
        ("serial", "is"),
        ("summar", "is"),  # codespell:ignore
        ("recogn", "is"),
        ("initial", "is"),
        ("optim", "ise"),
        ("minim", "ise"),
        ("maxim", "ise"),
        ("visual", "is"),
        ("util", "ise"),
        ("organ", "is"),
        ("whi", "lst"),
        # the verb only: the plural noun of 'analysis' is spelled the same way in both
        ("anal", "yse(?!s)"),  # codespell:ignore
        ("anal", "ysing"),
    )
]
#: the one exception, a name this package does not own the spelling of
_BRITISH_ALLOWED = (
    "Nearest" + "Neighb" + "our",
)  # the point service's parameter value


def test_tracked_text_is_american_english() -> None:
    pat = re.compile("(?i)(" + "|".join(_BRITISH) + ")")
    bad = []
    for p, txt in _tracked_texts():
        # LICENSE and the lockfile quote text that is not this package's (the lock carries
        # third-party packages' license strings); both are still path- and term-screened
        if p.name in ("LICENSE", "pixi.lock"):
            continue
        text = txt
        for allowed in _BRITISH_ALLOWED:
            text = text.replace(allowed, "")
        for i, line in enumerate(text.splitlines(), 1):
            m = pat.search(line)
            if m:
                bad.append(f"{p.relative_to(ROOT)}:{i}: {m.group(0)!r}")
    assert not bad, "British spelling in tracked content:\n" + "\n".join(bad[:40])


# ---------------------------------------------------------------------------
# 2. term screen over tracked text -- default layer + optional private layer
# ---------------------------------------------------------------------------
def test_the_default_screening_layer_is_tracked_and_populated() -> None:
    """The anti-vacuity guard: the always-on layer must exist and carry patterns."""
    pats, desc = screening_layers()
    assert len(_compile(DEFAULT_TERMS)) >= 20, (
        f"the tracked default list looks empty -- {desc}"
    )
    assert pats, desc


def test_screening_terms_absent() -> None:
    pats, desc = screening_layers()
    bad = []
    for p, txt in _tracked_texts():
        for raw in _hits(txt, pats):
            bad.append(f"{p.relative_to(ROOT)}: matched {raw!r}")
    assert not bad, (
        f"screening terms in tracked content [layers: {desc}]:\n" + "\n".join(bad)
    )


# ---------------------------------------------------------------------------
# 3. the same screen over commit messages (AGENTS.md says the rule covers them)
# ---------------------------------------------------------------------------
def _commit_messages() -> tuple[str | None, str | None]:
    """(text, None) or (None, honest_reason_to_skip)."""
    if not (ROOT / ".git").exists():
        return (
            None,
            "not a git checkout (source tarball) -- no commit messages to screen",
        )
    try:
        r = subprocess.run(
            ["git", "-C", str(ROOT), "log", "--format=%B"],
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        return None, "git is not on PATH -- commit messages NOT screened"
    if r.returncode != 0:
        return None, f"git log failed ({r.returncode}): {r.stderr.strip()[:200]}"
    return r.stdout, None


def test_commit_messages_are_clean() -> None:
    text, why = _commit_messages()
    if text is None:
        pytest.skip(str(why))
    pats, desc = screening_layers()
    bad = [f"matched {raw!r}" for raw in _hits(text, pats)]
    bad += [f"contains '{n}'" for n in PATH_PREFIXES if n in text]
    n_lines = len(text.splitlines())
    assert not bad, (
        f"screening terms in commit messages [layers: {desc}; "
        f"{n_lines} message lines screened]:\n" + "\n".join(bad)
    )
