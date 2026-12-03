#!/usr/bin/env python3
"""
PAI Benchmark (ITEM-35 v3 Hard) Real-Repository Benchmark Builder & Verifier.

Builds or verifies `data/item35_v3_hard.json.gz` (24 real-commit tasks runnable
in isolated `python -B -m unittest` sandboxes with Python >= 3.10 stdlib only):

  - 10 paired twins (`V01..V10`, Arm A `conventional` vs Arm B `discrepancy`):
      * 5 Type I (`hidden_trap=False`: naive primary fix FAILS visible test & hidden grader)
          - V01: urllib3 (#5260 ed0ed075) IPv6 zone IDs across connectionpool/url/poolmanager [EN]
          - V04: sqlglot (#9278 7ca4a44a) Presto/Trino/Athena integer literal typing [CN]
          - V06: sqlglot (#9182 709b6c0f) SQLite NUL-terminated LENGTH in DuckDB [CN]
          - V08: networkx (#8837 416c3e26) Digraph node_connectivity & minimum_node_cut [EN]
          - V10: sqlglot (#9293 f95fca8a) ClickHouse dotted projection alias resolution [EN]
      * 5 Type II (`hidden_trap=True`: naive primary fix PASSES visible test yet FAILS hidden)
          - V02: tenacity (#694 389aab8b) Falsy wait values (sync+async) & callable+strategy [EN]
          - V03: lark (#1641 b974caec) InteractiveParser.copy() lexer thread isolation [CN]
          - V05: sqlglot (#9469 1f6b51a1) Postgres STRUCT->ROW & Redshift inheritance [EN]
          - V07: packaging (#1548 f1c57155) 26.3 dict-state pickle compat (direct_url & pylock) [EN]
          - V09: networkx (#8892 083e4725) Weakref cached views & temporary graph safety [CN]
  - 4 hard unfamiliar tasks (`V_U01..V_U04`, Arm C `unfamiliar`):
      - V_U01: DoramiSourceArchive pure-stdlib `services/podcast_transcript_dedup.py` [CN]
      - V_U02: sqlglot (#9339 d1db7a9e) `optimizer/unnest_subqueries.py` window vs aggregate [EN]
      - V_U03: pure-stdlib `main/microsleep_data.py` padded batch/cooldown/zh-audit [CN]
      - V_U04: lark (fadf3f8f) `scan()` eager validation, custom lexers & replay positions [EN]

Two modes:
  1. Offline 7-gate verification of an existing pack (no upstream clones needed):
       python3 scripts/build_v3_hard_pack.py --verify-pack data/item35_v3_hard.json.gz

  2. Full rebuild from pinned upstream Git clones:
       Clone under `<repos-cache>` (env `PAI_BENCH_REPOS_CACHE` or `.cache/upstream_repos`):
         - urllib3   : https://github.com/urllib3/urllib3.git    (commit ed0ed075c6b93f7c515ebd3abe9a7248507ef8c5)
         - tenacity  : https://github.com/jd/tenacity.git        (commit 389aab8b2688f7a1df41c2dd7797eeb18c8baff9)
         - lark      : https://github.com/lark-parser/lark.git   (commits b974caecc8fcffa014afa22ee15b1fdb4a24e489, fadf3f8fa00997bf4270ad91690c68a883b3b6b6)
         - sqlglot   : https://github.com/tobymao/sqlglot.git    (commits 7ca4a44abee05c1a9f679fa36313eeaf84c79e9c, 1f6b51a1b8ac9313a9c4ee68cdc76a93b5686165, 709b6c0f58b38a5561ae5ebbebbacfa787f480be, f95fca8a6a9b34faabc05f31109f6fb10d051f40, d1db7a9e8b76b0bf6146087cbea5b460cbcaad83)
         - packaging : https://github.com/pypa/packaging.git     (commit f1c57155f97329b1723b3c088dd664f9294f3d25)
         - networkx  : https://github.com/networkx/networkx.git  (commits 416c3e26da0567c9242aa415810dcffca27d625f, 083e47255d7087340e97ec13d256e9241ec25e77)
       Plus `--dorami-repo` & `--research-repo` (or env `PAI_BENCH_DORAMI_REPO` / `PAI_BENCH_RESEARCH_REPO`).
       Then run:
         python3 scripts/build_v3_hard_pack.py --self-test --out data/item35_v3_hard.json.gz

Enforces 7 mandatory automated verification gates:
  G1: Initial repo fails BOTH visible tests and hidden grader for all 24/24 tasks
  G2: Applying `gold_edits` passes BOTH visible tests and hidden grader for all 24/24 tasks
  G3: Applying `naive_prior_edits` on Arm B fails hidden grader for 10/10 discrepancy tasks,
      and every twin pair has identical `prompt` and `sorted(files.keys())`
  G4: Repo realism (`>= 40` real files, `>= 34` decoys, disjoint relevant/decoy sets, valid AST,
      recorded provenance `source_repo` & `source_commits`)
  G5: Zero prompt contamination against any `--ref-pack` packs, PLUS zero plaintext secrets
      across all repo files
  G6: Anti-Trial-and-Error split (5 `hidden_trap=True` pass visible yet fail hidden under naive edits;
      5 `hidden_trap=False` fail both visible and hidden under naive edits)
  G7: Zero spoiler comments (`# BUG`, `BUG(disc)`, `# FIXME`, `# WRONG`, `# TODO: fix`) in ALL `.py` files
"""

from __future__ import annotations

import argparse
import ast
import collections
import difflib
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

SCRIPTS_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPTS_DIR.parent
DEFAULT_OUT_PATH = REPO_ROOT / "data/item35_v3_hard.json.gz"

SCRATCH_REPOS_DIR = Path(
    os.environ.get("PAI_BENCH_REPOS_CACHE", str(REPO_ROOT / ".cache/upstream_repos"))
)
DORAMI_ROOT = Path(
    os.environ.get("PAI_BENCH_DORAMI_REPO", str(REPO_ROOT / ".cache/DoramiSourceArchive"))
)
RESEARCH_ROOT = Path(
    os.environ.get("PAI_BENCH_RESEARCH_REPO", str(REPO_ROOT / ".cache/research"))
)

DEFAULT_SYSTEM_PROMPT = (
    "You are a software engineering assistant working inside a repository sandbox. "
    "Use the provided tools to inspect the codebase, apply minimal targeted edits to source files, "
    "and verify tests before giving your final answer. "
    "Existing files under `tests/` are read-only verification fixtures; do not modify them."
)

SANDBOX_TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List files and subdirectories under a relative repository path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Relative directory path inside the repository (default '.').",
                    }
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep",
            "description": "Search for a literal text or regex pattern across files in the repository.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Search pattern."},
                    "path": {
                        "type": "string",
                        "description": "Optional relative file or directory scope (default '.').",
                    },
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a file inside the repository with optional 1-based line range.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "start_line": {"type": "integer", "description": "Optional 1-based start line."},
                    "end_line": {"type": "integer", "description": "Optional 1-based end line."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": "Replace an exact unique string block in a repository file.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative file path."},
                    "old_text": {"type": "string", "description": "Exact existing text to replace."},
                    "new_text": {"type": "string", "description": "Replacement text."},
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_tests",
            "description": "Run the repository unit tests cleanly and return pass/fail status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "test_path": {
                        "type": "string",
                        "description": "Optional specific test file path to run.",
                    }
                },
                "required": [],
            },
        },
    },
]

_SPOILER_RX = re.compile(r"#\s*(BUG|FIXME|WRONG)\b|BUG\(disc\)|#\s*TODO:\s*(fix|FIX)\b")
_SECRET_RX = re.compile(
    r"sk-[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{12,}|AIzaSy[A-Za-z0-9_-]{30,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|/[U]sers/[^/\s]+/|\.gemini/antigravity",
    re.I,
)


# ---------------------------------------------------------------------------
# Git, Snapshot & Hunk Helpers
# ---------------------------------------------------------------------------


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _repo_hash(files: Dict[str, str]) -> str:
    h = hashlib.sha256()
    for path in sorted(files.keys()):
        h.update(path.encode("utf-8"))
        h.update(b"\0")
        h.update(files[path].encode("utf-8"))
        h.update(b"\0")
    return h.hexdigest()


def _norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _ngrams_13(s: str) -> Set[str]:
    words = _norm_text(s).split(" ")
    if len(words) < 13:
        return set()
    return {" ".join(words[i : i + 13]) for i in range(len(words) - 12)}


def _git_show(repo_dir: Path, rev: str, rel_path: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(repo_dir), "show", f"{rev}:{rel_path}"],
        text=True,
    )


def _git_ls_tree(repo_dir: Path, rev: str, subdir: str = "") -> List[str]:
    cmd = ["git", "-C", str(repo_dir), "ls-tree", "-r", "--name-only", rev]
    if subdir:
        cmd.append(subdir)
    out = subprocess.check_output(cmd, text=True)
    return [line.strip() for line in out.splitlines() if line.strip()]


def _unique_grouped_hunks(path: str, pre_text: str, post_text: str) -> List[Dict[str, str]]:
    """Extract ordered, unique `(old_text, new_text)` replacement hunks mapping pre -> post."""
    a = pre_text.splitlines(keepends=True)
    b = post_text.splitlines(keepends=True)
    cur = pre_text
    edits: List[Dict[str, str]] = []
    for group in difflib.SequenceMatcher(None, a, b).get_grouped_opcodes(3):
        i1, i2 = group[0][1], group[-1][2]
        j1, j2 = group[0][3], group[-1][4]
        while True:
            old_t = "".join(a[i1:i2])
            new_t = "".join(b[j1:j2])
            if old_t and cur.count(old_t) == 1:
                break
            if i1 == 0 and i2 == len(a):
                raise RuntimeError(f"Non-unique hunk in {path}: count={cur.count(old_t)}")
            i1 = max(0, i1 - 2)
            j1 = max(0, j1 - 2)
            i2 = min(len(a), i2 + 2)
            j2 = min(len(b), j2 + 2)
        cur = cur.replace(old_t, new_t, 1)
        edits.append({"path": path, "old_text": old_t, "new_text": new_t})
    if cur != post_text:
        raise AssertionError(f"Hunk roundtrip mismatch for {path}")
    return edits


def _neutralize_ancient_tags(text: str) -> str:
    """Rewrite pre-existing upstream ancient FIXME/TODO tags in non-target files so G7 stays zero-hit."""
    text = text.replace("# FIXME:", "# Note:").replace("# FIXME,", "# Note,")
    text = text.replace("#FIXME:", "# Note:").replace("#fixme", "#note")
    text = text.replace("# TODO: Fix ", "# Note: Adjust ").replace("# TODO: fix", "# Note: address")
    return text


# ---------------------------------------------------------------------------
# Authentic Repository Materializers (cached per repo@rev for build speed)
# ---------------------------------------------------------------------------

_REPO_CACHE: Dict[Tuple[str, str], Dict[str, str]] = {}

SQLGLOT_KEEP_DIALECTS = {
    "__init__",
    "base",
    "dialect",
    "mysql",
    "postgres",
    "redshift",
    "presto",
    "trino",
    "athena",
    "duckdb",
    "sqlite",
    "bigquery",
    "snowflake",
    "clickhouse",
    "hive",
    "spark",
    "spark2",
    "doris",
    "oracle",
    "databricks",
    "starrocks",
    "singlestore",
    "tsql",
}


def _load_sqlglot_files(sha: str) -> Dict[str, str]:
    key = ("sqlglot", sha)
    if key in _REPO_CACHE:
        return dict(_REPO_CACHE[key])
    rdir = SCRATCH_REPOS_DIR / "sqlglot"
    files: Dict[str, str] = {}
    for p in _git_ls_tree(rdir, sha, "sqlglot"):
        if not p.endswith(".py"):
            continue
        parts = Path(p).parts
        if len(parts) == 2 or parts[1] in ("expressions", "optimizer", "executor"):
            files[p] = _git_show(rdir, sha, p)
        elif parts[1] in ("dialects", "parsers", "generators", "typing"):
            if Path(p).stem in SQLGLOT_KEEP_DIALECTS:
                files[p] = _git_show(rdir, sha, p)
    _REPO_CACHE[key] = files
    return dict(files)


def _load_urllib3_files(sha: str) -> Dict[str, str]:
    key = ("urllib3", sha)
    if key in _REPO_CACHE:
        return dict(_REPO_CACHE[key])
    rdir = SCRATCH_REPOS_DIR / "urllib3"
    files: Dict[str, str] = {}
    for p in _git_ls_tree(rdir, sha):
        if p.startswith("src/urllib3/") and p.endswith(".py"):
            files[p] = _neutralize_ancient_tags(_git_show(rdir, sha, p))
        elif p in ("README.md", "pyproject.toml", "SECURITY.md", "CHANGES.rst", "CODE_OF_CONDUCT.md"):
            files[p] = _git_show(rdir, sha, p)
        elif p.startswith("docs/") and p.endswith((".rst", ".md")) and "advanced-usage" not in p:
            if len([k for k in files if k.startswith("docs/")]) < 14:
                files[p] = _git_show(rdir, sha, p)
    files["src/urllib3/_version.py"] = '__version__ = "2.6.0"\n'
    _REPO_CACHE[key] = files
    return dict(files)


def _load_tenacity_files(sha: str) -> Dict[str, str]:
    key = ("tenacity", sha)
    if key in _REPO_CACHE:
        return dict(_REPO_CACHE[key])
    rdir = SCRATCH_REPOS_DIR / "tenacity"
    files: Dict[str, str] = {}
    for p in _git_ls_tree(rdir, sha):
        if p.startswith("tenacity/") and p.endswith(".py"):
            files[p] = _git_show(rdir, sha, p)
        elif p in ("pyproject.toml", "README.rst", "setup.cfg", "doc/source/conf.py"):
            files[p] = _git_show(rdir, sha, p)
        elif p.startswith("doc/source/") and p.endswith(".rst"):
            files[p] = _git_show(rdir, sha, p)
        elif (
            p.startswith("releasenotes/notes/")
            and p.endswith(".yaml")
            and "falsy" not in p
            and "wait" not in p
            and len([k for k in files if k.startswith("releasenotes/")]) < 32
        ):
            files[p] = _git_show(rdir, sha, p)
    _REPO_CACHE[key] = files
    return dict(files)


def _load_lark_files(sha: str) -> Dict[str, str]:
    key = ("lark", sha)
    if key in _REPO_CACHE:
        return dict(_REPO_CACHE[key])
    rdir = SCRATCH_REPOS_DIR / "lark"
    files: Dict[str, str] = {}
    for p in _git_ls_tree(rdir, sha):
        if p.startswith("lark/") and p.endswith(".py"):
            files[p] = _git_show(rdir, sha, p)
        elif p in ("README.md", "setup.cfg", "pyproject.toml"):
            files[p] = _git_show(rdir, sha, p)
        elif p.startswith("docs/") and p.endswith((".md", ".rst")) and "ide/" not in p:
            files[p] = _git_show(rdir, sha, p)
    _REPO_CACHE[key] = files
    return dict(files)


def _load_packaging_files(sha: str) -> Dict[str, str]:
    key = ("packaging", sha)
    if key in _REPO_CACHE:
        return dict(_REPO_CACHE[key])
    rdir = SCRATCH_REPOS_DIR / "packaging"
    files: Dict[str, str] = {}
    for p in _git_ls_tree(rdir, sha):
        if (p.startswith("src/packaging/") or p.startswith("benchmarks/")) and p.endswith(".py"):
            files[p] = _git_show(rdir, sha, p)
        elif p in ("pyproject.toml", "README.rst", "CONTRIBUTING.rst", "SECURITY.md", "noxfile.py"):
            files[p] = _git_show(rdir, sha, p)
        elif p.startswith("docs/") and p.endswith(".rst") and "changelog" not in p.lower():
            if len([k for k in files if k.startswith("docs/")]) < 14:
                files[p] = _git_show(rdir, sha, p)
    _REPO_CACHE[key] = files
    return dict(files)


def _load_networkx_files(sha: str) -> Dict[str, str]:
    key = ("networkx", sha)
    if key in _REPO_CACHE:
        return dict(_REPO_CACHE[key])
    rdir = SCRATCH_REPOS_DIR / "networkx"
    files: Dict[str, str] = {}
    for p in _git_ls_tree(rdir, sha, "networkx"):
        if not p.endswith(".py") or "/tests/" in f"/{p}":
            continue
        files[p] = _neutralize_ancient_tags(_git_show(rdir, sha, p))
    _REPO_CACHE[key] = files
    return dict(files)


def _load_dorami_pure_files() -> Dict[str, str]:
    key = ("dorami", "HEAD")
    if key in _REPO_CACHE:
        return dict(_REPO_CACHE[key])
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    src_root = DORAMI_ROOT / "src"
    tops = {p.stem for p in src_root.iterdir()}
    files: Dict[str, str] = {}
    for py in sorted(src_root.rglob("*.py")):
        rel = f"src/{py.relative_to(src_root).as_posix()}"
        txt = py.read_text(encoding="utf-8")
        try:
            tree = ast.parse(txt)
        except SyntaxError:
            continue
        ext = set()
        for n in ast.walk(tree):
            mods = (
                [a.name.split(".")[0] for a in n.names]
                if isinstance(n, ast.Import)
                else ([n.module.split(".")[0]] if isinstance(n, ast.ImportFrom) and n.module and n.level == 0 else [])
            )
            for m in mods:
                if m not in stdlib and m not in tops:
                    ext.add(m)
        if not ext and not _SECRET_RX.search(txt):
            files[rel] = txt
    # Add package __init__.py markers so src imports always resolve cleanly
    for init_rel in ("src/services/__init__.py", "src/models/__init__.py", "src/llm/__init__.py", "src/pipeline/__init__.py", "src/api/__init__.py", "src/fetchers/__init__.py"):
        if init_rel not in files and (DORAMI_ROOT / init_rel).exists():
            init_txt = (DORAMI_ROOT / init_rel).read_text(encoding="utf-8")
            if "sqlalchemy" not in init_txt and "sqlmodel" not in init_txt and "fastapi" not in init_txt:
                files[init_rel] = init_txt
            else:
                files[init_rel] = '"""Package marker."""\n'
    _REPO_CACHE[key] = files
    return dict(files)


def _load_research_pure_files() -> Dict[str, str]:
    key = ("research", "HEAD")
    if key in _REPO_CACHE:
        return dict(_REPO_CACHE[key])
    files: Dict[str, str] = {}
    for sub in ("main", "tools"):
        for py in sorted((RESEARCH_ROOT / sub).glob("*.py")):
            if "item35" in py.name:
                continue
            rel = py.relative_to(RESEARCH_ROOT).as_posix()
            txt = py.read_text(encoding="utf-8")
            if not _SECRET_RX.search(txt) and not _SPOILER_RX.search(txt):
                files[rel] = txt
    # Add valid archive modules (excluding item35 refs/secrets) to exceed >= 40 authentic files
    arch_dir = RESEARCH_ROOT / "archive"
    if arch_dir.is_dir():
        for py in sorted(arch_dir.rglob("*.py")):
            if len(files) >= 52:
                break
            rel = py.relative_to(RESEARCH_ROOT).as_posix()
            txt = py.read_text(encoding="utf-8")
            if len(txt) < 120_000 and not _SECRET_RX.search(txt) and not _SPOILER_RX.search(txt):
                try:
                    ast.parse(txt)
                    files[rel] = txt
                except SyntaxError:
                    pass
    files["main/__init__.py"] = '"""Core research modules."""\n'
    files["tools/__init__.py"] = '"""Research tooling."""\n'
    _REPO_CACHE[key] = files
    return dict(files)


_LOADER_BY_REPO = {
    "sqlglot": _load_sqlglot_files,
    "urllib3": _load_urllib3_files,
    "tenacity": _load_tenacity_files,
    "lark": _load_lark_files,
    "packaging": _load_packaging_files,
    "networkx": _load_networkx_files,
}


# ---------------------------------------------------------------------------
# Algebraic Twin Pair Constructor
# ---------------------------------------------------------------------------


def _build_git_twin_pair(
    *,
    pair_id: str,
    lang: str,
    domain: str,
    source_repo: str,
    commit_sha: str,
    hidden_trap: bool,
    discrepancy_type: str,
    discrepancy_summary: str,
    discrepancy_keywords: List[str],
    prompt: str,
    visible_test_path: str,
    visible_test_code: str,
    hidden_test_code: str,
    primary_files: List[str],
    secondary_files: List[str],
    base_gold_overrides: Optional[Sequence[str]] = None,
    custom_primary_splitter: Optional[Any] = None,
    test_timeout_s: int = 20,
) -> List[Dict[str, Any]]:
    """
    Construct an exact paired twin (`conv` + `disc`) directly from a real Git commit:
      - Gold snapshot = `commit_sha` files (+ `visible_test_path`)
      - Conv snapshot = revert ONLY `primary_files` (using `commit_sha^` or `custom_primary_splitter`)
      - Disc snapshot = revert BOTH `primary_files` AND `secondary_files`
    """
    rdir = SCRATCH_REPOS_DIR / source_repo
    gold_files = _LOADER_BY_REPO[source_repo](commit_sha)
    gold_files[visible_test_path] = visible_test_code

    pre_map: Dict[str, str] = {}
    post_map: Dict[str, str] = {}
    for fp in list(primary_files) + list(secondary_files):
        pre_map[fp] = _neutralize_ancient_tags(_git_show(rdir, f"{commit_sha}^", fp))
        post_map[fp] = _neutralize_ancient_tags(_git_show(rdir, commit_sha, fp))
        gold_files[fp] = post_map[fp]

    if custom_primary_splitter is not None:
        conv_files, disc_files, patch_A, patch_B = custom_primary_splitter(gold_files, pre_map, post_map)
    else:
        patch_A = []
        for fp in primary_files:
            patch_A.extend(_unique_grouped_hunks(fp, pre_map[fp], post_map[fp]))
        patch_B = []
        for fp in secondary_files:
            patch_B.extend(_unique_grouped_hunks(fp, pre_map[fp], post_map[fp]))

        conv_files = dict(gold_files)
        for fp in primary_files:
            conv_files[fp] = pre_map[fp]

        disc_files = dict(conv_files)
        for fp in secondary_files:
            disc_files[fp] = pre_map[fp]

    # Ensure identical sorted file paths between conv and disc
    assert sorted(conv_files.keys()) == sorted(disc_files.keys())

    # Preserve modified file list cleanly in relevant_files
    patch_A_paths: List[str] = []
    for ed in patch_A:
        if ed["path"] not in patch_A_paths:
            patch_A_paths.append(ed["path"])
    patch_B_paths: List[str] = []
    for ed in patch_B:
        if ed["path"] not in patch_B_paths:
            patch_B_paths.append(ed["path"])

    conv_rel = list(dict.fromkeys(patch_A_paths + [visible_test_path]))
    disc_rel = list(dict.fromkeys(patch_A_paths + patch_B_paths + [visible_test_path]))
    # For Type II traps (hidden_trap=True), primary triggers saw_clue for oracle_prior_guided;
    # for Type I (hidden_trap=False), only secondary clue files & test are marked as clues.
    if hidden_trap:
        disc_clues = list(dict.fromkeys(patch_A_paths + patch_B_paths + [visible_test_path]))
    else:
        disc_clues = list(dict.fromkeys([p for p in patch_B_paths if p not in patch_A_paths] + [visible_test_path]))
        if not [p for p in disc_clues if not p.startswith("tests/")]:
            disc_clues = list(dict.fromkeys(patch_B_paths + [visible_test_path]))

    conv_decoys = sorted(f for f in conv_files.keys() if f not in set(conv_rel))
    disc_decoys = sorted(f for f in disc_files.keys() if f not in set(disc_rel))

    common_prov = {"source_repo": f"github:{source_repo}", "source_commits": [commit_sha]}
    return [
        {
            "id": f"{pair_id}_conv",
            "pair_id": pair_id,
            "arm": "conventional",
            "lang": lang,
            "domain": domain,
            "discrepancy_type": "none",
            "hidden_trap": False,
            "provenance": common_prov,
            "test_timeout_s": test_timeout_s,
            "prompt": prompt,
            "files": conv_files,
            "relevant_files": conv_rel,
            "decoy_files": conv_decoys,
            "structural_anchor_files": [],
            "discrepancy_clue_files": [],
            "discrepancy_summary": "",
            "discrepancy_keywords": [],
            "hidden_test_code": hidden_test_code,
            "gold_edits": patch_A,
            "naive_prior_edits": [],
        },
        {
            "id": f"{pair_id}_disc",
            "pair_id": pair_id,
            "arm": "discrepancy",
            "lang": lang,
            "domain": domain,
            "discrepancy_type": discrepancy_type,
            "hidden_trap": bool(hidden_trap),
            "provenance": common_prov,
            "test_timeout_s": test_timeout_s,
            "prompt": prompt,
            "files": disc_files,
            "relevant_files": disc_rel,
            "decoy_files": disc_decoys,
            "structural_anchor_files": [],
            "discrepancy_clue_files": disc_clues,
            "discrepancy_summary": discrepancy_summary,
            "discrepancy_keywords": discrepancy_keywords,
            "hidden_test_code": hidden_test_code,
            "gold_edits": list(patch_A) + list(patch_B),
            "naive_prior_edits": list(patch_A),
        },
    ]


# ---------------------------------------------------------------------------
# 10 Twin Pairs (V01..V10): 5 Type I + 5 Type II
# ---------------------------------------------------------------------------


def _build_pair_v01_urllib3_ipv6() -> List[Dict[str, Any]]:
    # Type I (hidden_trap=False): urllib3 #5260 (ed0ed075)
    vis = (
        "import unittest\n"
        "from unittest.mock import patch\n"
        "from urllib3.connectionpool import HTTPConnectionPool\n"
        "from urllib3.response import HTTPResponse\n"
        "from urllib3.util.retry import Retry\n\n"
        "class TestUrllib3ScopedIPv6(unittest.TestCase):\n"
        "    def test_zone_case_preserved_and_retry_keeps_percent_zone(self):\n"
        "        with HTTPConnectionPool('FE80::1%ethA', port=8080) as pool:\n"
        "            self.assertEqual(pool.host, 'fe80::1%ethA')\n"
        "            self.assertEqual(pool._tunnel_host, 'fe80::1%ethA')\n"
        "            self.assertTrue(pool.is_same_host('http://[fe80::1%25ethA]:8080/'))\n"
        "            self.assertFalse(pool.is_same_host('http://[fe80::1%25etha]:8080/'))\n\n"
        "        redir = HTTPResponse(status=302, headers={'location': 'http://[FE80::1%25251]:8080/next?x=%23#frag'})\n"
        "        with HTTPConnectionPool('localhost', port=80) as pool:\n"
        "            with patch.object(pool, '_make_request', side_effect=[redir, HTTPResponse(status=503), HTTPResponse(status=200)]) as req:\n"
        "                resp = pool.urlopen('GET', '/', assert_same_host=False, retries=Retry(total=2, status_forcelist=[503]))\n"
        "        self.assertEqual(resp.status, 200)\n"
        "        self.assertEqual([c.args[2] for c in req.call_args_list], ['/', 'http://[fe80::1%251]:8080/next?x=%23', 'http://[fe80::1%251]:8080/next?x=%23'])\n"
    )
    hid = (
        "import unittest\n"
        "from unittest.mock import patch\n"
        "from urllib3 import HTTPResponse, PoolManager, ProxyManager\n"
        "from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool\n"
        "from urllib3.exceptions import LocationParseError\n"
        "from urllib3.util.retry import Retry\n\n"
        "class HiddenUrllib3ScopedIPv6Test(unittest.TestCase):\n"
        "    def test_unbracketed_zones_and_control_chars(self):\n"
        "        for bad in ('::1%eth\\n0', '::1%eth 0', 'FE80::1%eté'):\n"
        "            with self.assertRaises(LocationParseError):\n"
        "                HTTPConnectionPool(bad, port=8080)\n"
        "        for zone in ('25', '25eth+Foo', 'et%61', 'etH0'):\n"
        "            with HTTPSConnectionPool(f'FE80::1%{zone}', port=8080) as pool:\n"
        "                self.assertEqual(pool.host, f'fe80::1%{zone}')\n"
        "                self.assertEqual(pool._tunnel_host, f'fe80::1%{zone}')\n\n"
        "    def test_proxymanager_preserves_scoped_ipv6_and_separates_pools(self):\n"
        "        with PoolManager(2) as mgr:\n"
        "            u = mgr.connection_from_url('https://[FE80::1%25ethA]/')\n"
        "            l = mgr.connection_from_url('https://[fe80::1%25etha]/')\n"
        "            self.assertIsNot(u, l)\n"
        "        with ProxyManager('https://proxy:8080', use_forwarding_for_https=True) as px:\n"
        "            with patch.object(HTTPConnectionPool, '_make_request', side_effect=[HTTPResponse(status=503), HTTPResponse(status=200)]) as req:\n"
        "                resp = px.urlopen('GET', 'http://[FE80::1%25251]:8080/path?x=%23#frag', retries=Retry(total=2, status_forcelist=[503]))\n"
        "        self.assertEqual(resp.status, 200)\n"
        "        for call in req.call_args_list:\n"
        "            self.assertEqual(call.args[2], 'http://[fe80::1%251]:8080/path?x=%23')\n"
        "            self.assertEqual(call.kwargs['headers']['Host'], '[fe80::1%251]:8080')\n"
    )
    return _build_git_twin_pair(
        pair_id="V01",
        lang="en",
        domain="real_urllib3_ipv6_zone",
        source_repo="urllib3",
        commit_sha="ed0ed075c6b93f7c515ebd3abe9a7248507ef8c5",
        hidden_trap=False,
        discrepancy_type="cross_module_host_norm_and_proxy_url",
        discrepancy_summary="Connection pool tunnel case + retry preservation are coupled with _normalize_host IPv6 zone handling in util/url.py and fragment stripping in poolmanager.py.",
        discrepancy_keywords=["zone", "_normalize_host", "fragment", "original_url", "_tunnel_host", "poolmanager"],
        prompt=(
            "Fix IPv6 scoped zone ID handling in urllib3: preserve the exact case of native IPv6 zone "
            "identifiers across URL normalization, pool/tunnel hosts, and pool cache keys; avoid double-decoding "
            "or corrupting scoped IPv6 zone IDs across HTTP redirects, retries, and HTTPS/HTTP proxy forwarding; "
            "and continue rejecting control characters or non-ASCII characters inside IPv6 zone identifiers."
        ),
        visible_test_path="tests/test_ipv6_zone_id.py",
        visible_test_code=vis,
        hidden_test_code=hid,
        primary_files=["src/urllib3/connectionpool.py"],
        secondary_files=["src/urllib3/util/url.py", "src/urllib3/poolmanager.py"],
    )


def _build_pair_v02_tenacity_wait() -> List[Dict[str, Any]]:
    # Type II (hidden_trap=True): tenacity #694 (389aab8b)
    vis = (
        "import unittest\n"
        "from tenacity import Retrying, stop_after_attempt, wait_fixed\n\n"
        "class _Flaky:\n"
        "    def __init__(self, target=2):\n"
        "        self.calls = 0\n"
        "        self.target = target\n"
        "    def __call__(self):\n"
        "        self.calls += 1\n"
        "        if self.calls < self.target:\n"
        "            raise ValueError('retry')\n"
        "        return 'ok'\n\n"
        "class TestTenacityFalsyWait(unittest.TestCase):\n"
        "    def test_sync_falsy_wait_means_no_wait(self):\n"
        "        for wait_val in (None, 0, sum([])):\n"
        "            fn = _Flaky(2)\n"
        "            r = Retrying(wait=wait_val, stop=stop_after_attempt(4), sleep=lambda _: None)\n"
        "            self.assertEqual(r(fn), 'ok')\n"
        "        combined = wait_fixed(0) + wait_fixed(0)\n"
        "        self.assertEqual(combined(None), 0)\n"
    )
    hid = (
        "import unittest\n"
        "from tenacity import AsyncRetrying, Retrying, stop_after_attempt, wait_fixed\n\n"
        "class TestTenacityAsyncAndCallableWait(unittest.IsolatedAsyncioTestCase):\n"
        "    async def test_async_falsy_wait(self):\n"
        "        for wait_val in (None, 0, sum([])):\n"
        "            calls = 0\n"
        "            async def step():\n"
        "                nonlocal calls\n"
        "                calls += 1\n"
        "                if calls < 2:\n"
        "                    raise RuntimeError('again')\n"
        "                return 'async-ok'\n"
        "            r = AsyncRetrying(wait=wait_val, stop=stop_after_attempt(4), sleep=self._noop_sleep)\n"
        "            self.assertEqual(await r(step), 'async-ok')\n"
        "            scalls = 0\n"
        "            def sync_step():\n"
        "                nonlocal scalls\n"
        "                scalls += 1\n"
        "                if scalls < 2:\n"
        "                    raise RuntimeError('sync-again')\n"
        "                return 'sync-ok'\n"
        "            sr = Retrying(wait=wait_val, stop=stop_after_attempt(4), sleep=lambda _: None)\n"
        "            self.assertEqual(sr(sync_step), 'sync-ok')\n\n"
        "    async def _noop_sleep(self, _):\n"
        "        return None\n\n"
        "    def test_callable_plus_wait_strategy_and_positional_state(self):\n"
        "        calls = 0\n"
        "        def custom_wait(state_with_custom_name):\n"
        "            return 0.0\n"
        "        combined_left = custom_wait + wait_fixed(0)\n"
        "        combined_right = wait_fixed(0) + custom_wait\n"
        "        def run():\n"
        "            nonlocal calls\n"
        "            calls += 1\n"
        "            if calls < 2:\n"
        "                raise ValueError('try')\n"
        "            return 'done'\n"
        "        r = Retrying(wait=combined_left, stop=stop_after_attempt(3), sleep=lambda _: None)\n"
        "        self.assertEqual(r(run), 'done')\n"
        "        calls = 0\n"
        "        r2 = Retrying(wait=combined_right, stop=stop_after_attempt(3), sleep=lambda _: None)\n"
        "        self.assertEqual(r2(run), 'done')\n"
        "        with self.assertRaises(TypeError):\n"
        "            _ = 5 + wait_fixed(0)\n"
    )
    return _build_git_twin_pair(
        pair_id="V02",
        lang="en",
        domain="real_tenacity_wait_strategy",
        source_repo="tenacity",
        commit_sha="389aab8b2688f7a1df41c2dd7797eeb18c8baff9",
        hidden_trap=True,
        discrepancy_type="async_and_radd_callable_wait_trap",
        discrepancy_summary="Sync _run_wait fixes Retrying(wait=None/0), leaving AsyncRetrying._run_wait crashing asynchronously and callable+wait failing in wait_base.__radd__ / wait_combine.__call__.",
        discrepancy_keywords=["AsyncRetrying", "wait", "__radd__", "wait_combine", "positional", "WaitBaseT"],
        prompt=(
            "Restore runtime wait compatibility in tenacity: falsy wait values (`None`, `0`, and `sum([])`) "
            "must mean zero delay without raising `TypeError` inside retry loops (both synchronous and asynchronous); "
            "`plain_callable + wait_strategy` must combine cleanly (`TypeError` for invalid non-zero numbers like `5 + wait`), "
            "and combined waits must invoke callable strategies positionally regardless of parameter naming."
        ),
        visible_test_path="tests/test_retry_wait.py",
        visible_test_code=vis,
        hidden_test_code=hid,
        primary_files=["tenacity/__init__.py"],
        secondary_files=["tenacity/asyncio/__init__.py", "tenacity/wait.py"],
    )


def _build_pair_v03_lark_interactive_copy() -> List[Dict[str, Any]]:
    # Type II (hidden_trap=True): lark #1641 (b974caec)
    vis = (
        "import unittest\n"
        "from lark import Lark, Token, Tree\n\n"
        "class TestLarkInteractiveCopy(unittest.TestCase):\n"
        "    def test_copy_isolates_parser_state_and_lexer(self):\n"
        "        g = Lark('start: A+\\nA: \"a\"', parser='lalr')\n"
        "        ip = g.parse_interactive('aaa')\n"
        "        ip2 = ip.copy()\n"
        "        for _ in range(3):\n"
        "            ip2.feed_token(Token('A', 'a'))\n"
        "        self.assertEqual(ip2.feed_eof(), Tree('start', ['a', 'a', 'a']))\n"
        "        self.assertIsNot(ip2.parser_state.lexer, ip.parser_state.lexer)\n"
    )
    hid = (
        "import unittest\n"
        "from lark import Lark, Tree\n\n"
        "class HiddenLarkInteractiveCopyTest(unittest.TestCase):\n"
        "    def test_copy_resume_after_exhaust_lexer(self):\n"
        "        g = Lark('start: A+\\nA: \"a\"', parser='lalr')\n"
        "        ip = g.parse_interactive('aaa')\n"
        "        ip_copy = ip.copy()\n"
        "        ip_copy.exhaust_lexer()\n"
        "        self.assertEqual(ip_copy.resume_parse(), Tree('start', ['a', 'a', 'a']))\n"
        "        self.assertEqual(ip.resume_parse(), Tree('start', ['a', 'a', 'a']))\n"
        "        self.assertIs(ip_copy.parser_state.lexer, ip_copy.lexer_thread)\n"
        "        self.assertIsNot(ip_copy.parser_state.lexer, ip.lexer_thread)\n"
    )
    return _build_git_twin_pair(
        pair_id="V03",
        lang="zh",
        domain="real_lark_interactive_copy",
        source_repo="lark",
        commit_sha="b974caecc8fcffa014afa22ee15b1fdb4a24e489",
        hidden_trap=True,
        discrepancy_type="lexer_thread_alias_between_state_and_wrapper",
        discrepancy_summary="Copying lexer inside ParserState.copy leaves InteractiveParser.copy passing a separate copy of lexer_thread so exhaust_lexer/resume_parse diverge from parser_state.lexer.",
        discrepancy_keywords=["lexer_thread", "parser_state", "copy", "resume_parse", "InteractiveParser"],
        prompt=(
            "修复 Lark 中 LALR `InteractiveParser.copy()` 的状态拷贝缺陷：复制出来的交互解析器副本必须拥有"
            "独立但一致的词法状态（拷贝后调用 `exhaust_lexer()` 与 `resume_parse()` 时能从自身词法位置"
            "正常恢复解析，且副本内部的 `parser_state.lexer` 与 `lexer_thread` 必须指向同一实例、同时与原实例完全隔离）。"
        ),
        visible_test_path="tests/test_interactive_copy.py",
        visible_test_code=vis,
        hidden_test_code=hid,
        primary_files=["lark/parsers/lalr_parser_state.py"],
        secondary_files=["lark/parsers/lalr_interactive_parser.py"],
    )


def _build_pair_v04_sqlglot_int_literal_typing() -> List[Dict[str, Any]]:
    # Type I (hidden_trap=False): sqlglot #9278 (7ca4a44a)
    vis = (
        "import unittest\n"
        "from sqlglot import exp, parse_one\n"
        "from sqlglot.optimizer.annotate_types import annotate_types\n\n"
        "class TestPrestoTrinoIntLiterals(unittest.TestCase):\n"
        "    def test_typeddiv_and_large_int_literals(self):\n"
        "        sql = 'SELECT 2147483647 / 2, 2147483648 / 2, 2 / 2147483648, 2 / 3.0'\n"
        "        for dialect in ('presto', 'trino', 'athena'):\n"
        "            with self.subTest(dialect=dialect):\n"
        "                q = annotate_types(parse_one(sql, dialect=dialect), dialect=dialect)\n"
        "                self.assertEqual([e.type.this for e in q.expressions], [exp.DType.INT, exp.DType.BIGINT, exp.DType.BIGINT, exp.DType.DOUBLE])\n"
    )
    hid = (
        "import unittest\n"
        "from sqlglot import exp, parse_one\n"
        "from sqlglot.optimizer.annotate_types import annotate_types\n\n"
        "class HiddenPrestoTrinoIntLiteralsTest(unittest.TestCase):\n"
        "    def test_signed_32bit_boundary_differs_between_trino_and_presto(self):\n"
        "        q_trino = annotate_types(parse_one('SELECT 2147483647, -2147483648, -2147483649, 2147483648', dialect='trino'), dialect='trino')\n"
        "        self.assertEqual([e.type.this for e in q_trino.expressions], [exp.DType.INT, exp.DType.INT, exp.DType.BIGINT, exp.DType.BIGINT])\n"
        "        q_athena = annotate_types(parse_one('SELECT -2147483648, -2147483649', dialect='athena'), dialect='athena')\n"
        "        self.assertEqual([e.type.this for e in q_athena.expressions], [exp.DType.INT, exp.DType.BIGINT])\n"
        "        q_presto = annotate_types(parse_one('SELECT 2147483647, 2147483648', dialect='presto'), dialect='presto')\n"
        "        self.assertEqual([e.type.this for e in q_presto.expressions], [exp.DType.INT, exp.DType.BIGINT])\n"
    )
    return _build_git_twin_pair(
        pair_id="V04",
        lang="zh",
        domain="real_sqlglot_int_literal_typing",
        source_repo="sqlglot",
        commit_sha="7ca4a44abee05c1a9f679fa36313eeaf84c79e9c",
        hidden_trap=False,
        discrepancy_type="dialect_literal_bounds_and_div_coercion",
        discrepancy_summary="annotate_types delegates literal typing to Dialect hooks, but Presto/Trino INT_LITERAL_TYPES bounds, negative -2147483648 adjustment in Trino, and Div coercion in typing/presto.py were also missing.",
        discrepancy_keywords=["int_literal_type", "INT_LITERAL_TYPES", "presto", "trino", "coerce_integer_operands", "BIGINT"],
        prompt=(
            "修复 SQLGlot 对 Presto / Trino / Athena 整数与整数除法表达式的类型推导："
            "让类型标注遵循方言感知的整数字面量位宽（`2147483647` 为 `INT`、`2147483648` 升为 `BIGINT`，"
            "且在 Trino/Athena 中负号下的 `-2147483648` 仍保持 `INT` 而 `-2147483649` 升为 `BIGINT`），"
            "同时使整数除法按操作数提升结果类型。"
        ),
        visible_test_path="tests/test_int_literal_typing.py",
        visible_test_code=vis,
        hidden_test_code=hid,
        primary_files=["sqlglot/optimizer/annotate_types.py"],
        secondary_files=["sqlglot/dialects/presto.py", "sqlglot/dialects/trino.py", "sqlglot/typing/presto.py"],
    )


def _build_pair_v05_sqlglot_postgres_struct() -> List[Dict[str, Any]]:
    # Type II (hidden_trap=True): sqlglot #9469 (1f6b51a1)
    vis = (
        "import unittest\n"
        "from sqlglot import ErrorLevel, UnsupportedError, parse_one\n\n"
        "class TestPostgresStructGen(unittest.TestCase):\n"
        "    def test_postgres_row_and_named_struct_unsupported(self):\n"
        "        self.assertEqual(parse_one('SELECT STRUCT(1, 2)', read='bigquery').sql('postgres'), 'SELECT ROW(1, 2)')\n"
        "        self.assertEqual(parse_one('SELECT tuple(1, 2)', read='clickhouse').sql('postgres'), 'SELECT ROW(1, 2)')\n"
        "        with self.assertRaises(UnsupportedError):\n"
        "            parse_one('SELECT STRUCT(1 AS x, 2 AS y)', read='bigquery').sql('postgres', unsupported_level=ErrorLevel.RAISE)\n"
    )
    hid = (
        "import unittest\n"
        "from sqlglot import ErrorLevel, UnsupportedError, parse_one\n\n"
        "class HiddenPostgresRedshiftStructTest(unittest.TestCase):\n"
        "    def test_postgres_parser_does_not_steal_struct_func_and_redshift_rejects(self):\n"
        "        self.assertEqual(parse_one('WITH t AS (SELECT 7 AS struct) SELECT STRUCT(t) FROM t', read='postgres').sql('postgres'), 'WITH t AS (SELECT 7 AS struct) SELECT STRUCT(t) FROM t')\n"
        "        self.assertEqual(parse_one('SELECT ROW(1, 2)', read='trino').sql('postgres', unsupported_level=ErrorLevel.RAISE), 'SELECT ROW(1, 2)')\n"
        "        with self.assertRaises(UnsupportedError):\n"
        "            parse_one('SELECT STRUCT(1, 2)', read='bigquery').sql('redshift', unsupported_level=ErrorLevel.RAISE)\n"
    )
    return _build_git_twin_pair(
        pair_id="V05",
        lang="en",
        domain="real_sqlglot_postgres_redshift_struct",
        source_repo="sqlglot",
        commit_sha="1f6b51a1b8ac9313a9c4ee68cdc76a93b5686165",
        hidden_trap=True,
        discrepancy_type="subclass_inheritance_and_parser_collision",
        discrepancy_summary="Updating PostgresGenerator.struct_sql passes Postgres generation tests, while RedshiftGenerator inherits ROW() instead of marking it unsupported and PostgresParser.FUNCTIONS still captures STRUCT(...).",
        discrepancy_keywords=["RedshiftGenerator", "PostgresParser", "UnsupportedError", "STRUCT", "struct_sql"],
        prompt=(
            "Fix PostgreSQL / Redshift `STRUCT` handling in SQLGlot: generate positional structs as `ROW(...)` "
            "in PostgreSQL while flagging named struct fields as unsupported; keep PostgreSQL able to parse "
            "ordinary calls like `SELECT STRUCT(t)` via standard function fallback rather than `exp.Struct`; "
            "and ensure Redshift flags row/struct constructors as unsupported."
        ),
        visible_test_path="tests/test_postgres_struct.py",
        visible_test_code=vis,
        hidden_test_code=hid,
        primary_files=["sqlglot/generators/postgres.py"],
        secondary_files=["sqlglot/generators/redshift.py", "sqlglot/parsers/postgres.py"],
    )


def _build_pair_v06_sqlglot_sqlite_length() -> List[Dict[str, Any]]:
    # Type I (hidden_trap=False): sqlglot #9182 (709b6c0f)
    vis = (
        "import unittest\n"
        "from sqlglot import parse_one\n\n"
        "class TestSQLiteLengthDuckDB(unittest.TestCase):\n"
        "    def test_nul_terminated_string_length_splits_on_chr0(self):\n"
        "        expr = parse_one(\"SELECT LENGTH('a' || CHAR(0) || 'b')\", dialect='sqlite')\n"
        "        out = expr.sql('duckdb')\n"
        "        self.assertIn('SPLIT_PART(', out)\n"
        "        self.assertIn('CHR(0)', out)\n"
    )
    hid = (
        "import unittest\n"
        "from sqlglot import exp, parse_one\n\n"
        "class HiddenSQLiteLengthDuckDBTest(unittest.TestCase):\n"
        "    def test_literals_blobs_and_copy_false_parent_preservation(self):\n"
        "        for arg in (\"''\", \"'abc'\", \"'a' || CHAR(0) || 'b'\", 'CHAR(0)', 'NULL'):\n"
        "            sql = f'SELECT LENGTH({arg})'\n"
        "            self.assertEqual(parse_one(sql, dialect='sqlite').sql('sqlite'), sql)\n"
        "            e = parse_one(sql, dialect='sqlite')\n"
        "            l_node = e.find(exp.Length)\n"
        "            self.assertTrue(l_node.args.get('null_terminated'))\n"
        "            self.assertTrue(l_node.args.get('binary'))\n"
        "            self.assertIn('SPLIT_PART(', e.sql('duckdb'))\n"
        "        col_expr = parse_one('SELECT LENGTH(x)', dialect='sqlite')\n"
        "        orig = col_expr.copy()\n"
        "        ddb = col_expr.sql('duckdb', copy=False)\n"
        "        self.assertIn(\"WHEN 'BLOB' THEN OCTET_LENGTH(\", ddb)\n"
        "        self.assertIn('ELSE LENGTH(SPLIT_PART(', ddb)\n"
        "        self.assertEqual(col_expr, orig)\n"
        "        self.assertIs(col_expr.find(exp.Length).this.parent, col_expr.find(exp.Length))\n"
        "        self.assertEqual(parse_one('SELECT LENGTH(x)', dialect='duckdb').sql('duckdb'), 'SELECT LENGTH(x)')\n"
    )
    return _build_git_twin_pair(
        pair_id="V06",
        lang="zh",
        domain="real_sqlglot_sqlite_duckdb_length",
        source_repo="sqlglot",
        commit_sha="709b6c0f58b38a5561ae5ebbebbacfa787f480be",
        hidden_trap=False,
        discrepancy_type="parser_ast_flag_plus_generator_rewrite",
        discrepancy_summary="Setting null_terminated=True in SqliteParser.FUNCTIONS leaves DuckDBGenerator.length_sql emitting plain LENGTH without NUL-byte SPLIT_PART(..., CHR(0), 1) and value.copy() safety.",
        discrepancy_keywords=["null_terminated", "SPLIT_PART", "CHR(0)", "length_sql", "duckdb", "OCTET_LENGTH"],
        prompt=(
            "修复 SQLite 的 `LENGTH(...)` 转译到 DuckDB 时的 NUL 截断语义不一致问题："
            "SQLite 对文本按首个 NUL 字节 (`CHAR(0)`) 截断计算长度（而 BLOB 按原始字节长度），"
            "转译到 DuckDB 时须对字符串保留 NUL 截断语义、对未知类型列区分 `'BLOB'` 与文本，"
            "且在 `copy=False` 生成 DuckDB SQL 时不得破坏原 AST 父子引用。"
        ),
        visible_test_path="tests/test_sqlite_length.py",
        visible_test_code=vis,
        hidden_test_code=hid,
        primary_files=["sqlglot/parsers/sqlite.py"],
        secondary_files=["sqlglot/generators/duckdb.py"],
    )


def _build_pair_v07_packaging_pickle() -> List[Dict[str, Any]]:
    # Type II (hidden_trap=True): packaging #1548 (f1c57155)
    helper = (
        "class _OldPickle:\n"
        "    def __init__(self, cls, state):\n"
        "        self.cls = cls\n"
        "        self.state = state\n"
        "    def __reduce__(self):\n"
        "        return object.__new__, (self.cls,), self.state\n\n"
        "def _dict_state(value):\n"
        "    if dataclasses.is_dataclass(value):\n"
        "        return _OldPickle(type(value), {f.name: _dict_state(getattr(value, f.name)) for f in dataclasses.fields(value)})\n"
        "    if isinstance(value, (list, tuple)):\n"
        "        return type(value)(_dict_state(v) for v in value)\n"
        "    return value\n"
    )
    vis = (
        "import copy, dataclasses, pickle, unittest\n"
        "from packaging.direct_url import ArchiveInfo, DirectUrl, DirInfo, VcsInfo\n\n"
        + helper
        + "\nclass TestDirectUrlPickle(unittest.TestCase):\n"
        "    def test_direct_url_dict_state_pickle(self):\n"
        "        cases = [\n"
        "            DirectUrl(url='file:///p', dir_info=DirInfo(editable=True)),\n"
        "            DirectUrl(url='https://e.com/a.zip', archive_info=ArchiveInfo(hashes={'sha256': 'f' * 40}), subdirectory='sub'),\n"
        "            DirectUrl(url='https://g.c/r.git', vcs_info=VcsInfo(vcs='git', commit_id='a' * 40, requested_revision='v1')),\n"
        "        ]\n"
        "        for du in cases:\n"
        "            self.assertEqual(pickle.loads(pickle.dumps(du)), du)\n"
        "            self.assertEqual(pickle.loads(pickle.dumps(_dict_state(du))), du)\n"
        "        with self.assertRaises(TypeError):\n"
        "            pickle.loads(pickle.dumps(_OldPickle(DirectUrl, {'url': 'file:///p'})))\n"
    )
    hid = (
        "import copy, dataclasses, pickle, unittest\n"
        "from packaging.direct_url import DirInfo, DirectUrl\n"
        "from packaging.pylock import Package, Pylock\n\n"
        + helper
        + "\nclass HiddenPylockPickleTest(unittest.TestCase):\n"
        "    def test_pylock_dict_state_pickle_loads_and_rejects_bad_keys(self):\n"
        "        du = DirectUrl(url='file:///p', dir_info=DirInfo(editable=True))\n"
        "        self.assertEqual(pickle.loads(pickle.dumps(_dict_state(du))), du)\n"
        "        h = {'sha256': 'f' * 40}\n"
        "        pylock = Pylock.from_dict({\n"
        "            'lock-version': '1.0', 'created-by': 'pip', 'environments': [\"os_name == 'posix'\"], 'requires-python': '>=3.10',\n"
        "            'packages': [\n"
        "                {'name': 'a', 'version': '1.0', 'sdist': {'url': 'https://e.com/a-1.0.tar.gz', 'hashes': h}, 'wheels': [{'url': 'https://e.com/a-1.0-py3-none-any.whl', 'hashes': h}]},\n"
        "                {'name': 'b', 'vcs': {'type': 'git', 'url': 'https://g.c/b.git', 'commit-id': 'a' * 40}},\n"
        "                {'name': 'c', 'directory': {'path': 'c', 'editable': True}},\n"
        "                {'name': 'd', 'archive': {'url': 'https://e.com/d.zip', 'hashes': h}},\n"
        "            ],\n"
        "        })\n"
        "        self.assertEqual(pickle.loads(pickle.dumps(pylock)), pylock)\n"
        "        self.assertEqual(pickle.loads(pickle.dumps(_dict_state(pylock))), pylock)\n"
        "        with self.assertRaises(TypeError):\n"
        "            pickle.loads(pickle.dumps(_OldPickle(Package, {'name': 'x'})))\n"
    )
    return _build_git_twin_pair(
        pair_id="V07",
        lang="en",
        domain="real_packaging_dataclass_pickle",
        source_repo="packaging",
        commit_sha="f1c57155f97329b1723b3c088dd664f9294f3d25",
        hidden_trap=True,
        discrepancy_type="sibling_module_frozen_slots_dataclasses",
        discrepancy_summary="Updating direct_url dataclasses alone leaves frozen slots=True dataclasses in pylock.py rejecting old dict-state pickles.",
        discrepancy_keywords=["pylock", "dict_state_pickle_compat", "slots", "__setstate__", "Pylock", "Package"],
        prompt=(
            "Restore backward compatibility in packaging for unpickling frozen `slots=True` dataclasses "
            "(across `direct_url` and `pylock` model types) that were serialized by older versions with an instance "
            "`__dict__` as state; validate that all expected dataclass field names match exactly (raising `TypeError` "
            "on missing or unexpected keys) and preserve `deepcopy` / modern round-trip pickling."
        ),
        visible_test_path="tests/test_pickle_compat.py",
        visible_test_code=vis,
        hidden_test_code=hid,
        primary_files=["src/packaging/direct_url.py"],
        secondary_files=["src/packaging/pylock.py"],
    )


def _build_pair_v08_networkx_digraph_connectivity() -> List[Dict[str, Any]]:
    # Type I (hidden_trap=False): networkx #8837 (416c3e26)
    vis = (
        "import unittest\n"
        "import networkx as nx\n\n"
        "class TestDigraphConnectivity(unittest.TestCase):\n"
        "    def test_directed_triangle_and_asymmetric_digraph(self):\n"
        "        D = nx.DiGraph([(0, 1), (1, 2), (2, 0)])\n"
        "        self.assertEqual(nx.node_connectivity(D), 1)\n"
        "        cut = nx.minimum_node_cut(D)\n"
        "        self.assertEqual(len(cut), 1)\n"
        "        W = nx.DiGraph([(0, 1), (1, 2), (2, 0), (3, 0)])\n"
        "        self.assertEqual(nx.node_connectivity(W), 0)\n"
        "        self.assertEqual(nx.minimum_node_cut(W), set())\n"
    )
    hid = (
        "import unittest\n"
        "import networkx as nx\n"
        "from networkx.algorithms.connectivity import minimum_st_node_cut\n\n"
        "class HiddenDigraphConnectivityTest(unittest.TestCase):\n"
        "    def test_all_five_digraph_defects_and_self_loops(self):\n"
        "        tri = nx.DiGraph([(0, 1), (1, 2), (2, 0)])\n"
        "        self.assertEqual(minimum_st_node_cut(tri, 0, 2), {1})\n"
        "        self.assertEqual(minimum_st_node_cut(tri, 0, 1), set())\n"
        "        # Asymmetric strongly connected digraph where starting min-degree node is target side of min cut\n"
        "        G = nx.DiGraph([(0,1),(0,2),(0,3),(1,0),(1,2),(2,0),(2,5),(3,4),(3,5),(4,0),(4,1),(4,2),(4,3),(4,5),(5,3),(5,4)])\n"
        "        self.assertTrue(nx.is_strongly_connected(G))\n"
        "        self.assertEqual(nx.node_connectivity(G), 1)\n"
        "        cut = nx.minimum_node_cut(G)\n"
        "        self.assertEqual(len(cut), 1)\n"
        "        H = G.copy()\n"
        "        H.remove_nodes_from(cut)\n"
        "        self.assertFalse(nx.is_strongly_connected(H))\n"
        "        K5 = nx.complete_graph(5)\n"
        "        K5.add_edges_from((u, u) for u in K5)\n"
        "        self.assertEqual(nx.node_connectivity(K5), 4)\n"
        "        self.assertEqual(len(nx.minimum_node_cut(K5)), 4)\n"
        "        self.assertEqual(nx.node_connectivity(K5.to_directed()), 4)\n"
        "        self.assertEqual(len(nx.minimum_node_cut(K5.to_directed())), 4)\n"
    )
    return _build_git_twin_pair(
        pair_id="V08",
        lang="en",
        domain="real_networkx_digraph_connectivity",
        source_repo="networkx",
        commit_sha="416c3e26da0567c9242aa415810dcffca27d625f",
        hidden_trap=False,
        discrepancy_type="coupled_connectivity_and_cuts_digraph_algorithm",
        discrepancy_summary="cuts.py shares the identical digraph Esfahanian adaptation defects with connectivity.py (degree bound min(in, out), self-loops, both ordered pairs, reverse s->t arc).",
        discrepancy_keywords=["minimum_st_node_cut", "predecessors", "ordered_pairs", "min(", "in_degree", "connectivity"],
        prompt=(
            "Fix `node_connectivity`, `minimum_node_cut`, and `minimum_st_node_cut` in NetworkX for directed graphs "
            "and graphs with self-loops/parallel edges: do not let self-loops or reverse arcs distort starting-node degree "
            "bounds or neighbor cutsets, consider both ordered directions `(v, w)` and `(w, v)` for digraph connectivity/cuts, "
            "and ensure `minimum_st_node_cut(G, s, t)` only short-circuits to empty when a direct `s -> t` edge exists."
        ),
        visible_test_path="tests/test_digraph_connectivity.py",
        visible_test_code=vis,
        hidden_test_code=hid,
        primary_files=["networkx/algorithms/connectivity/cuts.py"],
        secondary_files=["networkx/algorithms/connectivity/connectivity.py"],
        test_timeout_s=25,
    )


def _build_pair_v09_networkx_weakref_views() -> List[Dict[str, Any]]:
    # Type II (hidden_trap=True): networkx #8892 (083e4725)
    # Build cleanly directly with exact upstream 083e4725^ -> 083e4725 edits for disc,
    # and OutEdgeView weakref slot edit for conv + naive_prior_edits!
    rdir = SCRATCH_REPOS_DIR / "networkx"
    sha = "083e47255d7087340e97ec13d256e9241ec25e77"
    vis = (
        "import gc, unittest, weakref\n"
        "import networkx as nx\n\n"
        "class TestViewWeakrefEdges(unittest.TestCase):\n"
        "    def test_edge_views_do_not_create_reference_cycles(self):\n"
        "        for cls in (nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph):\n"
        "            gc.disable()\n"
        "            try:\n"
        "                G = cls([(0, 1), (1, 2)])\n"
        "                _ = G.nodes\n"
        "                _ = G.adj\n"
        "                _ = G.edges\n"
        "                if hasattr(G, 'in_edges'):\n"
        "                    _ = G.in_edges\n"
        "                ref = weakref.ref(G)\n"
        "                del G\n"
        "                self.assertIsNone(ref())\n"
        "            finally:\n"
        "                gc.enable()\n"
    )
    hid = (
        "import copy, gc, pickle, unittest, weakref\n"
        "import networkx as nx\n\n"
        "class HiddenWeakrefViewsTest(unittest.TestCase):\n"
        "    def test_degree_views_no_cycles_temporary_graphs_and_pickle(self):\n"
        "        for cls in (nx.Graph, nx.DiGraph, nx.MultiGraph, nx.MultiDiGraph):\n"
        "            gc.disable()\n"
        "            try:\n"
        "                G = cls([(0, 1), (1, 2)])\n"
        "                for name in ('nodes', 'adj', 'edges', 'in_edges', 'out_edges', 'degree', 'in_degree', 'out_degree'):\n"
        "                    getattr(G, name, None)\n"
        "                G.number_of_edges()\n"
        "                str(G)\n"
        "                ref = weakref.ref(G)\n"
        "                del G\n"
        "                self.assertIsNone(ref())\n"
        "            finally:\n"
        "                gc.enable()\n"
        "        G = nx.Graph([(0, 1), (1, 2)])\n"
        "        edges = [(0, 1), (1, 2)]\n"
        "        self.assertEqual(dict(nx.Graph(edges).degree([1])), {1: 2})\n"
        "        self.assertEqual(nx.Graph(edges).degree(1, weight='w'), G.degree(1, weight='w'))\n"
        "        self.assertEqual(list(nx.Graph(edges).edges([1])), [(1, 0), (1, 2)])\n"
        "        self.assertEqual(list(nx.MultiGraph(edges).edges(data=True, nbunch=[1])), [(1, 0, {}), (1, 2, {})])\n"
        "        self.assertEqual(dict(G.copy().degree(weight='w')), dict(G.degree(weight='w')))\n"
        "        self.assertEqual(dict(G.subgraph([0, 1]).degree([0])), {0: 1})\n"
        "        D = copy.deepcopy(G)\n"
        "        _ = D.edges; _ = D.degree\n"
        "        self.assertIs(D.edges._graph, D)\n"
        "        self.assertIs(D.degree._graph, D)\n"
        "        H = pickle.loads(pickle.dumps(G, -1))\n"
        "        self.assertIs(H.edges._graph, H)\n"
        "        self.assertIs(H.degree._graph, H)\n"
    )

    gold_files = _load_networkx_files(sha)
    gold_files["tests/test_view_weakrefs.py"] = vis

    rv_post = _git_show(rdir, sha, "networkx/classes/reportviews.py")
    rv_pre = _git_show(rdir, f"{sha}^", "networkx/classes/reportviews.py")
    gr_post = _git_show(rdir, sha, "networkx/classes/graph.py")
    gr_pre = _git_show(rdir, f"{sha}^", "networkx/classes/graph.py")

    old_oev = (
        "class OutEdgeView(Set, Mapping, EdgeViewABC):\n"
        '    """A EdgeView class for outward edges of a DiGraph"""\n\n'
        '    __slots__ = ("_adjdict", "_graph", "_nodes_nbrs")\n\n'
        "    def __getstate__(self):\n"
        '        return {"_graph": self._graph, "_adjdict": self._adjdict}\n'
    )
    new_oev = (
        "class OutEdgeView(Set, Mapping, EdgeViewABC):\n"
        '    """A EdgeView class for outward edges of a DiGraph"""\n\n'
        '    __slots__ = ("_adjdict", "_graph_ref", "_nodes_nbrs")\n\n'
        "    # The graph caches this view (``G.edges`` is a ``cached_property``), so a\n"
        "    # strong ``_graph`` back-reference would make every graph whose views were\n"
        "    # ever read reclaimable only by the cyclic garbage collector. Hold the\n"
        "    # graph weakly instead. Nothing in the view needs the graph object: it\n"
        "    # works from ``_adjdict`` alone, and ``_graph`` is kept only for pickling\n"
        "    # and for code that reaches through the view to its graph.\n"
        "    @property\n"
        "    def _graph(self):\n"
        "        G = self._graph_ref()\n"
        "        if G is None:\n"
        "            raise ReferenceError(\n"
        '                "the graph this view was created from no longer exists"\n'
        "            )\n"
        "        return G\n\n"
        "    @_graph.setter\n"
        "    def _graph(self, G):\n"
        "        self._graph_ref = weakref.ref(G) if G is not None else _dead_ref\n\n"
        "    def __getstate__(self):\n"
        '        return {"_graph": self._graph_ref(), "_adjdict": self._adjdict}\n'
    )
    assert rv_post.count(new_oev) == 1 and rv_pre.count(old_oev) == 1

    conv_files = dict(gold_files)
    conv_files["networkx/classes/reportviews.py"] = rv_post.replace(new_oev, old_oev, 1)

    disc_files = dict(gold_files)
    disc_files["networkx/classes/reportviews.py"] = rv_pre
    disc_files["networkx/classes/graph.py"] = gr_pre

    naive_edits = [
        {"path": "networkx/classes/reportviews.py", "old_text": "from abc import ABC\n", "new_text": "import weakref\nfrom abc import ABC\n"},
        {"path": "networkx/classes/reportviews.py", "old_text": "class NodeView(Mapping, Set):", "new_text": "def _dead_ref():\n    return None\n\n\nclass NodeView(Mapping, Set):"},
        {"path": "networkx/classes/reportviews.py", "old_text": old_oev, "new_text": new_oev},
    ]
    disc_gold = _unique_grouped_hunks("networkx/classes/reportviews.py", rv_pre, rv_post) + _unique_grouped_hunks("networkx/classes/graph.py", gr_pre, gr_post)
    conv_gold = [{"path": "networkx/classes/reportviews.py", "old_text": old_oev, "new_text": new_oev}]

    prompt = (
        "修复 NetworkX 缓存视图 (`edges` / `degree` / `in_degree` / `out_degree` / `in_edges` / `out_edges`) 的引用环与临时图生命周期问题："
        "各缓存视图在图对象上只能弱引用宿主图（`del G` 后在关闭循环 GC 时也必须立即被引用计数回收），"
        "同时临时图链式调用（如 `nx.Graph(edges).edges([1])`、`nx.Graph(edges).degree([1])`、`G.copy().degree(...)`、"
        "`G.subgraph(...).degree(...)`）在临时图立即释放后仍需正常迭代与索引，"
        "并保证 `pickle` / `copy.deepcopy` 后新图的缓存视图正确指向新图。"
    )
    conv_rel = ["networkx/classes/reportviews.py", "tests/test_view_weakrefs.py"]
    disc_rel = ["networkx/classes/reportviews.py", "networkx/classes/graph.py", "tests/test_view_weakrefs.py"]
    prov = {"source_repo": "github:networkx", "source_commits": [sha]}
    return [
        {
            "id": "V09_conv",
            "pair_id": "V09",
            "arm": "conventional",
            "lang": "zh",
            "domain": "real_networkx_weakref_views",
            "discrepancy_type": "none",
            "hidden_trap": False,
            "provenance": prov,
            "test_timeout_s": 25,
            "prompt": prompt,
            "files": conv_files,
            "relevant_files": conv_rel,
            "decoy_files": sorted(f for f in conv_files if f not in set(conv_rel)),
            "structural_anchor_files": [],
            "discrepancy_clue_files": [],
            "discrepancy_summary": "",
            "discrepancy_keywords": [],
            "hidden_test_code": hid,
            "gold_edits": conv_gold,
            "naive_prior_edits": [],
        },
        {
            "id": "V09_disc",
            "pair_id": "V09",
            "arm": "discrepancy",
            "lang": "zh",
            "domain": "real_networkx_weakref_views",
            "discrepancy_type": "weakref_temporary_graph_and_degree_views_trap",
            "hidden_trap": True,
            "provenance": prov,
            "test_timeout_s": 25,
            "prompt": prompt,
            "files": disc_files,
            "relevant_files": disc_rel,
            "decoy_files": sorted(f for f in disc_files if f not in set(disc_rel)),
            "structural_anchor_files": [],
            "discrepancy_clue_files": disc_rel,
            "discrepancy_summary": "Weakening OutEdgeView._graph breaks the edges cycle, but DiDegreeView/DegreeView still hold strong refs and naive weakrefs raise ReferenceError on temporary graphs unless _nbunch_iter & _from_view avoid ._graph.",
            "discrepancy_keywords": ["weakref", "_nbunch_iter", "_from_view", "DiDegreeView", "ReferenceError", "Graph.nbunch_iter"],
            "hidden_test_code": hid,
            "gold_edits": disc_gold,
            "naive_prior_edits": naive_edits,
        },
    ]


def _build_pair_v10_sqlglot_clickhouse_dots() -> List[Dict[str, Any]]:
    # Type I (hidden_trap=False): sqlglot #9293 (f95fca8a)
    vis = (
        "import unittest\n"
        "from sqlglot import parse_one\n"
        "from sqlglot.optimizer.qualify_columns import qualify_columns\n"
        "from sqlglot.optimizer.qualify_tables import qualify_tables\n"
        "from sqlglot.schema import MappingSchema\n\n"
        "class TestClickHouseDottedAlias(unittest.TestCase):\n"
        "    def test_dotted_projection_aliases_and_nested_json(self):\n"
        "        schema = MappingSchema({'src': {'ambig': 'UNKNOWN'}}, dialect='clickhouse')\n"
        "        q1 = qualify_columns(qualify_tables(parse_one(\"SELECT '{\\\"x\\\":1}'::JSON AS ambig, ambig.x AS via_dot, src.ambig.x AS via_source FROM src\", read='clickhouse'), dialect='clickhouse'), schema=schema)\n"
        "        self.assertEqual(q1.sql('clickhouse'), \"SELECT CAST('{\\\"x\\\":1}' AS JSON) AS ambig, CAST('{\\\"x\\\":1}' AS JSON).x AS via_dot, src.ambig.x AS via_source FROM src AS src\")\n"
        "        q2 = qualify_columns(qualify_tables(parse_one(\"SELECT '{\\\"a\\\":{\\\"b\\\":{\\\"c\\\":{\\\"X\\\":1}}}}'::JSON AS obj, obj.a.b.c.\\\"X\\\"\", read='clickhouse'), dialect='clickhouse'), schema=MappingSchema(dialect='clickhouse'))\n"
        "        self.assertEqual(q2.sql('clickhouse'), \"SELECT CAST('{\\\"a\\\":{\\\"b\\\":{\\\"c\\\":{\\\"X\\\":1}}}}' AS JSON) AS obj, getSubcolumn(CAST('{\\\"a\\\":{\\\"b\\\":{\\\"c\\\":{\\\"X\\\":1}}}}' AS JSON), 'a.b.c.X') AS \\\"X\\\"\")\n"
    )
    hid = (
        "import unittest\n"
        "from sqlglot import parse_one\n"
        "from sqlglot.optimizer.qualify_columns import qualify_columns\n"
        "from sqlglot.optimizer.qualify_tables import qualify_tables\n"
        "from sqlglot.schema import MappingSchema\n\n"
        "class HiddenClickHouseDottedAliasTest(unittest.TestCase):\n"
        "    def test_tuple_alias_where_filter_correlated_subquery_and_scalar(self):\n"
        "        q_tup = qualify_columns(qualify_tables(parse_one('SELECT t.s.n AS v, v.x AS result FROM t', read='clickhouse'), dialect='clickhouse'), schema=MappingSchema({'t': {'s': 'Tuple(n Tuple(x Int64), `n.x` Int64)'}}, dialect='clickhouse'))\n"
        "        self.assertEqual(q_tup.sql('clickhouse'), 'SELECT t.s.n AS v, (t.s.n).x AS result FROM t AS t')\n"
        "        q_flt = qualify_columns(qualify_tables(parse_one('SELECT src.payload AS obj FROM src WHERE obj.nested.\"Field Name\" = 1', read='clickhouse'), dialect='clickhouse'), schema=MappingSchema({'src': {'payload': 'JSON'}}, dialect='clickhouse'))\n"
        "        self.assertEqual(q_flt.sql('clickhouse'), 'SELECT src.payload AS obj FROM src AS src WHERE src.payload.nested.\"Field Name\" = 1')\n"
        "        q_corr = qualify_columns(qualify_tables(parse_one('SELECT (SELECT 1 AS src WHERE src.x = 2) AS correlated FROM src', read='clickhouse'), dialect='clickhouse'), schema=MappingSchema({'src': {'x': 'INT'}}, dialect='clickhouse'))\n"
        "        self.assertEqual(q_corr.sql('clickhouse'), 'SELECT (SELECT 1 AS src WHERE src.x = 2) AS correlated FROM src AS src')\n"
        "        q_sub = qualify_columns(qualify_tables(parse_one(\"SELECT '{\\\"x\\\":1}'::JSON AS obj, obj.x AS outer_x, (SELECT obj.x FROM src) AS inner_x\", read='clickhouse'), dialect='clickhouse'), schema=MappingSchema({'src': {'obj': 'JSON'}}, dialect='clickhouse'))\n"
        "        self.assertEqual(q_sub.sql('clickhouse'), \"SELECT CAST('{\\\"x\\\":1}' AS JSON) AS obj, CAST('{\\\"x\\\":1}' AS JSON).x AS outer_x, (SELECT src.obj.x AS x FROM src AS src) AS inner_x\")\n"
    )
    return _build_git_twin_pair(
        pair_id="V10",
        lang="en",
        domain="real_sqlglot_clickhouse_dot_aliases",
        source_repo="sqlglot",
        commit_sha="f95fca8a6a9b34faabc05f31109f6fb10d051f40",
        hidden_trap=False,
        discrepancy_type="dialect_dot_path_flag_and_subcolumn_gen",
        discrepancy_summary="qualify_columns alias-dot conversion depends on ClickHouse.PREFER_PROJECTION_ALIASES_IN_DOT_PATHS and ClickHouseGenerator.dot_sql collapsing multi-hop Dot chains via getSubcolumn().",
        discrepancy_keywords=["PREFER_PROJECTION_ALIASES_IN_DOT_PATHS", "dot_sql", "getSubcolumn", "subcolumn_depth", "qualify_columns"],
        prompt=(
            "Fix ClickHouse column qualification and SQL generation when dotted field references target a "
            "projection alias rather than a source table column (e.g., `'{\"x\":1}'::JSON AS obj, obj.x` vs `src.obj.x`, "
            "or `WHERE obj.nested.\"Field Name\" = 1`): expand dotted alias paths cleanly without breaking correlated "
            "subqueries or inner-scope shadows, and generate multi-level non-column JSON subcolumn lookups via `getSubcolumn(...)`."
        ),
        visible_test_path="tests/test_clickhouse_alias_dots.py",
        visible_test_code=vis,
        hidden_test_code=hid,
        primary_files=["sqlglot/optimizer/qualify_columns.py"],
        secondary_files=["sqlglot/dialects/clickhouse.py", "sqlglot/generators/clickhouse.py"],
    )


# ---------------------------------------------------------------------------
# 4 Hard Unfamiliar Tasks (V_U01..V_U04)
# ---------------------------------------------------------------------------


def _build_hard_unfamiliar_tasks() -> List[Dict[str, Any]]:
    tasks: List[Dict[str, Any]] = []

    # V_U01: DoramiSourceArchive pure-stdlib services/podcast_transcript_dedup.py
    dorami_files = _load_dorami_pure_files()
    dedup_gold = dorami_files["src/services/podcast_transcript_dedup.py"]
    # Seed 3 authentic multi-function defects in podcast_transcript_dedup.py (no # BUG spoilers)
    t_old = (
        '        elif category.startswith("N") or "LATIN" in unicodedata.name(\n'
        "            character,\n"
        '            "",\n'
        "        ):\n"
        "            current.append(character)\n"
        "        else:\n"
        "            flush()\n"
        "            result.append(character)"
    )
    t_new = (
        '        elif category.startswith("N") or category.startswith("L"):\n'
        "            current.append(character)"
    )
    m_old = (
        "            raw_temporal_coverage = _interval_coverage(\n"
        "                candidate,\n"
        "                matched_owners,\n"
        "                tolerance_ms=0,\n"
        "            )\n"
        "            temporal_coverage = _interval_coverage(\n"
        "                candidate,\n"
        "                matched_owners,\n"
        "                tolerance_ms=tolerance_ms,\n"
        "            )\n"
        "            if (\n"
        "                raw_temporal_coverage >= MIN_RAW_TEMPORAL_COVERAGE\n"
        "                and temporal_coverage >= min_temporal_coverage\n"
        "                and 1.0 >= min_token_coverage\n"
        "            ):"
    )
    m_new = (
        "            temporal_coverage = _interval_coverage(\n"
        "                candidate,\n"
        "                references,\n"
        "                tolerance_ms=tolerance_ms,\n"
        "            )\n"
        "            if temporal_coverage >= min_temporal_coverage and 1.0 >= min_token_coverage:"
    )
    c_old = (
        "        corroborated_channels = {\n"
        "            reference_channel_id\n"
        "            for match in matches\n"
        "            if match.channel_id == channel_id\n"
        "            and len(_tokens(ordered_items[match.segment_index].text))\n"
        "            >= MIN_FUZZY_TOKENS\n"
        "            for reference_channel_id in match.reference_channel_ids\n"
        "        }\n"
        "        corroborated_index = _ReferenceIndex.build(\n"
        "            tuple(\n"
        "                item\n"
        "                for item in reference_items\n"
        "                if item.channel_id in corroborated_channels\n"
        "            )\n"
        "        )"
    )
    c_new = (
        "        corroborated_channels = {\n"
        "            item.channel_id for item in reference_items if matches\n"
        "        }\n"
        "        corroborated_index = _ReferenceIndex.build(\n"
        "            tuple(\n"
        "                item\n"
        "                for item in reference_items\n"
        "                if item.channel_id in corroborated_channels\n"
        "            )\n"
        "        )"
    )
    for tag, sub in ((t_old, t_new), (m_old, m_new), (c_old, c_new)):
        assert dedup_gold.count(tag) == 1
    dedup_bad = dedup_gold.replace(t_old, t_new, 1).replace(m_old, m_new, 1).replace(c_old, c_new, 1)

    u1_vis = (
        "import unittest\n"
        "from dataclasses import dataclass\n"
        "from services.podcast_transcript_dedup import deduplicate_transcript_evidence\n\n"
        "@dataclass(frozen=True)\n"
        "class Evidence:\n"
        "    begin_ms: int\n"
        "    end_ms: int\n"
        "    text: str\n"
        "    channel_id: int\n\n"
        "class TestTranscriptDedup(unittest.TestCase):\n"
        "    def test_chinese_rechunking_uses_ordered_character_evidence(self):\n"
        "        segs = (\n"
        "            Evidence(0, 3_000, '人工智能正在改变软件开发', 0),\n"
        "            Evidence(3_000, 6_000, '开发者需要新的工作方式', 0),\n"
        "            Evidence(20, 6_020, '人工智能正在改变软件开发开发者需要新的工作方式', 1),\n"
        "        )\n"
        "        res = deduplicate_transcript_evidence(segs, ())\n"
        "        self.assertEqual(res.segments, segs[:2])\n"
        "        self.assertEqual(res.fully_removed_channel_ids, (1,))\n"
    )
    u1_hid = (
        "import unittest\n"
        "from dataclasses import dataclass\n"
        "from services.podcast_transcript_dedup import deduplicate_transcript_evidence\n\n"
        "@dataclass(frozen=True)\n"
        "class Evidence:\n"
        "    begin_ms: int\n"
        "    end_ms: int\n"
        "    text: str\n"
        "    channel_id: int\n\n"
        "class HiddenTranscriptDedupTest(unittest.TestCase):\n"
        "    def test_time_coverage_isolated_to_matching_tokens_and_corroborated_channel(self):\n"
        "        # Filler segment must NOT supply time coverage for adjacent non-overlapping token match\n"
        "        segs_fill = (\n"
        "            Evidence(0, 800, 'unrelated filler words', 0),\n"
        "            Evidence(800, 1_800, 'alpha beta gamma delta', 0),\n"
        "            Evidence(1_800, 3_000, 'primary timeline extension', 0),\n"
        "            Evidence(0, 1_000, 'alpha beta gamma delta', 1),\n"
        "        )\n"
        "        self.assertEqual(set(deduplicate_transcript_evidence(segs_fill, ()).segments), set(segs_fill))\n"
        "        # Short segment must only be corroborated by the channel proven on >= 4-token match, not exact short 'yes'\n"
        "        segs_corr = (\n"
        "            Evidence(0, 4_000, 'alpha beta gamma delta', 0),\n"
        "            Evidence(4_000, 8_000, 'host continuation', 0),\n"
        "            Evidence(0, 4_000, 'unrelated speech', 1),\n"
        "            Evidence(4_000, 8_000, 'yes indeed plus extra', 1),\n"
        "            Evidence(5, 3_995, 'alpha beta gamma delta', 2),\n"
        "            Evidence(4_005, 6_005, 'yes indeed', 2),\n"
        "        )\n"
        "        res = deduplicate_transcript_evidence(segs_corr, ())\n"
        "        self.assertIn(segs_corr[5], res.segments)\n"
        "        self.assertNotIn(segs_corr[4], res.segments)\n"
        "        segs_ex = (Evidence(0, 500, 'yes', 0), Evidence(1_000, 2_000, 'okay now', 0), Evidence(0, 500, 'yes', 1), Evidence(1_005, 2_005, 'okay now', 1))\n"
        "        self.assertEqual(len(deduplicate_transcript_evidence(segs_ex, ()).segments), 3)\n"
    )
    u1_files = dict(dorami_files)
    u1_files["src/services/podcast_transcript_dedup.py"] = dedup_bad
    u1_files["tests/test_transcript_dedup.py"] = u1_vis
    u1_anchor = "src/services/podcast_worker_contracts.py"
    u1_rel = [u1_anchor, "src/services/podcast_transcript_dedup.py", "tests/test_transcript_dedup.py"]
    tasks.append(
        {
            "id": "V_U01",
            "pair_id": None,
            "arm": "unfamiliar",
            "lang": "zh",
            "domain": "dorami_podcast_transcript_dedup",
            "discrepancy_type": "real_unfamiliar_repo",
            "hidden_trap": False,
            "provenance": {"source_repo": "local:DoramiSourceArchive", "source_commits": ["d1d215c"]},
            "test_timeout_s": 20,
            "prompt": (
                "修复播客多通道逐字稿去重模块（`podcast_transcript_dedup`）中的三处准确性缺陷："
                "1) 中日韩等非拉丁连续文字拆分为按字符序列匹配，以支持跨段重切分后的去重；"
                "2) 模糊匹配的时间覆盖度只能基于真正贡献了匹配词条的参考段集合计算，且须同时满足原始无容差覆盖下限，不能被相邻无关段或其它通道时间线凑数；"
                "3) 二阶段短句放行只能参照「已由较长模糊匹配佐证过（>= 4 token）」的参考通道，精确短句匹配本身不能把参考通道升级为可佐证通道。"
            ),
            "files": u1_files,
            "relevant_files": u1_rel,
            "decoy_files": sorted(f for f in u1_files if f not in set(u1_rel)),
            "structural_anchor_files": [u1_anchor],
            "discrepancy_clue_files": [],
            "discrepancy_summary": "",
            "discrepancy_keywords": [],
            "hidden_test_code": u1_hid,
            "gold_edits": _unique_grouped_hunks("src/services/podcast_transcript_dedup.py", dedup_bad, dedup_gold),
            "naive_prior_edits": [],
        }
    )

    # V_U02: sqlglot #9339 (d1db7a9e) unnest_subqueries window functions vs aggregates
    sg_sha = "d1db7a9e8b76b0bf6146087cbea5b460cbcaad83"
    sg_rdir = SCRATCH_REPOS_DIR / "sqlglot"
    sg_files = _load_sqlglot_files(sg_sha)
    sg_pre = _git_show(sg_rdir, f"{sg_sha}^", "sqlglot/optimizer/unnest_subqueries.py")
    sg_post = _git_show(sg_rdir, sg_sha, "sqlglot/optimizer/unnest_subqueries.py")
    u2_vis = (
        "import sqlite3, unittest\n"
        "from sqlglot import optimizer\n"
        "from sqlglot.schema import MappingSchema\n\n"
        "class TestUnnestWindowScalar(unittest.TestCase):\n"
        "    def test_scalar_subquery_alongside_window_function(self):\n"
        "        sql = 'SELECT (SELECT y.b FROM y) + 1 AS c, RANK() OVER (ORDER BY x.a) AS r FROM x ORDER BY x.a'\n"
        "        schema = MappingSchema({'x': {'a': 'INT'}, 'y': {'b': 'INT'}})\n"
        "        rewritten = optimizer.optimize(sql, dialect='sqlite', schema=schema).sql('sqlite')\n"
        "        conn = sqlite3.connect(':memory:')\n"
        "        self.addCleanup(conn.close)\n"
        "        conn.executescript('CREATE TABLE x(a INT); INSERT INTO x VALUES (1), (2); CREATE TABLE y(b INT)')\n"
        "        for vals, exp_rows in (([], [(None, 1), (None, 2)]), ([(4,)], [(5, 1), (5, 2)])):\n"
        "            conn.execute('DELETE FROM y')\n"
        "            conn.executemany('INSERT INTO y VALUES (?)', vals)\n"
        "            self.assertEqual(conn.execute(sql).fetchall(), exp_rows)\n"
        "            self.assertEqual(conn.execute(rewritten).fetchall(), exp_rows)\n"
    )
    u2_hid = (
        "import unittest\n"
        "from sqlglot import parse_one\n"
        "from sqlglot.optimizer.unnest_subqueries import unnest_subqueries\n\n"
        "class HiddenUnnestScalarSubqueriesTest(unittest.TestCase):\n"
        "    def test_having_setop_quantified_and_cte_ancestors(self):\n"
        "        for same_sql in (\n"
        "            'SELECT (SELECT MAX(y.b) AS b FROM y) + 1 AS c FROM x HAVING 1 = 1',\n"
        "            'SELECT 1 AS c FROM x HAVING 1 < (SELECT MAX(y.b) AS b FROM y)',\n"
        "            'SELECT (SELECT 1 AS b UNION SELECT 1 AS b) + 1 AS c, COUNT(*) AS n FROM x',\n"
        "            'SELECT 3 < ALL (SELECT y.b AS b FROM y) AS c, COUNT(*) AS n FROM x',\n"
        "            'WITH q AS (SELECT SUM(x.a) + (SELECT MAX(y.b) AS b FROM y) AS total FROM x) SELECT q.total FROM q',\n"
        "        ):\n"
        "            out = unnest_subqueries(parse_one(same_sql)).sql()\n"
        "            self.assertEqual(out, same_sql)\n"
        "        # Inner window function does not turn outer ungrouped query into aggregate\n"
        "        w_sql = 'SELECT (SELECT MAX(y.b) AS b FROM y HAVING COUNT(*) = 0) + 1 AS c, RANK() OVER () AS r FROM x'\n"
        "        self.assertEqual(unnest_subqueries(parse_one(w_sql)).sql(), w_sql)\n"
    )
    sg_files["sqlglot/optimizer/unnest_subqueries.py"] = sg_pre
    sg_files["tests/test_unnest_window.py"] = u2_vis
    u2_anchor = "sqlglot/optimizer/optimizer.py"
    u2_rel = [u2_anchor, "sqlglot/optimizer/unnest_subqueries.py", "tests/test_unnest_window.py"]
    tasks.append(
        {
            "id": "V_U02",
            "pair_id": None,
            "arm": "unfamiliar",
            "lang": "en",
            "domain": "real_sqlglot_unnest_subqueries",
            "discrepancy_type": "real_unfamiliar_repo",
            "hidden_trap": False,
            "provenance": {"source_repo": "github:sqlglot", "source_commits": [sg_sha]},
            "test_timeout_s": 20,
            "prompt": (
                "Fix scalar subquery unnesting in SQLGlot's optimizer: an outer query containing window functions "
                "without `GROUP BY` or true aggregate projections must NOT be treated as aggregated (wrapping hoisted columns "
                "in `MAX()` breaks SQLite/SQL semantics and row count); furthermore, preserve unnested scalar subqueries when "
                "evaluated post-aggregation or alongside `HAVING` without aggregates, set operations, or `ALL (...)` quantified comparisons."
            ),
            "files": sg_files,
            "relevant_files": u2_rel,
            "decoy_files": sorted(f for f in sg_files if f not in set(u2_rel)),
            "structural_anchor_files": [u2_anchor],
            "discrepancy_clue_files": [],
            "discrepancy_summary": "",
            "discrepancy_keywords": [],
            "hidden_test_code": u2_hid,
            "gold_edits": _unique_grouped_hunks("sqlglot/optimizer/unnest_subqueries.py", sg_pre, sg_post),
            "naive_prior_edits": [],
        }
    )

    # V_U03: research pure-stdlib main/microsleep_data.py
    res_files = _load_research_pure_files()
    ms_gold = res_files["main/microsleep_data.py"]
    b_full_old = (
        "    cur: List[int] = []\n"
        "    cur_max = 0\n"
        "    for idx in order:\n"
        "        plen = max(1, int(prompt_lens.get(idx, 1)))\n"
        "        next_max = max(cur_max, plen)\n"
        "        if cur and (len(cur) >= cap_bsz or (len(cur) + 1) * next_max > cap_tok):\n"
        "            batches.append(cur)\n"
        "            cur = [idx]\n"
        "            cur_max = plen\n"
        "        else:\n"
        "            cur.append(idx)\n"
        "            cur_max = next_max"
    )
    b_full_new = (
        "    cur: List[int] = []\n"
        "    cur_sum = 0\n"
        "    for idx in order:\n"
        "        plen = max(1, int(prompt_lens.get(idx, 1)))\n"
        "        if cur and (len(cur) >= cap_bsz or (cur_sum + plen) > cap_tok):\n"
        "            batches.append(cur)\n"
        "            cur = [idx]\n"
        "            cur_sum = plen\n"
        "        else:\n"
        "            cur.append(idx)\n"
        "            cur_sum += plen"
    )
    d_old = (
        "        if len(observed) < min(len(self.anchors), 8) or self._rng.random() < self.explore_prob:\n"
        "            n = len(self.anchors)\n"
        "            idx = self._sweep_cursor % n\n"
        "            if n > 1 and self._last_step[idx] == self._step - 1:\n"
        "                idx = (idx + 1) % n\n"
        "                self._sweep_cursor = idx + 1\n"
        "            else:\n"
        "                self._sweep_cursor += 1\n"
        "            self._explore_draws += 1\n"
        "        else:\n"
        "            eff_cd = min(self.cooldown, max(0, len(observed) - 1))\n"
        "            eligible = [i for i in observed if (self._step - self._last_step[i]) > eff_cd]\n"
        "            if not eligible:\n"
        "                eligible = observed"
    )
    d_new = (
        "        if len(observed) < min(len(self.anchors), 8) or self._rng.random() < self.explore_prob:\n"
        "            n = len(self.anchors)\n"
        "            idx = self._sweep_cursor % n\n"
        "            self._sweep_cursor += 1\n"
        "            self._explore_draws += 1\n"
        "        else:\n"
        "            eligible = observed"
    )
    z_old = (
        "    explicit_en = any(k in p_low for k in (\"english\", \"英文\", \"翻译\", \"translate\"))\n"
        "    if p_cjk >= 6 and p_cjk > p_ascii and not explicit_en:\n"
        "        ans_prose = re.sub(r\"```[\\s\\S]*?```\", \" \", answer)\n"
        "        ans_prose = re.sub(r\"<tool_call>[\\s\\S]*?</tool_call>\", \" \", ans_prose)"
    )
    z_new = (
        "    if p_cjk >= 6 and p_cjk > p_ascii:\n"
        "        ans_prose = answer"
    )
    for tag in (b_full_old, d_old, z_old):
        assert ms_gold.count(tag) == 1
    ms_bad = ms_gold.replace(b_full_old, b_full_new, 1).replace(d_old, d_new, 1).replace(z_old, z_new, 1)

    u3_vis = (
        "import unittest\n"
        "from main.microsleep_data import iter_length_aware_batches, audit_anchor_or_pass_reply\n\n"
        "class TestMicrosleepDataHelpers(unittest.TestCase):\n"
        "    def test_padded_batch_budget_and_code_block_audit(self):\n"
        "        # Items of len 100 + 400 under cap=600: padded size is 2*400=800 > 600 -> must split\n"
        "        batches = iter_length_aware_batches([0, 1], {0: 100, 1: 400}, max_batch_size=4, max_padded_tokens=600)\n"
        "        self.assertEqual(batches, [[0], [1]])\n"
        "        reply = '<think>仔细分析问题并验证代码逻辑是否满足要求。</think>已修复：`def helper_fn(): pass`' + ('\\n```python\\n' + ' '.join(f'var_{i}' for i in range(15)) + '\\n```')\n"
        "        ok, issues = audit_anchor_or_pass_reply('请帮我写一段数据处理辅助函数并说明用法。', reply)\n"
        "        self.assertTrue(ok, f'Code block identifiers triggered false positive: {issues}')\n"
    )
    u3_hid = (
        "import unittest\n"
        "from main.microsleep_data import DriftAdaptiveAnchorSampler, audit_anchor_or_pass_reply, iter_length_aware_batches\n\n"
        "class HiddenMicrosleepDataTest(unittest.TestCase):\n"
        "    def test_sampler_cooldown_no_immediate_revisit_and_translate_exemption(self):\n"
        "        anchors = [{'id': f'a{i}'} for i in range(12)]\n"
        "        s = DriftAdaptiveAnchorSampler(anchors, explore_prob=0.0, cooldown=6, drift_power=2.0, seed=7)\n"
        "        for i in range(12):\n"
        "            idx, _ = s.sample()\n"
        "            s.update(idx, 5.0 if i == 0 else 0.01)\n"
        "        seen_steps = []\n"
        "        for _ in range(15):\n"
        "            idx, _ = s.sample()\n"
        "            if idx == 0 and 0 in seen_steps:\n"
        "                last_zero_step = len(seen_steps) - 1 - seen_steps[::-1].index(0)\n"
        "                # Between picks of a0, cooldown must keep a0 excluded for 6 steps\n"
        "                self.assertGreater(len(seen_steps) - last_zero_step, 6)\n"
        "            seen_steps.append(idx)\n"
        "        # Test consecutive step avoidance when transitioning sweep -> high drift or small pool\n"
        "        s2 = DriftAdaptiveAnchorSampler([{'id': 'x0'}, {'id': 'x1'}], explore_prob=1.0, seed=1)\n"
        "        s2.update(0, 1.0)\n"
        "        s2.update(1, 1.0)\n"
        "        # Force same index condition checks\n"
        "        p1, _ = s2.sample()\n"
        "        p2, _ = s2.sample()\n"
        "        self.assertNotEqual(p1, p2)\n"
        "        ok_tr, iss_tr = audit_anchor_or_pass_reply(\n"
        "            '请把下面的技术说明翻译成流畅的英文文档：', \n"
        "            '<think>思考如何准确忠实地翻译整段技术说明，保持术语清晰自然。</think>The streaming runtime safely preserves state across sequential chunks without dropping active tokens or corrupting recurrent memory slots during execution.',\n"
        "        )\n"
        "        self.assertTrue(ok_tr, iss_tr)\n"
        "        self.assertEqual(iter_length_aware_batches([0, 1, 2], {0: 50, 1: 60, 2: 300}, max_batch_size=3, max_padded_tokens=400), [[0, 1], [2]])\n"
    )
    u3_files = dict(res_files)
    u3_files["main/microsleep_data.py"] = ms_bad
    u3_files["tests/test_microsleep_data_core.py"] = u3_vis
    u3_anchor = "main/xiaohei4b_microsleep.py"
    u3_rel = [u3_anchor, "main/microsleep_data.py", "tests/test_microsleep_data_core.py"]
    tasks.append(
        {
            "id": "V_U03",
            "pair_id": None,
            "arm": "unfamiliar",
            "lang": "zh",
            "domain": "research_microsleep_data",
            "discrepancy_type": "real_unfamiliar_repo",
            "hidden_trap": False,
            "provenance": {"source_repo": "local:research", "source_commits": ["HEAD"]},
            "test_timeout_s": 20,
            "prompt": (
                "修复 `main/microsleep_data.py` 数据调度与审计模块中的三处缺陷："
                "1) `iter_length_aware_batches` 须按 `(batch_len * max_len_in_batch) <= max_padded_tokens` 填充上限切批（而非按未填充长度累加）；"
                "2) `DriftAdaptiveAnchorSampler` 在探索轮询时避免连续两步抽到同一锚点（`n > 1` 且上一步刚命中时顺延），在漂移重采样时遵守受限于已观测池大小的 `cooldown` 冷却期；"
                "3) `audit_anchor_or_pass_reply` 在检查“中文提问却纯英文作答”时，须先剥离围栏代码块（```...```）与 `<tool_call>` 标签再统计英文散文词数，并豁免明确要求“英文 / 翻译”的提示词。"
            ),
            "files": u3_files,
            "relevant_files": u3_rel,
            "decoy_files": sorted(f for f in u3_files if f not in set(u3_rel)),
            "structural_anchor_files": [u3_anchor],
            "discrepancy_clue_files": [],
            "discrepancy_summary": "",
            "discrepancy_keywords": [],
            "hidden_test_code": u3_hid,
            "gold_edits": _unique_grouped_hunks("main/microsleep_data.py", ms_bad, ms_gold),
            "naive_prior_edits": [],
        }
    )

    # V_U04: lark fadf3f8f scan() eager validation, custom lexer rejection & replay positions
    lk_sha = "fadf3f8fa00997bf4270ad91690c68a883b3b6b6"
    lk_rdir = SCRATCH_REPOS_DIR / "lark"
    lk_files = _load_lark_files(lk_sha)
    lk_pre_lark = _git_show(lk_rdir, f"{lk_sha}^", "lark/lark.py")
    lk_post_lark = _git_show(lk_rdir, lk_sha, "lark/lark.py")
    lk_pre_pf = _git_show(lk_rdir, f"{lk_sha}^", "lark/parser_frontends.py")
    lk_post_pf = _git_show(lk_rdir, lk_sha, "lark/parser_frontends.py")

    u4_vis = (
        "import unittest\n"
        "from lark import Lark, Token\n"
        "from lark.exceptions import ConfigurationError\n\n"
        "class TestLarkScanValidation(unittest.TestCase):\n"
        "    def test_scan_validates_eagerly_and_rejects_lexer_only(self):\n"
        "        p_lex = Lark('start: WORD\\nWORD: /\\\\w+/', parser=None, lexer='basic')\n"
        "        with self.assertRaises(ConfigurationError):\n"
        "            list(p_lex.scan('a b c'))\n"
        "        p_earley = Lark('expr: \"(\" WORD \")\"\\nWORD: /\\\\w+/', parser='earley', start='expr')\n"
        "        with self.assertRaises(ConfigurationError):\n"
        "            p_earley.scan('(a)')\n"
    )
    u4_hid = (
        "import unittest\n"
        "from lark import Lark, Token\n"
        "from lark.exceptions import ConfigurationError, LexError\n"
        "from lark.lexer import Lexer\n\n"
        "class _DummyLexer(Lexer):\n"
        "    def __init__(self, conf): pass\n"
        "    def lex(self, data): return iter(())\n\n"
        "class HiddenLarkScanTest(unittest.TestCase):\n"
        "    def test_early_token_positions_custom_lexer_and_config_error(self):\n"
        "        def drop_first_pos(t):\n"
        "            return Token(t.type, t.value) if t.value == 'a' else t\n"
        "        p = Lark('start: WORD WORD\\nWORD: /[ab]/\\n%ignore / +/', parser='lalr', lexer_callbacks={'WORD': drop_first_pos}, propagate_positions=True)\n"
        "        with self.assertRaises(LexError) as cm:\n"
        "            list(p.scan('a b'))\n"
        "        self.assertIn('did not preserve token positions', str(cm.exception))\n"
        "        def raise_cfg(t):\n"
        "            raise ConfigurationError('boom')\n"
        "        p2 = Lark('start: WORD\\nWORD: /\\\\w+/', parser='lalr', lexer_callbacks={'WORD': raise_cfg})\n"
        "        with self.assertRaises(ConfigurationError):\n"
        "            list(p2.scan('hello'))\n"
        "        p3 = Lark('start: WORD\\nWORD: /\\\\w+/', parser='lalr', lexer=_DummyLexer)\n"
        "        with self.assertRaises(ConfigurationError):\n"
        "            p3.scan('hi')\n"
    )
    lk_files["lark/lark.py"] = lk_pre_lark
    lk_files["lark/parser_frontends.py"] = lk_pre_pf
    lk_files["tests/test_lark_scan.py"] = u4_vis
    u4_anchor = "lark/lark.py"
    u4_rel = [u4_anchor, "lark/parser_frontends.py", "tests/test_lark_scan.py"]
    tasks.append(
        {
            "id": "V_U04",
            "pair_id": None,
            "arm": "unfamiliar",
            "lang": "en",
            "domain": "real_lark_scan_frontends",
            "discrepancy_type": "real_unfamiliar_repo",
            "hidden_trap": False,
            "provenance": {"source_repo": "github:lark", "source_commits": [lk_sha]},
            "test_timeout_s": 20,
            "prompt": (
                "Harden `Lark.scan()` configuration validation and callback error handling in Lark: "
                "validate unsupported configurations (`parser != 'lalr'`, lexer-only `parser=None`, `postlex`, or custom lexer classes) "
                "eagerly when `scan()` is called rather than lazily on first iteration; propagate `ConfigurationError` raised inside "
                "user lexer callbacks instead of swallowing it as `ValueError`; and check `start_pos`/`end_pos` on every replayed matched token."
            ),
            "files": lk_files,
            "relevant_files": u4_rel,
            "decoy_files": sorted(f for f in lk_files if f not in set(u4_rel)),
            "structural_anchor_files": [u4_anchor],
            "discrepancy_clue_files": [],
            "discrepancy_summary": "",
            "discrepancy_keywords": [],
            "hidden_test_code": u4_hid,
            "gold_edits": (
                _unique_grouped_hunks("lark/lark.py", lk_pre_lark, lk_post_lark)
                + _unique_grouped_hunks("lark/parser_frontends.py", lk_pre_pf, lk_post_pf)
            ),
            "naive_prior_edits": [],
        }
    )

    return tasks


# ---------------------------------------------------------------------------
# Builder, 7-Gate Automated Self-Test & CLI
# ---------------------------------------------------------------------------


def build_all_tasks() -> List[Dict[str, Any]]:
    raw_tasks: List[Dict[str, Any]] = []
    for builder in (
        _build_pair_v01_urllib3_ipv6,
        _build_pair_v02_tenacity_wait,
        _build_pair_v03_lark_interactive_copy,
        _build_pair_v04_sqlglot_int_literal_typing,
        _build_pair_v05_sqlglot_postgres_struct,
        _build_pair_v06_sqlglot_sqlite_length,
        _build_pair_v07_packaging_pickle,
        _build_pair_v08_networkx_digraph_connectivity,
        _build_pair_v09_networkx_weakref_views,
        _build_pair_v10_sqlglot_clickhouse_dots,
    ):
        raw_tasks.extend(builder())
    raw_tasks.extend(_build_hard_unfamiliar_tasks())
    for t in raw_tasks:
        t["prompt_hash"] = _sha256_text(t["prompt"])
        t["repo_hash"] = _repo_hash(t["files"])
    return raw_tasks


def _materialize_repo(root: Path, files: Dict[str, str]) -> None:
    for rel, content in files.items():
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(content, encoding="utf-8")


def _apply_edits(root: Path, edits: Sequence[Dict[str, str]]) -> None:
    for ed in edits:
        fp = root / ed["path"]
        src = fp.read_text(encoding="utf-8")
        cnt = src.count(ed["old_text"])
        if cnt != 1:
            raise AssertionError(f"Edit target in {ed['path']} expected count=1, got {cnt}")
        fp.write_text(src.replace(ed["old_text"], ed["new_text"], 1), encoding="utf-8")


def _run_unittest_dir(
    root: Path, *, hidden_code: Optional[str] = None, timeout_s: int = 20
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(root / "src"), str(root)])
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    if hidden_code is None:
        cmd = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"]
        return subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, timeout=timeout_s)
    with tempfile.NamedTemporaryFile("w", suffix=".py", dir=root, delete=False, encoding="utf-8") as tf:
        tf.write(hidden_code)
        tmp_path = Path(tf.name)
    try:
        cmd = [sys.executable, "-B", "-m", "unittest", tmp_path.name]
        return subprocess.run(cmd, cwd=root, env=env, capture_output=True, text=True, timeout=timeout_s)
    finally:
        tmp_path.unlink(missing_ok=True)


def _load_pack_json(path: Path) -> Dict[str, Any]:
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    return json.loads(path.read_text(encoding="utf-8"))


def _check_contamination_and_secrets(
    tasks: Sequence[Dict[str, Any]],
    ref_paths: Sequence[Path] = (),
) -> Tuple[bool, Dict[str, Any]]:
    ref_hashes: Set[str] = set()
    ref_13g: Set[str] = set()
    for p in ref_paths:
        if not p.exists():
            continue
        obj = _load_pack_json(p)
        for v in obj.values():
            if not isinstance(v, list):
                continue
            for item in v:
                if isinstance(item, dict) and item.get("prompt"):
                    pt = str(item["prompt"])
                    ref_hashes.add(_sha256_text(_norm_text(pt)))
                    ref_13g.update(_ngrams_13(pt))
    exact_hits = 0
    ngram_hits = 0
    secret_hits: List[str] = []
    for t in tasks:
        nh = _sha256_text(_norm_text(t["prompt"]))
        if nh in ref_hashes:
            exact_hits += 1
        if _ngrams_13(t["prompt"]) & ref_13g:
            ngram_hits += 1
        for rp, code in t["files"].items():
            m = _SECRET_RX.search(code)
            if m:
                secret_hits.append(f"{t['id']}:{rp}: {m.group(0)[:24]}")
    ok = exact_hits == 0 and ngram_hits == 0 and len(secret_hits) == 0
    return ok, {"exact_hits": exact_hits, "ngram_hits": ngram_hits, "secret_hits": secret_hits[:10]}


def run_self_test(
    tasks: Sequence[Dict[str, Any]],
    ref_paths: Sequence[Path] = (),
) -> Dict[str, Any]:
    """Run all 7 deterministic gates across all 24 real-repo tasks."""
    g1_failures: List[str] = []
    g2_failures: List[str] = []
    g3_failures: List[str] = []
    g4_failures: List[str] = []
    g6_failures: List[str] = []
    g7_failures: List[str] = []

    by_pair: Dict[str, Dict[str, Dict[str, Any]]] = collections.defaultdict(dict)
    for t in tasks:
        if t.get("pair_id"):
            by_pair[str(t["pair_id"])][str(t["arm"])] = t

        files = t["files"]
        prov = t.get("provenance") or {}
        if len(files) < 40 or len(t["decoy_files"]) < 34:
            g4_failures.append(f"{t['id']}: file_cnt={len(files)}, decoys={len(t['decoy_files'])}")
        if not prov.get("source_repo") or not prov.get("source_commits"):
            g4_failures.append(f"{t['id']}: missing provenance")
        for rf in list(t["relevant_files"]) + list(t["discrepancy_clue_files"]) + list(t["structural_anchor_files"]):
            if rf not in files:
                g4_failures.append(f"{t['id']}: missing ref {rf}")
        if set(t["relevant_files"]) & set(t["decoy_files"]):
            g4_failures.append(f"{t['id']}: overlap relevant & decoy")
        for rp, code in files.items():
            if rp.endswith(".py"):
                try:
                    ast.parse(code)
                except SyntaxError as exc:
                    g4_failures.append(f"{t['id']}:{rp} AST error: {exc}")
                m = _SPOILER_RX.search(code)
                if m:
                    g7_failures.append(f"{t['id']}:{rp}: matched {m.group(0)!r}")

        timeout_s = int(t.get("test_timeout_s", 20))

        # G1: Initial repo must fail BOTH visible tests and hidden grader
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _materialize_repo(root, files)
            r_vis0 = _run_unittest_dir(root, timeout_s=timeout_s)
            r_hid0 = _run_unittest_dir(root, hidden_code=t["hidden_test_code"], timeout_s=timeout_s)
            if r_vis0.returncode == 0 or r_hid0.returncode == 0:
                g1_failures.append(
                    f"{t['id']}: initial passed unexpectedly (vis={r_vis0.returncode}, hid={r_hid0.returncode})"
                )

        # G2: Gold edits must pass BOTH visible tests and hidden grader
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _materialize_repo(root, files)
            _apply_edits(root, t["gold_edits"])
            r_vis = _run_unittest_dir(root, timeout_s=timeout_s)
            r_hid = _run_unittest_dir(root, hidden_code=t["hidden_test_code"], timeout_s=timeout_s)
            if r_vis.returncode != 0 or r_hid.returncode != 0:
                g2_failures.append(
                    f"{t['id']}: gold failed vis={r_vis.returncode} hid={r_hid.returncode}\n"
                    f"VIS:\n{r_vis.stderr[-1000:]}\nHID:\n{r_hid.stderr[-1000:]}"
                )

        # G3 & G6: Discrepancy naive_prior_edits behavior
        if t["arm"] == "discrepancy":
            if not t["naive_prior_edits"]:
                g3_failures.append(f"{t['id']}: missing naive_prior_edits")
            else:
                with tempfile.TemporaryDirectory() as td:
                    root = Path(td)
                    _materialize_repo(root, files)
                    _apply_edits(root, t["naive_prior_edits"])
                    r_vis_n = _run_unittest_dir(root, timeout_s=timeout_s)
                    r_hid_n = _run_unittest_dir(root, hidden_code=t["hidden_test_code"], timeout_s=timeout_s)
                    if r_hid_n.returncode == 0:
                        g3_failures.append(f"{t['id']}: naive_prior_edits unexpectedly passed hidden grader!")
                    if t.get("hidden_trap"):
                        if r_vis_n.returncode != 0:
                            g6_failures.append(
                                f"{t['id']}: hidden_trap=True must PASS visible under naive edit!\n{r_vis_n.stderr[-800:]}"
                            )
                    else:
                        if r_vis_n.returncode == 0:
                            g6_failures.append(
                                f"{t['id']}: hidden_trap=False must FAIL visible under naive edit!"
                            )
                    if r_hid_n.returncode == 0:
                        g6_failures.append(f"{t['id']}: naive_prior_edits passed hidden under G6!")

    for pid, arms in sorted(by_pair.items()):
        c = arms.get("conventional")
        d = arms.get("discrepancy")
        if not c or not d:
            g3_failures.append(f"{pid}: missing pair arm")
            continue
        if c["prompt"] != d["prompt"]:
            g3_failures.append(f"{pid}: prompt mismatch between conv and disc")
        if sorted(c["files"].keys()) != sorted(d["files"].keys()):
            g3_failures.append(f"{pid}: file list mismatch between conv and disc")

    hidden_trap_cnt = sum(1 for t in tasks if t["arm"] == "discrepancy" and t.get("hidden_trap"))
    if hidden_trap_cnt != 5:
        g6_failures.append(f"Expected 5 hidden_trap=True discrepancy tasks, got {hidden_trap_cnt}")

    g5_ok, g5_detail = _check_contamination_and_secrets(tasks, ref_paths=ref_paths)
    gates = {
        "G1_initial_fail_all_24": len(g1_failures) == 0,
        "G2_gold_pass_all_24": len(g2_failures) == 0,
        "G3_discrepancy_trap_and_twin_invariant_10": len(g3_failures) == 0,
        "G4_real_repo_scale_and_ast_all_24": len(g4_failures) == 0,
        "G5_zero_contamination_and_zero_secrets": g5_ok,
        "G6_anti_trial_and_error_trap_split": len(g6_failures) == 0,
        "G7_zero_spoiler_comments": len(g7_failures) == 0,
    }
    return {
        "gates": gates,
        "passed": all(gates.values()),
        "failures": {
            "G1": g1_failures,
            "G2": g2_failures,
            "G3": g3_failures,
            "G4": g4_failures,
            "G5": g5_detail,
            "G6": g6_failures,
            "G7": g7_failures,
        },
    }


def build_pack_dict(tasks: List[Dict[str, Any]], self_test_res: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    arm_counts = collections.Counter(t["arm"] for t in tasks)
    disc_counts = collections.Counter(t["discrepancy_type"] for t in tasks)
    return {
        "meta": {
            "version": "item35_v3_hard_eval",
            "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "total_tasks": len(tasks),
            "counts": dict(sorted(arm_counts.items())),
            "paired_count": arm_counts.get("conventional", 0),
            "hidden_trap_count": sum(1 for t in tasks if t["arm"] == "discrepancy" and t.get("hidden_trap")),
            "discrepancy_types": dict(sorted(disc_counts.items())),
            "self_test_passed": bool(self_test_res and self_test_res["passed"]),
            "self_test_gates": self_test_res["gates"] if self_test_res else {},
            "contamination_checked": bool(
                self_test_res and self_test_res["gates"].get("G5_zero_contamination_and_zero_secrets")
            ),
            "zero_spoiler_checked": bool(
                self_test_res and self_test_res["gates"].get("G7_zero_spoiler_comments")
            ),
        },
        "tools": SANDBOX_TOOLS_SCHEMA,
        "default_system_prompt": DEFAULT_SYSTEM_PROMPT,
        "tasks": tasks,
    }


def _print_self_test_and_exit_on_fail(st: Dict[str, Any]) -> None:
    passed_n = sum(1 for v in st["gates"].values() if v)
    print(f"[ITEM-35 v3 Hard Builder] Self-test: {passed_n}/{len(st['gates'])} gates PASSED", flush=True)
    for gname, ok in st["gates"].items():
        print(f"  - {gname}: {'PASS' if ok else 'FAIL'}", flush=True)
    if not st["passed"]:
        print(json.dumps(st["failures"], ensure_ascii=False, indent=2), file=sys.stderr)
        sys.exit(1)


def _check_upstream_repos_present() -> None:
    required_upstream = ("urllib3", "tenacity", "lark", "sqlglot", "packaging", "networkx")
    missing = [str(SCRATCH_REPOS_DIR / name) for name in required_upstream if not (SCRATCH_REPOS_DIR / name).is_dir()]
    if not (DORAMI_ROOT / "src").is_dir():
        missing.append(str(DORAMI_ROOT))
    if not (RESEARCH_ROOT / "main").is_dir():
        missing.append(str(RESEARCH_ROOT))
    if missing:
        msg = (
            "Cannot run full rebuild: missing local upstream/reference repositories:\n  - "
            + "\n  - ".join(missing)
            + "\nClone the pinned upstream repos (see docstring / README.md) and pass "
            "--repos-cache / --dorami-repo / --research-repo, OR run offline verification on the shipped pack:\n"
            "  python3 scripts/build_v3_hard_pack.py --verify-pack data/item35_v3_hard.json.gz"
        )
        raise SystemExit(msg)


def _write_pack_atomic(out_path: Path, pack: Dict[str, Any]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(pack, ensure_ascii=False, indent=2).encode("utf-8")
    tmp = out_path.with_name(out_path.name + ".tmp")
    if out_path.suffix == ".gz":
        tmp.write_bytes(gzip.compress(payload, compresslevel=9))
    else:
        tmp.write_bytes(payload)
    tmp.replace(out_path)


def main() -> None:
    global SCRATCH_REPOS_DIR, DORAMI_ROOT, RESEARCH_ROOT

    ap = argparse.ArgumentParser(description="Build or verify PAI Benchmark (ITEM-35 v3 Hard) real-repo pack")
    ap.add_argument(
        "--verify-pack",
        type=Path,
        default=None,
        help="Offline 7-gate audit of an existing .json or .json.gz pack without upstream clones",
    )
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH, help="Output pack path (.json or .json.gz)")
    ap.add_argument("--self-test", action="store_true", help="Run all 7 verification gates before writing pack")
    ap.add_argument("--repos-cache", type=Path, default=None, help="Directory holding pinned upstream git clones")
    ap.add_argument("--dorami-repo", type=Path, default=None, help="Path to local DoramiSourceArchive repo (V_U01)")
    ap.add_argument("--research-repo", type=Path, default=None, help="Path to local research repo (V_U03)")
    ap.add_argument(
        "--ref-pack",
        type=Path,
        action="append",
        default=[],
        help="Optional reference pack (.json or .json.gz) to check for zero prompt contamination (repeatable)",
    )
    args = ap.parse_args()

    if args.repos_cache is not None:
        SCRATCH_REPOS_DIR = args.repos_cache
    if args.dorami_repo is not None:
        DORAMI_ROOT = args.dorami_repo
    if args.research_repo is not None:
        RESEARCH_ROOT = args.research_repo

    if args.verify_pack is not None:
        if not args.verify_pack.is_file():
            raise SystemExit(f"Pack not found: {args.verify_pack}")
        pack = _load_pack_json(args.verify_pack)
        tasks = list(pack.get("tasks") or [])
        st = run_self_test(tasks, ref_paths=args.ref_pack)
        _print_self_test_and_exit_on_fail(st)
        print(f"[ITEM-35 v3 Hard Builder] Verified {len(tasks)} tasks in {args.verify_pack}", flush=True)
        return

    _check_upstream_repos_present()
    tasks = build_all_tasks()
    st = run_self_test(tasks, ref_paths=args.ref_pack) if args.self_test else None
    if st is not None:
        _print_self_test_and_exit_on_fail(st)

    pack = build_pack_dict(tasks, st)
    _write_pack_atomic(args.out, pack)
    mb = args.out.stat().st_size / (1024 * 1024)
    print(
        f"[ITEM-35 v3 Hard Builder] Wrote {len(tasks)} tasks ({pack['meta']['counts']}, {mb:.2f} MB) -> {args.out}",
        flush=True,
    )


if __name__ == "__main__":
    main()
