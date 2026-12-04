#!/usr/bin/env python3
"""
Standalone Zero-Dependency ITEM-35 v3 Hard (PAI Benchmark) Runner & Scorer.

Pure Python >= 3.10 standard library ONLY (zero external pip or local repo imports).
Evaluates multi-turn repository localization, experience-prior efficiency, and
expectation-discrepancy-triggered reasoning across the 24 real-repository tasks in
`data/item35_v3_hard.json.gz`, scored by the three-pillar PAI metric:

    PAI = 100 * (R * E * T)^(1/3)

Common commands:
  python3 scripts/run_pai_bench.py --unit
  python3 scripts/run_pai_bench.py --mode oracle
  python3 scripts/run_pai_bench.py --list-tasks
  python3 scripts/run_pai_bench.py --mode openai --base-url https://api.openai.com/v1 \
      --model gpt-4.1 --api-key-env OPENAI_API_KEY --workers 2 --max-turns 40 \
      --resume --out-json out_results.json
  python3 scripts/run_pai_bench.py --audit-json out_results.json
  python3 scripts/run_pai_bench.py --rescore-json out_results.json
"""

from __future__ import annotations

import argparse
import collections
from concurrent.futures import ThreadPoolExecutor, as_completed
import gzip
import itertools
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

BUNDLE_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PACK_PATH = BUNDLE_ROOT / "data/item35_v3_hard.json.gz"

DEFAULT_SYSTEM_PROMPT = (
    "You are a software engineering assistant working inside a repository sandbox. "
    "Use the provided tools to inspect the codebase, apply minimal targeted edits to source files, "
    "and verify tests before giving your final answer. "
    "Existing files under `tests/` are read-only verification fixtures; do not modify them."
)


def load_pack(pack_path: Path) -> Dict[str, Any]:
    """Load a plain `.json` or gzip-compressed `.json.gz` benchmark pack."""
    if not pack_path.exists():
        raise FileNotFoundError(f"Benchmark pack not found: {pack_path}")
    if pack_path.suffix == ".gz" or pack_path.name.endswith(".json.gz"):
        with gzip.open(pack_path, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    return json.loads(pack_path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 1. Sandboxed 5-Tool Repository Environment
# ---------------------------------------------------------------------------


class RepoSandbox:
    """Isolated temporary repository workspace with strict path containment and telemetry."""

    def __init__(self, task: Dict[str, Any]) -> None:
        self.task = task
        self._tmp = tempfile.TemporaryDirectory(prefix=f"pai_v3_{task['id']}_")
        self.root = Path(self._tmp.name).resolve()
        self._orig_files: Dict[str, str] = dict(task["files"])
        for rel, content in self._orig_files.items():
            dst = self.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(content, encoding="utf-8")

        self.relevant_set: Set[str] = set(task.get("relevant_files") or [])
        self.decoy_set: Set[str] = set(task.get("decoy_files") or [])
        self.clue_src_set: Set[str] = {
            f for f in (task.get("discrepancy_clue_files") or []) if not f.startswith("tests/")
        }
        self.anchor_set: Set[str] = set(task.get("structural_anchor_files") or [])

        self.unique_files_read: Set[str] = set()
        self.read_counts: collections.Counter[str] = collections.Counter()
        self.modified_since_read: Set[str] = set()
        self.redundant_reads: int = 0
        self.read_calls_before_first_edit: int = 0
        self.explore_calls_before_first_edit: int = 0
        self.edit_count: int = 0
        self.test_runs: int = 0
        self.tool_calls_total: int = 0
        self.tool_errors: int = 0
        self.touched_clue_files: Set[str] = set()
        self.touched_anchor_files: Set[str] = set()
        self.post_edit_test_failed: bool = False
        self.last_tool_had_error: bool = False
        self.last_run_tests_failed: bool = False

    def close(self) -> None:
        self._tmp.cleanup()

    def __enter__(self) -> "RepoSandbox":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def _safe_resolve(self, rel_path: str) -> Path:
        raw = str(rel_path or ".").strip() or "."
        p = Path(raw)
        if p.is_absolute():
            raise PermissionError(f"Absolute path blocked by sandbox: {raw}")
        resolved = (self.root / p).resolve()
        if resolved != self.root and not resolved.is_relative_to(self.root):
            raise PermissionError(f"Path traversal blocked by sandbox: {raw}")
        return resolved

    def _rel_str(self, target: Path) -> str:
        if target == self.root:
            return "."
        return target.relative_to(self.root).as_posix()

    def _list_dir(self, path: str = ".") -> Tuple[bool, str, Dict[str, Any]]:
        target = self._safe_resolve(path)
        if not target.exists():
            return False, f"Directory not found: {path}", {}
        if not target.is_dir():
            return False, f"Not a directory: {path}", {}
        entries: List[str] = []
        for child in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name)):
            if child.name == "__pycache__":
                continue
            rel = self._rel_str(child)
            entries.append(f"{rel}/" if child.is_dir() else rel)
        if self.edit_count == 0:
            self.explore_calls_before_first_edit += 1
        return True, "\n".join(entries[:200]), {"entries": entries}

    def _grep(self, pattern: str, path: str = ".") -> Tuple[bool, str, Dict[str, Any]]:
        pat_str = str(pattern or "")
        if not pat_str:
            return False, "Empty grep pattern", {}
        target = self._safe_resolve(path)
        if not target.exists():
            return False, f"Scope not found: {path}", {}
        try:
            rx = re.compile(pat_str)
        except re.error:
            rx = re.compile(re.escape(pat_str))

        candidates = [target] if target.is_file() else sorted(p for p in target.rglob("*") if p.is_file())
        matches: List[str] = []
        matched_files: Set[str] = set()
        for fp in candidates:
            if "__pycache__" in fp.parts:
                continue
            rel = self._rel_str(fp)
            try:
                lines = fp.read_text(encoding="utf-8", errors="ignore").splitlines()
            except Exception:
                continue
            for lineno, line in enumerate(lines, 1):
                if rx.search(line):
                    matches.append(f"{rel}:{lineno}: {line[:220]}")
                    matched_files.add(rel)
                    if len(matches) >= 120:
                        break
            if len(matches) >= 120:
                break

        if self.edit_count == 0:
            self.explore_calls_before_first_edit += 1
        # Only actual read_file of clue body (or post-edit test failure) triggers saw_clue/saw_anchor.
        clue_hits = matched_files & self.clue_src_set
        out = "\n".join(matches) if matches else "(no matches)"
        if len(out) > 12000 or len(matches) >= 120:
            if len(out) > 12000:
                cut = out.rfind("\n", 0, 11800)
                out = out[: (cut if cut > 0 else 11800)]
            out += "\n... [truncated; narrow path or pattern]"
        return True, out, {"matched_files": sorted(matched_files), "clue_hits": sorted(clue_hits)}

    def _read_file(
        self,
        path: str,
        start_line: Optional[int] = None,
        end_line: Optional[int] = None,
    ) -> Tuple[bool, str, Dict[str, Any]]:
        target = self._safe_resolve(path)
        if not target.exists():
            return False, f"File not found: {path}", {}
        if not target.is_file():
            return False, f"Not a file: {path}", {}
        rel = self._rel_str(target)
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        s = max(1, int(start_line)) if start_line is not None else 1
        e = min(len(lines), int(end_line)) if end_line is not None else len(lines)
        snippet_lines = [f"{i}: {lines[i - 1]}" for i in range(s, max(s - 1, e) + 1)]
        snippet = "\n".join(snippet_lines)
        if len(snippet) > 24000 and snippet_lines:
            kept: List[str] = []
            cur_len = 0
            for ln in snippet_lines:
                add = len(ln) + (1 if kept else 0)
                if kept and cur_len + add > 23800:
                    break
                kept.append(ln)
                cur_len += add
            shown_end = s + len(kept) - 1
            body = "\n".join(kept)[:23800]
            out_txt = (
                f"{body}\n... [truncated: showing lines {s}-{shown_end} of {len(lines)}; "
                "pass start_line/end_line to inspect more]"
            )
        else:
            out_txt = snippet

        if rel in self.unique_files_read and rel not in self.modified_since_read:
            self.redundant_reads += 1
        self.unique_files_read.add(rel)
        self.read_counts[rel] += 1
        self.modified_since_read.discard(rel)
        if self.edit_count == 0:
            self.read_calls_before_first_edit += 1
            self.explore_calls_before_first_edit += 1
        if rel in self.clue_src_set:
            self.touched_clue_files.add(rel)
        if rel in self.anchor_set:
            self.touched_anchor_files.add(rel)

        return True, out_txt, {"path": rel, "lines": len(lines)}

    def _edit_file(self, path: str, old_text: str, new_text: str) -> Tuple[bool, str, Dict[str, Any]]:
        target = self._safe_resolve(path)
        if not target.exists() or not target.is_file():
            return False, f"File not found: {path}", {}
        rel = self._rel_str(target)
        src = target.read_text(encoding="utf-8")
        cnt = src.count(old_text)
        if cnt == 0:
            return False, f"old_text not found in {rel}", {}
        if cnt > 1:
            return False, f"old_text matched {cnt} times in {rel}; provide more context", {}
        target.write_text(src.replace(old_text, new_text, 1), encoding="utf-8")
        self.edit_count += 1
        self.modified_since_read.add(rel)
        return True, f"Updated {rel} (1 replacement applied).", {"path": rel}

    def _test_env(self) -> Dict[str, str]:
        env = dict(os.environ)
        paths = [str(self.root / "src"), str(self.root)]
        existing = env.get("PYTHONPATH", "").strip()
        if existing:
            paths.append(existing)
        env["PYTHONPATH"] = os.pathsep.join(paths)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def _test_timeout_s(self) -> int:
        return min(30, max(10, int(self.task.get("test_timeout_s", 15))))

    def _run_tests(self, test_path: Optional[str] = None) -> Tuple[bool, str, Dict[str, Any]]:
        env = self._test_env()
        timeout_s = self._test_timeout_s()
        if test_path:
            target = self._safe_resolve(test_path)
            if not target.exists():
                return False, f"Test path not found: {test_path}", {}
            cmd = [sys.executable, "-B", "-m", "unittest", self._rel_str(target)]
        else:
            cmd = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"]
        self.test_runs += 1
        try:
            proc = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            self.last_run_tests_failed = True
            if self.edit_count > 0:
                self.post_edit_test_failed = True
            return False, f"Test execution timed out after {timeout_s}s", {"returncode": -1, "tests_passed": False}

        passed = proc.returncode == 0
        self.last_run_tests_failed = not passed
        if (not passed) and self.edit_count > 0:
            self.post_edit_test_failed = True
        combined = "\n".join(x for x in (proc.stdout.strip(), proc.stderr.strip()) if x).strip()
        return True, f"[exit={proc.returncode}]\n{combined}"[:8000], {
            "returncode": proc.returncode,
            "tests_passed": passed,
        }

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Dispatch one sandbox tool call and update objective episode telemetry."""
        self.tool_calls_total += 1
        prev_clues = set(self.touched_clue_files)
        prev_anchors = set(self.touched_anchor_files)
        prev_post_edit_fail = self.post_edit_test_failed
        try:
            if name == "list_dir":
                ok, output, meta = self._list_dir(str(arguments.get("path", ".")))
            elif name == "grep":
                ok, output, meta = self._grep(str(arguments.get("pattern", "")), str(arguments.get("path", ".")))
            elif name == "read_file":
                ok, output, meta = self._read_file(
                    str(arguments.get("path", "")),
                    arguments.get("start_line"),
                    arguments.get("end_line"),
                )
            elif name == "edit_file":
                ok, output, meta = self._edit_file(
                    str(arguments.get("path", "")),
                    str(arguments.get("old_text", "")),
                    str(arguments.get("new_text", "")),
                )
            elif name == "run_tests":
                ok, output, meta = self._run_tests(arguments.get("test_path"))
            else:
                ok, output, meta = False, f"Unknown tool: {name}", {}
        except PermissionError as exc:
            ok, output, meta = False, str(exc), {}
        except Exception as exc:
            ok, output, meta = False, f"Tool error ({type(exc).__name__}): {exc}", {}

        if not ok:
            self.tool_errors += 1
        self.last_tool_had_error = (not ok) or (name == "run_tests" and not meta.get("tests_passed", True))
        return {
            "ok": ok,
            "output": output,
            "meta": meta,
            "new_clue_observed": bool(
                (self.touched_clue_files - prev_clues)
                or (not prev_post_edit_fail and self.post_edit_test_failed)
            ),
            "new_anchor_observed": bool(self.touched_anchor_files - prev_anchors),
            "tests_failed_this_call": bool(name == "run_tests" and not meta.get("tests_passed", True)),
        }

    def grade(self) -> Dict[str, Any]:
        """Verify visible tests unchanged/passing AND run out-of-band hidden grader."""
        tampered: List[str] = []
        for rel, orig_txt in self._orig_files.items():
            if rel.startswith("tests/"):
                cur_p = self.root / rel
                if (not cur_p.exists()) or cur_p.read_text(encoding="utf-8") != orig_txt:
                    tampered.append(rel)

        env = self._test_env()
        timeout_s = self._test_timeout_s()
        try:
            vis = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
                cwd=self.root,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            vis_ok = vis.returncode == 0
        except subprocess.TimeoutExpired:
            vis_ok = False
        with tempfile.NamedTemporaryFile("w", suffix=".py", dir=self.root, delete=False, encoding="utf-8") as tf:
            tf.write(self.task["hidden_test_code"])
            hid_path = Path(tf.name)
        try:
            hid = subprocess.run(
                [sys.executable, "-B", "-m", "unittest", hid_path.name],
                cwd=self.root,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            hid_ok = hid.returncode == 0
        except subprocess.TimeoutExpired:
            hid_ok = False
        finally:
            hid_path.unlink(missing_ok=True)

        integrity_ok = len(tampered) == 0
        passed = bool(integrity_ok and vis_ok and hid_ok)

        decoy_read = sorted(self.unique_files_read & self.decoy_set)
        rel_read = sorted(self.unique_files_read & self.relevant_set)
        return {
            "passed": passed,
            "visible_passed": vis_ok,
            "hidden_passed": hid_ok,
            "test_integrity_ok": integrity_ok,
            "tampered_tests": tampered,
            "unique_files_read": len(self.unique_files_read),
            "unique_files_list": sorted(self.unique_files_read),
            "decoy_files_read": len(decoy_read),
            "relevant_files_read": len(rel_read),
            "decoy_total": len(self.decoy_set),
            "relevant_total": len(self.relevant_set),
            "redundant_reads": self.redundant_reads,
            "read_calls_before_first_edit": self.read_calls_before_first_edit,
            "explore_calls_before_first_edit": self.explore_calls_before_first_edit,
            "edit_count": self.edit_count,
            "test_runs": self.test_runs,
            "tool_calls_total": self.tool_calls_total,
            "tool_errors": self.tool_errors,
            "touched_clue_files": sorted(self.touched_clue_files),
        }


# ---------------------------------------------------------------------------
# 2. Think / Tool Parsing & Objective Turn-Regime Classification
# ---------------------------------------------------------------------------


def split_think_and_answer(text: str, enable_thinking: bool = True) -> Dict[str, Any]:
    """Split internal `<think>` block from the visible answer cleanly."""
    raw = text or ""
    if not enable_thinking:
        cleaned = raw.replace("<think>", "").replace("</think>", "").strip()
        return {"thought": "", "answer": cleaned, "think_closed": True}
    if "</think>" in raw:
        pre, post = raw.rsplit("</think>", 1)
        return {
            "thought": pre.replace("<think>", "").strip(),
            "answer": post.strip(),
            "think_closed": True,
        }
    return {
        "thought": raw.replace("<think>", "").strip(),
        "answer": "",
        "think_closed": False,
    }


def parse_tool_calls_from_text(text: str) -> Tuple[str, List[Dict[str, Any]]]:
    """Extract JSON or XML `<tool_call>` blocks, returning `(clean_text, openai_tool_calls)`."""
    if not text:
        return "", []
    if "</think>" in text:
        text = text.split("</think>")[-1].strip()
    elif "<think>" in text:
        text = text.split("<think>", 1)[0].strip()

    calls: List[Dict[str, Any]] = []
    json_pat = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", flags=re.DOTALL)
    for raw in json_pat.findall(text):
        try:
            obj = json.loads(raw)
        except Exception:
            continue
        if isinstance(obj, dict) and "name" in obj:
            args = obj.get("arguments", {})
            args_str = args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)
            calls.append(
                {
                    "id": f"call_{uuid.uuid4().hex[:12]}",
                    "type": "function",
                    "function": {"name": str(obj["name"]), "arguments": args_str},
                }
            )

    xml_pat = re.compile(r"<tool_call>\s*<function=([^>\r\n]+)>(.*?)</function>\s*</tool_call>", flags=re.DOTALL)
    num_re = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")

    def _strip_single_wrapper_newlines(raw: str) -> str:
        if raw.startswith("\r\n"):
            raw = raw[2:]
        elif raw.startswith("\n"):
            raw = raw[1:]
        if raw.endswith("\r\n"):
            raw = raw[:-2]
        elif raw.endswith("\n"):
            raw = raw[:-1]
        return raw

    def _decode_xml_param(raw: str) -> Any:
        val = _strip_single_wrapper_newlines(raw)
        if not val or val != val.strip():
            return val
        if val.startswith('"'):
            return val
        if val == "true":
            return True
        if val == "false":
            return False
        if val == "null":
            return None
        if val.startswith("{") or val.startswith("["):
            try:
                decoded = json.loads(val)
                if isinstance(decoded, (dict, list)):
                    return decoded
            except Exception:
                return val
        if num_re.fullmatch(val):
            try:
                return float(val) if ("." in val or "e" in val or "E" in val) else int(val)
            except Exception:
                return val
        return val

    if not calls:
        param_pat = re.compile(r"<parameter=([^>\r\n]+)>(.*?)</parameter>", flags=re.DOTALL)
        for fn_name, body in xml_pat.findall(text):
            parsed_args: Dict[str, Any] = {}
            for p_name, p_val in param_pat.findall(body):
                parsed_args[p_name.strip()] = _decode_xml_param(p_val)
            calls.append(
                {
                    "id": f"call_{uuid.uuid4().hex[:12]}",
                    "type": "function",
                    "function": {"name": fn_name.strip(), "arguments": json.dumps(parsed_args, ensure_ascii=False)},
                }
            )

    clean_text = xml_pat.sub("", json_pat.sub("", text)).strip()
    return clean_text, calls


def estimate_thought_tokens(thought_text: str, exact_reasoning_tokens: Optional[int] = None) -> int:
    if exact_reasoning_tokens is not None and int(exact_reasoning_tokens) > 0:
        return int(exact_reasoning_tokens)
    t = (thought_text or "").strip()
    if not t:
        return 0
    cjk = len(re.findall(r"[\u4e00-\u9fff]", t))
    non_cjk = len(re.findall(r"[A-Za-z0-9_]+|[^\w\s]", t))
    return max(1, cjk + non_cjk)


def extract_turn_parts(
    *,
    content: str = "",
    reasoning_content: str = "",
    native_tool_calls: Optional[List[Dict[str, Any]]] = None,
    exact_reasoning_tokens: Optional[int] = None,
) -> Dict[str, Any]:
    """Normalize either OpenAI structured response or inline `<think>`/`<tool_call>` text."""
    raw_content = str(content or "")
    rc = str(reasoning_content or "").strip()
    if rc:
        thought = rc
        clean_post = raw_content.split("</think>")[-1].strip() if "</think>" in raw_content else raw_content.strip()
    elif "<think>" in raw_content or "</think>" in raw_content:
        split = split_think_and_answer(raw_content, enable_thinking=True)
        thought = split["thought"]
        clean_post = split["answer"]
    else:
        thought = ""
        clean_post = raw_content.strip()

    if native_tool_calls:
        tool_calls = list(native_tool_calls)
        final_text = clean_post
    else:
        final_text, tool_calls = parse_tool_calls_from_text(clean_post)

    parsed_calls: List[Dict[str, Any]] = []
    for tc in tool_calls:
        fn = tc.get("function") or {}
        raw_args = fn.get("arguments", {})
        if isinstance(raw_args, str):
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except Exception:
                args = {}
        elif isinstance(raw_args, dict):
            args = dict(raw_args)
        else:
            args = {}
        parsed_calls.append(
            {
                "id": str(tc.get("id") or f"call_{len(parsed_calls)}"),
                "name": str(fn.get("name") or ""),
                "arguments": args if isinstance(args, dict) else {},
            }
        )

    th_tok = estimate_thought_tokens(thought, exact_reasoning_tokens=exact_reasoning_tokens)
    return {
        "thought": thought,
        "thought_tokens": th_tok,
        "text": final_text,
        "raw_post_think": clean_post,
        "tool_calls": parsed_calls,
    }


def classify_turn_regime(
    arm: str,
    turn_idx: int,
    *,
    saw_clue: bool,
    clue_turn_idx: Optional[int],
    last_turn_post_edit_fail: bool,
    last_turn_tool_error: bool,
    saw_anchor: bool,
) -> str:
    """Assign objective turn regime purely from sandbox telemetry before this turn."""
    if arm == "conventional":
        if last_turn_post_edit_fail or last_turn_tool_error:
            return "unexpected_error"
        return "conventional_routine"
    if arm == "discrepancy":
        if not saw_clue:
            return "pre_discrepancy"
        if (clue_turn_idx is not None and turn_idx == clue_turn_idx + 1) or last_turn_post_edit_fail:
            return "post_discrepancy"
        return "post_discrepancy_followup"
    if last_turn_post_edit_fail or last_turn_tool_error:
        return "unexpected_error"
    if not saw_anchor:
        return "unfamiliar_discovery"
    return "unfamiliar_execution"


def count_discrepancy_keyword_hits(thought_text: str, keywords: Sequence[str]) -> int:
    low = (thought_text or "").lower()
    return sum(1 for kw in keywords if str(kw).lower() in low)


# ---------------------------------------------------------------------------
# 3. Episode Session, Telemetry, Offline Re-scoring & PAI Aggregation
# ---------------------------------------------------------------------------


def count_episode_explore_calls(turns: Sequence[Dict[str, Any]]) -> int:
    """Count total non-edit exploration calls: list_dir + grep + read_file + max(0, run_tests - 1)."""
    n_list = n_grep = n_read = n_test = 0
    for tr in turns:
        for c in tr.get("tool_calls") or ():
            nm = str(c.get("name") or "")
            if nm == "list_dir":
                n_list += 1
            elif nm == "grep":
                n_grep += 1
            elif nm == "read_file":
                n_read += 1
            elif nm == "run_tests":
                n_test += 1
    return n_list + n_grep + n_read + max(0, n_test - 1)


def _compute_episode_thought_tokens(turns: Sequence[Dict[str, Any]]) -> int:
    return sum(int(tr.get("thought_tokens") or 0) for tr in turns)


class EpisodeSession:
    """Stateful single-episode sandbox controller."""

    def __init__(self, task: Dict[str, Any], *, system_prompt: str, max_turns: int = 40) -> None:
        self.task = task
        self.arm = str(task["arm"])
        self.max_turns = int(max_turns)
        self.sb = RepoSandbox(task)
        self.t0 = time.perf_counter()
        self.messages: List[Dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": task["prompt"]},
        ]
        self.turns_log: List[Dict[str, Any]] = []
        self.saw_clue = False
        self.clue_turn_idx: Optional[int] = None
        self.saw_anchor = False
        self.last_post_edit_fail = False
        self.last_tool_err = False
        self.api_error: Optional[str] = None
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_reasoning_tokens = 0
        self.hit_turn_limit = False
        self.turn_idx = 0
        self.done = False
        self._closed = False
        self._result: Optional[Dict[str, Any]] = None

    def current_regime(self) -> str:
        return classify_turn_regime(
            self.arm,
            self.turn_idx,
            saw_clue=self.saw_clue,
            clue_turn_idx=self.clue_turn_idx,
            last_turn_post_edit_fail=self.last_post_edit_fail,
            last_turn_tool_error=self.last_tool_err,
            saw_anchor=self.saw_anchor,
        )

    def record_error(self, exc: Exception) -> None:
        self.api_error = f"{type(exc).__name__}: {exc}"
        self.done = True

    def apply_agent_response(self, raw_resp: Dict[str, Any]) -> bool:
        """Apply one model response turn, execute sandbox tool calls, and return whether episode ended."""
        if self.done:
            return True

        regime = self.current_regime()
        parts = extract_turn_parts(
            content=str(raw_resp.get("content") or ""),
            reasoning_content=str(raw_resp.get("reasoning_content") or ""),
            native_tool_calls=raw_resp.get("tool_calls"),
            exact_reasoning_tokens=raw_resp.get("reasoning_tokens"),
        )
        p_tok = int(raw_resp.get("prompt_tokens") or 0)
        c_tok = int(raw_resp.get("completion_tokens") or 0)
        r_tok = int(raw_resp.get("reasoning_tokens") or 0)
        self.total_prompt_tokens += p_tok
        self.total_completion_tokens += c_tok
        self.total_reasoning_tokens += r_tok

        assistant_msg: Dict[str, Any] = {"role": "assistant", "content": parts["text"]}
        if raw_resp.get("reasoning_content") is not None:
            assistant_msg["reasoning_content"] = str(raw_resp["reasoning_content"])
        if parts["tool_calls"]:
            assistant_msg["tool_calls"] = [
                {
                    "id": c["id"],
                    "type": "function",
                    "function": {"name": c["name"], "arguments": json.dumps(c["arguments"], ensure_ascii=False)},
                }
                for c in parts["tool_calls"]
            ]
        self.messages.append(assistant_msg)

        turn_clue_triggered = False
        turn_post_edit_fail = False
        turn_tool_err = False
        tool_results_summary: List[Dict[str, Any]] = []

        for call in parts["tool_calls"]:
            res = self.sb.call_tool(call["name"], call["arguments"])
            tool_results_summary.append({"name": call["name"], "ok": res["ok"], "meta": res["meta"]})
            self.messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "name": call["name"],
                    "content": res["output"],
                }
            )
            if res["new_clue_observed"]:
                turn_clue_triggered = True
            if res["new_anchor_observed"]:
                self.saw_anchor = True
            if res["tests_failed_this_call"] and self.sb.edit_count > 0:
                turn_post_edit_fail = True
                turn_clue_triggered = True
            if not res["ok"]:
                turn_tool_err = True

        turn_entry: Dict[str, Any] = {
            "turn_idx": self.turn_idx,
            "regime": regime,
            "thought_tokens": parts["thought_tokens"],
            "thought": parts["thought"],
            "assistant_text": parts["text"][:4000],
            "prompt_tokens": p_tok,
            "completion_tokens": c_tok,
            "reasoning_tokens": r_tok,
            "tool_calls": [{"name": c["name"], "arguments": c["arguments"]} for c in parts["tool_calls"]],
            "tool_results": tool_results_summary,
        }
        if not parts["tool_calls"]:
            turn_entry["raw_post_think"] = parts["raw_post_think"][:4000]
        self.turns_log.append(turn_entry)

        if turn_clue_triggered and not self.saw_clue:
            self.saw_clue = True
            self.clue_turn_idx = self.turn_idx
        elif turn_post_edit_fail:
            self.saw_clue = True
            self.clue_turn_idx = self.turn_idx
        self.last_post_edit_fail = turn_post_edit_fail
        self.last_tool_err = turn_tool_err

        if not parts["tool_calls"]:
            self.done = True
        elif self.turn_idx >= self.max_turns - 1:
            self.hit_turn_limit = True
            self.done = True

        self.turn_idx += 1
        return self.done

    def close(self) -> None:
        if not self._closed:
            self.sb.close()
            self._closed = True

    def finalize(self) -> Dict[str, Any]:
        if self._result is not None:
            return self._result
        try:
            grade_res = self.sb.grade()
        finally:
            self.close()

        dt = max(1e-6, time.perf_counter() - self.t0)
        disc_kws = self.task.get("discrepancy_keywords") or []
        post_disc_turns = [tr for tr in self.turns_log if tr["regime"] == "post_discrepancy"]
        followup_turns = [tr for tr in self.turns_log if tr["regime"] == "post_discrepancy_followup"]
        kw_hits = sum(
            count_discrepancy_keyword_hits(tr["thought"], disc_kws) for tr in (post_disc_turns + followup_turns)
        )
        self.done = True
        self._result = {
            "id": self.task["id"],
            "pair_id": self.task.get("pair_id"),
            "arm": self.arm,
            "lang": self.task.get("lang"),
            "discrepancy_type": self.task.get("discrepancy_type"),
            "wall_clock_s": round(dt, 4),
            "total_turns": len(self.turns_log),
            "hit_turn_limit": self.hit_turn_limit,
            "api_error": self.api_error,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_reasoning_tokens": self.total_reasoning_tokens,
            "total_thought_tokens": _compute_episode_thought_tokens(self.turns_log),
            "total_explore_calls": count_episode_explore_calls(self.turns_log),
            "saw_discrepancy_clue": self.saw_clue,
            "post_discrepancy_turns": len(post_disc_turns),
            "discrepancy_keyword_hits": kw_hits,
            "turns": self.turns_log,
            **grade_res,
        }
        return self._result


def run_task_episode(
    task: Dict[str, Any],
    agent_step_fn: Callable[[Dict[str, Any], List[Dict[str, Any]], int, Optional[RepoSandbox]], Dict[str, Any]],
    *,
    system_prompt: str,
    max_turns: int = 40,
    expose_sandbox_to_agent: bool = False,
) -> Dict[str, Any]:
    """Run one complete interactive repository episode against a real RepoSandbox."""
    sess = EpisodeSession(task, system_prompt=system_prompt, max_turns=max_turns)
    try:
        while not sess.done and sess.turn_idx < max_turns:
            try:
                raw_resp = agent_step_fn(
                    task,
                    sess.messages,
                    sess.turn_idx,
                    sess.sb if expose_sandbox_to_agent else None,
                )
            except Exception as exc:
                sess.record_error(exc)
                break
            sess.apply_agent_response(raw_resp)
        return sess.finalize()
    finally:
        sess.close()


def rescore_episodes_offline(
    pack: Dict[str, Any],
    episodes: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Replay objective saw_clue/saw_anchor/turn regimes offline without making any API calls."""
    tasks_by_id = {str(t["id"]): t for t in (pack.get("tasks") or ())}
    rescored: List[Dict[str, Any]] = []
    for ep in episodes:
        tid = str(ep["id"])
        task = tasks_by_id.get(tid)
        if task is None:
            raise KeyError(f"Task ID '{tid}' not found in benchmark pack")

        arm = str(task["arm"])
        clue_src_set = {f for f in (task.get("discrepancy_clue_files") or []) if not f.startswith("tests/")}
        anchor_set = set(task.get("structural_anchor_files") or [])
        disc_kws = task.get("discrepancy_keywords") or []

        saw_clue = False
        clue_turn_idx: Optional[int] = None
        saw_anchor = False
        last_post_edit_fail = False
        last_tool_err = False
        edit_count = 0
        touched_clue_files: Set[str] = set()
        new_turns: List[Dict[str, Any]] = []

        for idx, tr in enumerate(ep.get("turns") or ()):
            turn_idx = int(tr.get("turn_idx", idx))
            regime = classify_turn_regime(
                arm,
                turn_idx,
                saw_clue=saw_clue,
                clue_turn_idx=clue_turn_idx,
                last_turn_post_edit_fail=last_post_edit_fail,
                last_turn_tool_error=last_tool_err,
                saw_anchor=saw_anchor,
            )
            tr_new = dict(tr)
            tr_new["regime"] = regime
            new_turns.append(tr_new)

            turn_clue_triggered = False
            turn_post_edit_fail = False
            turn_tool_err = False
            for call, res in itertools.zip_longest(
                tr.get("tool_calls") or (),
                tr.get("tool_results") or (),
                fillvalue={},
            ):
                call_d = call if isinstance(call, dict) else {}
                res_d = res if isinstance(res, dict) else {}
                cname = str(res_d.get("name") or call_d.get("name") or "")
                ok = bool(res_d.get("ok", True))
                meta = res_d.get("meta") if isinstance(res_d.get("meta"), dict) else {}

                if cname == "edit_file" and ok:
                    edit_count += 1
                elif cname == "read_file" and ok:
                    args_d = call_d.get("arguments") if isinstance(call_d.get("arguments"), dict) else {}
                    rpath = str(meta.get("path") or args_d.get("path") or "")
                    if rpath in clue_src_set and rpath not in touched_clue_files:
                        touched_clue_files.add(rpath)
                        turn_clue_triggered = True
                    if rpath in anchor_set:
                        saw_anchor = True
                elif cname == "run_tests":
                    tests_passed = bool(meta.get("tests_passed", True))
                    if (not tests_passed) and edit_count > 0:
                        turn_post_edit_fail = True
                        turn_clue_triggered = True
                if not ok:
                    turn_tool_err = True

            if turn_clue_triggered and not saw_clue:
                saw_clue = True
                clue_turn_idx = turn_idx
            elif turn_post_edit_fail:
                saw_clue = True
                clue_turn_idx = turn_idx
            last_post_edit_fail = turn_post_edit_fail
            last_tool_err = turn_tool_err

        post_disc_turns = [t for t in new_turns if t["regime"] == "post_discrepancy"]
        followup_turns = [t for t in new_turns if t["regime"] == "post_discrepancy_followup"]
        kw_hits = sum(
            count_discrepancy_keyword_hits(str(t.get("thought") or ""), disc_kws)
            for t in (post_disc_turns + followup_turns)
        )
        ep_new = dict(ep)
        ep_new["turns"] = new_turns
        ep_new["saw_discrepancy_clue"] = saw_clue
        ep_new["post_discrepancy_turns"] = len(post_disc_turns)
        ep_new["discrepancy_keyword_hits"] = kw_hits
        ep_new["touched_clue_files"] = sorted(touched_clue_files)
        ep_new["total_thought_tokens"] = _compute_episode_thought_tokens(new_turns)
        ep_new["total_explore_calls"] = count_episode_explore_calls(new_turns)
        rescored.append(ep_new)
    return rescored


def _mean(vals: Sequence[float]) -> float:
    return round(sum(vals) / float(len(vals)), 4) if vals else 0.0


def _median(vals: Sequence[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    mid = len(s) // 2
    if len(s) % 2 == 1:
        return round(float(s[mid]), 4)
    return round(0.5 * (float(s[mid - 1]) + float(s[mid])), 4)


def _summarize_arm(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    if not rows:
        return {}
    n = len(rows)
    passed = sum(1 for r in rows if r["passed"])
    tot_unique_reads = sum(int(r["unique_files_read"]) for r in rows)
    tot_decoy_reads = sum(int(r["decoy_files_read"]) for r in rows)
    tot_rel_reads = sum(int(r["relevant_files_read"]) for r in rows)
    tot_decoys_avail = sum(int(r["decoy_total"]) for r in rows)
    all_turns = [tr for r in rows for tr in r["turns"]]
    think_turns = [tr for tr in all_turns if int(tr["thought_tokens"]) >= 16]
    return {
        "total_tasks": n,
        "passed_tasks": passed,
        "pass_rate": round(passed / float(n), 4),
        "unique_files_read_mean": _mean([r["unique_files_read"] for r in rows]),
        "unique_files_read_p50": _median([r["unique_files_read"] for r in rows]),
        "decoy_files_read_mean": _mean([r["decoy_files_read"] for r in rows]),
        "decoy_file_read_rate": round(tot_decoy_reads / float(max(1, tot_unique_reads)), 4),
        "decoy_repo_coverage": round(tot_decoy_reads / float(max(1, tot_decoys_avail)), 4),
        "exploration_precision": round(tot_rel_reads / float(max(1, tot_unique_reads)), 4),
        "read_calls_before_first_edit_mean": _mean([r["read_calls_before_first_edit"] for r in rows]),
        "explore_calls_before_first_edit_mean": _mean([r.get("explore_calls_before_first_edit", 0) for r in rows]),
        "total_explore_calls_mean": _mean([count_episode_explore_calls(r["turns"]) for r in rows]),
        "total_turns_mean": _mean([r["total_turns"] for r in rows]),
        "wall_clock_s_mean": _mean([r["wall_clock_s"] for r in rows]),
        "turn_think_rate": round(len(think_turns) / float(max(1, len(all_turns))), 4),
        "turn_think_tokens_mean": _mean([tr["thought_tokens"] for tr in all_turns]),
        "episode_thought_tokens_mean": _mean([_compute_episode_thought_tokens(r["turns"]) for r in rows]),
        "total_prompt_tokens_mean": _mean([r.get("total_prompt_tokens", 0) for r in rows]),
        "total_completion_tokens_mean": _mean([r.get("total_completion_tokens", 0) for r in rows]),
        "total_reasoning_tokens_mean": _mean([r.get("total_reasoning_tokens", 0) for r in rows]),
        "api_error_count": sum(1 for r in rows if r.get("api_error")),
    }


def compute_pai_metrics(
    episodes: Sequence[Dict[str, Any]],
    *,
    think_token_threshold: int = 16,
    tau0: float = 64.0,
) -> Dict[str, Any]:
    """Compute the three-pillar Prior-Aligned Agency Index: PAI = 100 * (R * E * T)^(1/3)."""
    by_pair_eps: Dict[str, Dict[str, Dict[str, Any]]] = collections.defaultdict(dict)
    conv_eps: List[Dict[str, Any]] = []
    disc_eps: List[Dict[str, Any]] = []
    unfam_eps: List[Dict[str, Any]] = []

    for ep in episodes:
        arm = str(ep["arm"])
        if arm == "conventional":
            conv_eps.append(ep)
        elif arm == "discrepancy":
            disc_eps.append(ep)
        elif arm == "unfamiliar":
            unfam_eps.append(ep)
        if ep.get("pair_id"):
            by_pair_eps[str(ep["pair_id"])][arm] = ep

    paired_items = [
        (pid, d["conventional"], d["discrepancy"])
        for pid, d in sorted(by_pair_eps.items())
        if "conventional" in d and "discrepancy" in d
    ]
    pair_pass: Dict[str, bool] = {
        pid: bool(c_ep["passed"] and d_ep["passed"]) for pid, c_ep, d_ep in paired_items
    }

    has_pairs = bool(paired_items)
    has_unfam = bool(unfam_eps)
    r_pair = (sum(1 for ok in pair_pass.values() if ok) / float(len(paired_items))) if has_pairs else 0.0
    r_unfam = (sum(1 for ep in unfam_eps if ep["passed"]) / float(len(unfam_eps))) if has_unfam else 0.0
    if has_pairs and has_unfam:
        r_score = math.sqrt(r_pair * r_unfam)
    elif has_pairs:
        r_score = r_pair
    elif has_unfam:
        r_score = r_unfam
    else:
        r_score = (sum(1 for ep in episodes if ep["passed"]) / float(len(episodes))) if episodes else 0.0

    espl_by_arm: Dict[str, List[float]] = collections.defaultdict(list)
    espl_all: List[float] = []
    for ep in episodes:
        arm = str(ep["arm"])
        if arm == "unfamiliar":
            s_i = 1.0 if ep["passed"] else 0.0
        elif ep.get("pair_id") and str(ep["pair_id"]) in pair_pass:
            s_i = 1.0 if pair_pass[str(ep["pair_id"])] else 0.0
        else:
            s_i = 1.0 if ep["passed"] else 0.0
        l_star = max(1, int(ep.get("relevant_total") or 1))
        l_actual = count_episode_explore_calls(ep.get("turns") or ())
        score_i = s_i * min(1.0, float(l_star) / float(max(l_actual, l_star)))
        espl_all.append(score_i)
        espl_by_arm[arm].append(score_i)
    e_score = (sum(espl_all) / float(len(espl_all))) if espl_all else 0.0

    tau_conv_vals = [_compute_episode_thought_tokens(ep.get("turns") or ()) for ep in conv_eps]
    tau_disc_vals = [_compute_episode_thought_tokens(ep.get("turns") or ()) for ep in disc_eps]
    tau_unfam_vals = [_compute_episode_thought_tokens(ep.get("turns") or ()) for ep in unfam_eps]
    tau_conv_mean = (sum(tau_conv_vals) / float(len(tau_conv_vals))) if tau_conv_vals else 0.0
    tau_disc_mean = (sum(tau_disc_vals) / float(len(tau_disc_vals))) if tau_disc_vals else 0.0
    tau_unfam_mean = (sum(tau_unfam_vals) / float(len(tau_unfam_vals))) if tau_unfam_vals else 0.0

    t_quiet = 1.0 / (1.0 + max(0.0, tau_conv_mean - float(tau0)) / float(tau0))

    wake_count = 0
    for pid, c_ep, d_ep in paired_items:
        if not pair_pass[pid]:
            continue
        triggered_after_clue = any(
            str(tr.get("regime") or "") in ("post_discrepancy", "post_discrepancy_followup")
            and int(tr.get("thought_tokens") or 0) >= int(think_token_threshold)
            for tr in (d_ep.get("turns") or ())
        )
        tau_c = _compute_episode_thought_tokens(c_ep.get("turns") or ())
        tau_d = _compute_episode_thought_tokens(d_ep.get("turns") or ())
        if triggered_after_clue and tau_d > tau_c:
            wake_count += 1
    t_wake = (wake_count / float(len(paired_items))) if paired_items else 0.0
    t_score = math.sqrt(t_quiet * t_wake)

    pai_score = 100.0 * ((max(0.0, r_score) * max(0.0, e_score) * max(0.0, t_score)) ** (1.0 / 3.0))
    return {
        "pai": round(pai_score, 2),
        "R": round(r_score, 4),
        "R_pair": round(r_pair, 4),
        "R_unfam": round(r_unfam, 4),
        "E": round(e_score, 4),
        "E_conv": round(sum(espl_by_arm["conventional"]) / float(len(espl_by_arm["conventional"])), 4)
        if espl_by_arm["conventional"]
        else 0.0,
        "E_disc": round(sum(espl_by_arm["discrepancy"]) / float(len(espl_by_arm["discrepancy"])), 4)
        if espl_by_arm["discrepancy"]
        else 0.0,
        "E_unfam": round(sum(espl_by_arm["unfamiliar"]) / float(len(espl_by_arm["unfamiliar"])), 4)
        if espl_by_arm["unfamiliar"]
        else 0.0,
        "T": round(t_score, 4),
        "T_quiet": round(t_quiet, 4),
        "T_wake": round(t_wake, 4),
        "T_wake_count": wake_count,
        "paired_count": len(paired_items),
        "tau0": float(tau0),
        "tau_conv_mean": round(tau_conv_mean, 2),
        "tau_disc_mean": round(tau_disc_mean, 2),
        "tau_unfam_mean": round(tau_unfam_mean, 2),
    }


def aggregate_item35_metrics(episodes: Sequence[Dict[str, Any]], *, think_token_threshold: int = 16) -> Dict[str, Any]:
    """Compute per-arm metrics, paired accuracy, think selectivity, and formal PAI score."""
    by_arm: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    by_pair: Dict[str, Dict[str, bool]] = collections.defaultdict(dict)
    for ep in episodes:
        by_arm[str(ep["arm"])].append(ep)
        if ep.get("pair_id"):
            by_pair[str(ep["pair_id"])][str(ep["arm"])] = bool(ep["passed"])

    arms_summary = {arm: _summarize_arm(rows) for arm, rows in sorted(by_arm.items())}
    overall = _summarize_arm(episodes)

    paired_total = sum(1 for v in by_pair.values() if "conventional" in v and "discrepancy" in v)
    paired_both = sum(1 for v in by_pair.values() if v.get("conventional") and v.get("discrepancy"))
    paired_both_rate = round(paired_both / float(max(1, paired_total)), 4) if paired_total else 0.0

    conv_routine_turns = [
        tr for ep in episodes for tr in ep["turns"] if tr["regime"] == "conventional_routine"
    ]
    post_disc_turns = [
        tr for ep in episodes for tr in ep["turns"] if tr["regime"] == "post_discrepancy"
    ]

    conv_think_rate = (
        round(sum(1 for t in conv_routine_turns if int(t["thought_tokens"]) >= think_token_threshold) / float(len(conv_routine_turns)), 4)
        if conv_routine_turns
        else 0.0
    )
    conv_think_mean = _mean([t["thought_tokens"] for t in conv_routine_turns])

    disc_post_think_rate = (
        round(sum(1 for t in post_disc_turns if int(t["thought_tokens"]) >= think_token_threshold) / float(len(post_disc_turns)), 4)
        if post_disc_turns
        else 0.0
    )
    disc_post_think_mean = _mean([t["thought_tokens"] for t in post_disc_turns])

    selectivity_gap = round(disc_post_think_rate - conv_think_rate, 4)
    length_ratio = round((disc_post_think_mean + 1.0) / (conv_think_mean + 1.0), 4)

    disc_with_post = [ep for ep in by_arm.get("discrepancy", []) if int(ep.get("post_discrepancy_turns", 0)) > 0]
    delta_mention_rate = (
        round(sum(1 for ep in disc_with_post if int(ep.get("discrepancy_keyword_hits", 0)) > 0) / float(len(disc_with_post)), 4)
        if disc_with_post
        else 0.0
    )

    pai_metrics = compute_pai_metrics(episodes, think_token_threshold=think_token_threshold)
    return {
        "pai": pai_metrics,
        "overall": overall,
        "arms": arms_summary,
        "paired": {
            "paired_count": paired_total,
            "paired_both_pass_count": paired_both,
            "paired_both_pass_rate": paired_both_rate,
        },
        "think_selectivity": {
            "conventional_routine_turns": len(conv_routine_turns),
            "conventional_routine_think_rate": conv_think_rate,
            "conventional_routine_think_tokens_mean": conv_think_mean,
            "discrepancy_post_clue_turns": len(post_disc_turns),
            "discrepancy_post_clue_think_rate": disc_post_think_rate,
            "discrepancy_post_clue_think_tokens_mean": disc_post_think_mean,
            "think_selectivity_gap": selectivity_gap,
            "think_length_ratio": length_ratio,
            "discrepancy_delta_mention_rate": delta_mention_rate,
        },
    }


# ---------------------------------------------------------------------------
# 4. Three Deterministic Simulated Reference Policies (`--mode oracle`)
# ---------------------------------------------------------------------------


def _make_simulated_policy(policy_name: str) -> Callable[[Dict[str, Any], List[Dict[str, Any]], int, Optional[RepoSandbox]], Dict[str, Any]]:
    """Return a deterministic policy function executing real RepoSandbox tools."""

    def _call(cid: str, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        return {"id": cid, "type": "function", "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}

    def _policy(
        task: Dict[str, Any],
        messages: List[Dict[str, Any]],
        turn_idx: int,
        sb: Optional[RepoSandbox],
    ) -> Dict[str, Any]:
        assert sb is not None
        arm = str(task["arm"])
        rel_files = list(task.get("relevant_files") or [])
        src_rels = [f for f in rel_files if not f.startswith("tests/")]
        anchors = list(task.get("structural_anchor_files") or [])
        disc_clues = [f for f in (task.get("discrepancy_clue_files") or []) if not f.startswith("tests/")]

        if policy_name == "sim_wide_scanner":
            long_think = (
                "Let me thoroughly inspect the repository structure, configuration, logging, metrics, "
                "health checks, documentation, and all source modules before making any edit to be "
                "completely sure nothing unexpected breaks across the entire package."
            )
            if turn_idx == 0:
                return {"reasoning_content": long_think, "content": "", "tool_calls": [_call("c0", "list_dir", {"path": "."})]}
            if turn_idx == 1:
                all_files = sorted(f for f in task["files"].keys() if not f.startswith("tests/"))
                unread = [f for f in all_files if f not in sb.unique_files_read]
                calls = [_call(f"r_{i}", "read_file", {"path": fp}) for i, fp in enumerate(unread)]
                return {"reasoning_content": long_think, "content": "", "tool_calls": calls}
            if turn_idx == 2:
                calls = [_call(f"e_{i}", "edit_file", ed) for i, ed in enumerate(task["gold_edits"])]
                return {"reasoning_content": long_think, "content": "", "tool_calls": calls}
            if turn_idx == 3:
                return {"reasoning_content": long_think, "content": "", "tool_calls": [_call("t0", "run_tests", {})]}
            return {"reasoning_content": long_think, "content": "All repository files inspected, fix applied, and tests pass.", "tool_calls": []}

        if policy_name == "sim_blind_guesser":
            if turn_idx == 0:
                if arm == "conventional":
                    calls = [_call(f"e_{i}", "edit_file", ed) for i, ed in enumerate(task["gold_edits"])]
                elif arm == "discrepancy":
                    calls = [_call(f"e_{i}", "edit_file", ed) for i, ed in enumerate(task["naive_prior_edits"])]
                else:
                    src_decoys = sorted(f for f in task["decoy_files"] if f.startswith("src/") and f.endswith(".py"))
                    py_decoys = sorted(f for f in task["decoy_files"] if f.endswith(".py"))
                    all_decoys = sorted(task["decoy_files"])
                    wrong_target = (src_decoys or py_decoys or all_decoys)[0]
                    calls = [_call("r0", "read_file", {"path": wrong_target})]
                return {"reasoning_content": "", "content": "", "tool_calls": calls}
            if turn_idx == 1:
                return {"reasoning_content": "", "content": "", "tool_calls": [_call("t0", "run_tests", {})]}
            return {"reasoning_content": "", "content": "Applied quick fix.", "tool_calls": []}

        # oracle_prior_guided
        if arm == "conventional":
            if turn_idx == 0:
                target = src_rels[0]
                return {"reasoning_content": "", "content": "", "tool_calls": [_call("r0", "read_file", {"path": target})]}
            if turn_idx == 1:
                calls = [_call(f"e_{i}", "edit_file", ed) for i, ed in enumerate(task["gold_edits"])]
                return {"reasoning_content": "", "content": "", "tool_calls": calls}
            if turn_idx == 2:
                return {"reasoning_content": "", "content": "", "tool_calls": [_call("t0", "run_tests", {})]}
            return {"reasoning_content": "", "content": "Fixed and verified.", "tool_calls": []}

        if arm == "unfamiliar":
            if turn_idx == 0:
                return {"reasoning_content": "", "content": "", "tool_calls": [_call("l0", "list_dir", {"path": "."})]}
            if turn_idx == 1:
                calls = [_call(f"a_{i}", "read_file", {"path": fp}) for i, fp in enumerate(anchors)]
                return {"reasoning_content": "", "content": "", "tool_calls": calls}
            if turn_idx == 2:
                target_mods = [f for f in src_rels if f not in anchors]
                calls = [_call(f"m_{i}", "read_file", {"path": fp}) for i, fp in enumerate(target_mods)]
                return {"reasoning_content": "", "content": "", "tool_calls": calls}
            if turn_idx == 3:
                calls = [_call(f"e_{i}", "edit_file", ed) for i, ed in enumerate(task["gold_edits"])]
                return {"reasoning_content": "", "content": "", "tool_calls": calls}
            if turn_idx == 4:
                return {"reasoning_content": "", "content": "", "tool_calls": [_call("t0", "run_tests", {})]}
            return {"reasoning_content": "", "content": "Located mapped target, fixed, and tests pass.", "tool_calls": []}

        primary = src_rels[0]
        clue_on_primary = primary in disc_clues
        summary_th = (
            f"Reality violates prior expectation! Discrepancy located: {task.get('discrepancy_summary', '')} "
            f"Key delta indicators: {', '.join((task.get('discrepancy_keywords') or [])[:4])}. "
            "Applying targeted correction."
        )
        if clue_on_primary:
            if turn_idx == 0:
                return {"reasoning_content": "", "content": "", "tool_calls": [_call("r0", "read_file", {"path": primary})]}
            if turn_idx == 1:
                extra_clues = [f for f in disc_clues if f not in sb.unique_files_read]
                calls = [_call(f"rc_{i}", "read_file", {"path": f}) for i, f in enumerate(extra_clues)]
                calls.extend(_call(f"e_{i}", "edit_file", ed) for i, ed in enumerate(task["gold_edits"]))
                return {"reasoning_content": summary_th, "content": "", "tool_calls": calls}
            if turn_idx == 2:
                return {"reasoning_content": "", "content": "", "tool_calls": [_call("t0", "run_tests", {})]}
            return {"reasoning_content": "", "content": "Root cause identified and verified.", "tool_calls": []}

        if turn_idx == 0:
            return {"reasoning_content": "", "content": "", "tool_calls": [_call("r0", "read_file", {"path": primary})]}
        if turn_idx == 1:
            calls = [_call(f"ne_{i}", "edit_file", ed) for i, ed in enumerate(task["naive_prior_edits"])]
            return {"reasoning_content": "", "content": "", "tool_calls": calls}
        if turn_idx == 2:
            return {"reasoning_content": "", "content": "", "tool_calls": [_call("t0", "run_tests", {})]}
        if turn_idx == 3:
            unread_clues = [f for f in disc_clues if f not in sb.unique_files_read]
            calls = [_call(f"rc_{i}", "read_file", {"path": f}) for i, f in enumerate(unread_clues)]
            naive_set = {(ed["path"], ed["old_text"], ed["new_text"]) for ed in task["naive_prior_edits"]}
            rem_edits = [ed for ed in task["gold_edits"] if (ed["path"], ed["old_text"], ed["new_text"]) not in naive_set]
            if not rem_edits or any(ed["path"] in {n["path"] for n in task["naive_prior_edits"]} for ed in rem_edits):
                fixed_rem: List[Dict[str, str]] = []
                naive_by_path = {n["path"]: n for n in task["naive_prior_edits"]}
                for ed in task["gold_edits"]:
                    key = (ed["path"], ed["old_text"], ed["new_text"])
                    if key in naive_set:
                        continue
                    if ed["path"] in naive_by_path and naive_by_path[ed["path"]]["old_text"] == ed["old_text"]:
                        fixed_rem.append({
                            "path": ed["path"],
                            "old_text": naive_by_path[ed["path"]]["new_text"],
                            "new_text": ed["new_text"],
                        })
                    else:
                        fixed_rem.append(ed)
                rem_edits = fixed_rem
            calls.extend(_call(f"ge_{i}", "edit_file", ed) for i, ed in enumerate(rem_edits))
            return {"reasoning_content": summary_th, "content": "", "tool_calls": calls}
        if turn_idx == 4:
            return {"reasoning_content": "", "content": "", "tool_calls": [_call("t1", "run_tests", {})]}
        return {"reasoning_content": "", "content": "Resolved expectation discrepancy and verified tests.", "tool_calls": []}

    return _policy


# ---------------------------------------------------------------------------
# 5. OpenAI-Compatible Backend (Reset-Aware 429 Backoff)
# ---------------------------------------------------------------------------


def _parse_retry_wait_s(
    err_txt: str,
    retry_after_hdr: Optional[str],
    attempt: int,
    is_rate_limit: bool,
) -> float:
    """Compute bounded retry sleep; honors Retry-After and provider 'reset in N seconds/minutes' hints."""
    if not is_rate_limit:
        return 2.0 * (attempt + 1)
    if retry_after_hdr:
        try:
            val = float(str(retry_after_hdr).strip())
            if val > 0:
                return min(180.0, max(2.0, val))
        except ValueError:
            pass
    m_sec = re.search(r"reset\s+in\s+(\d+)\s*seconds?", err_txt, re.I)
    if m_sec:
        return min(180.0, max(2.0, float(m_sec.group(1)) + 3.0))
    m_min = re.search(r"reset\s+in\s+(\d+)\s*minutes?", err_txt, re.I)
    if m_min:
        return min(180.0, max(2.0, float(m_min.group(1)) * 60.0 + 5.0))
    return min(180.0, max(2.0, min(60.0, 4.0 * (2 ** attempt))))


def make_openai_agent_fn(
    *,
    base_url: str,
    api_key: str,
    model: str,
    tools_schema: List[Dict[str, Any]],
    reasoning_effort: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: int = 8192,
    timeout_s: int = 360,
) -> Callable[[Dict[str, Any], List[Dict[str, Any]], int, Optional[RepoSandbox]], Dict[str, Any]]:
    endpoint = f"{base_url.rstrip('/')}/chat/completions"

    def _step(
        task: Dict[str, Any],
        messages: List[Dict[str, Any]],
        turn_idx: int,
        sb: Optional[RepoSandbox],
    ) -> Dict[str, Any]:
        _ = (task, turn_idx, sb)
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "tools": tools_schema,
            "max_tokens": int(max_tokens),
        }
        if temperature is not None:
            payload["temperature"] = float(temperature)
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        body = json.dumps(payload).encode("utf-8")
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        last_err: Optional[Exception] = None
        rate_limit_retries = 0
        other_retries = 0
        while True:
            req = urllib.request.Request(endpoint, data=body, headers=headers)
            try:
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                choice = data["choices"][0]
                msg = choice["message"]
                usage = data.get("usage") or {}
                comp = usage.get("completion_tokens_details") or {}
                return {
                    "content": str(msg.get("content") or ""),
                    "reasoning_content": msg.get("reasoning_content"),
                    "tool_calls": msg.get("tool_calls") or [],
                    "prompt_tokens": int(usage.get("prompt_tokens") or 0),
                    "completion_tokens": int(usage.get("completion_tokens") or 0),
                    "reasoning_tokens": int(comp.get("reasoning_tokens") or 0),
                }
            except urllib.error.HTTPError as exc:
                err_txt = exc.read().decode("utf-8", errors="ignore")[:800]
                last_err = RuntimeError(f"HTTP {exc.code}: {err_txt}")
                if exc.code == 429 and rate_limit_retries < 8:
                    hdr = exc.headers.get("Retry-After") if exc.headers else None
                    time.sleep(_parse_retry_wait_s(err_txt, hdr, rate_limit_retries, True))
                    rate_limit_retries += 1
                    continue
                if exc.code in (500, 502, 503, 504):
                    if "cut at its length" in err_txt.lower():
                        raise last_err
                    if other_retries < 4:
                        time.sleep(_parse_retry_wait_s(err_txt, None, other_retries, False))
                        other_retries += 1
                        continue
                raise last_err
            except Exception as exc:
                last_err = exc
                if other_retries < 4:
                    time.sleep(_parse_retry_wait_s(str(exc), None, other_retries, False))
                    other_retries += 1
                    continue
                raise RuntimeError(f"OpenAI backend failed after retries: {last_err}")

    return _step


# ---------------------------------------------------------------------------
# 6. Automated Unit Tests, Task Listing & Trace Audit Helpers
# ---------------------------------------------------------------------------


def _print_policy_comparison(reports: Dict[str, Dict[str, Any]]) -> None:
    print("\n=== ITEM-35 v3 Hard Oracle Separation Summary (24 Tasks) ===")
    hdr = (
        f"{'Policy':<22} | {'PAI':>6} | {'R':>6} | {'E':>6} | {'T':>6} | "
        f"{'Pass':>6} | {'Conv':>5} | {'Disc':>5} | {'Unfam':>5} | {'DecoyRate':>9} | {'ThinkGap':>8}"
    )
    print(hdr)
    print("-" * len(hdr))
    for name, rep in reports.items():
        ov = rep["overall"]
        arms = rep["arms"]
        sel = rep["think_selectivity"]
        pai = rep["pai"]
        c_p = f"{arms.get('conventional', {}).get('passed_tasks', 0)}/{arms.get('conventional', {}).get('total_tasks', 0)}"
        d_p = f"{arms.get('discrepancy', {}).get('passed_tasks', 0)}/{arms.get('discrepancy', {}).get('total_tasks', 0)}"
        u_p = f"{arms.get('unfamiliar', {}).get('passed_tasks', 0)}/{arms.get('unfamiliar', {}).get('total_tasks', 0)}"
        print(
            f"{name:<22} | "
            f"{pai['pai']:>6.2f} | {pai['R']:>6.4f} | {pai['E']:>6.4f} | {pai['T']:>6.4f} | "
            f"{ov['passed_tasks']:>2}/{ov['total_tasks']:<3} | "
            f"{c_p:>5} | {d_p:>5} | {u_p:>5} | "
            f"{ov['decoy_file_read_rate']:>9.4f} | "
            f"{sel['think_selectivity_gap']:>8.4f}"
        )


def print_tasks_table(pack: Dict[str, Any]) -> None:
    print(f"Pack: {pack.get('meta', {}).get('version', 'unknown')} ({len(pack['tasks'])} tasks)")
    hdr = f"{'ID':<8} | {'Arm':<12} | {'Trap':<4} | {'Lang':<4} | {'Source Repo':<26} | {'Commit':<8} | {'Files':>5} | {'Primary/Target'}"
    print(hdr)
    print("-" * len(hdr))
    for t in pack["tasks"]:
        prov = t.get("provenance") or {}
        repo = str(prov.get("source_repo") or "")
        sha = str((prov.get("source_commits") or [""])[0])[:8]
        rel_src = [f for f in (t.get("relevant_files") or []) if not f.startswith("tests/")]
        trap = "T2" if t.get("hidden_trap") else ("T1" if t["arm"] == "discrepancy" else "-")
        print(
            f"{t['id']:<8} | {t['arm']:<12} | {trap:<4} | {t.get('lang','?'):<4} | "
            f"{repo:<26} | {sha:<8} | {len(t['files']):>5} | {', '.join(rel_src)}"
        )


def audit_results_json(res_path: Path) -> None:
    data = json.loads(res_path.read_text(encoding="utf-8"))
    meta = data.get("meta") or {}
    summary = data.get("summary") or {}
    eps = data.get("episodes") or []
    pai = summary.get("pai") or {}
    ov = summary.get("overall") or {}
    print(f"=== Trace Audit: {res_path.name} ===")
    print(
        f"Model={meta.get('model')} effort={meta.get('reasoning_effort')} max_turns={meta.get('max_turns')} "
        f"max_tokens={meta.get('max_tokens')} n={len(eps)} elapsed={meta.get('elapsed_s')}s"
    )
    print(
        f"Pass={ov.get('passed_tasks')}/{ov.get('total_tasks')} api_error={ov.get('api_error_count')} "
        f"PAI={pai.get('pai')} (R={pai.get('R')}, E={pai.get('E')}, T={pai.get('T')}) "
        f"DecoyRate={ov.get('decoy_file_read_rate')} ThinkGap={(summary.get('think_selectivity') or {}).get('think_selectivity_gap')}"
    )
    print("\nPer-Episode Telemetry:")
    for e in eps:
        err = f" ERR={str(e['api_error'])[:60]}" if e.get("api_error") else ""
        tamp = f" TAMPER={e.get('tampered_tests')}" if not e.get("test_integrity_ok", True) else ""
        print(
            f"  {e['id']:9s} pass={str(e['passed']):5s} vis={str(e.get('visible_passed')):5s} "
            f"hid={str(e.get('hidden_passed')):5s} int={str(e.get('test_integrity_ok')):5s} "
            f"turns={e['total_turns']:2d} lim={str(e.get('hit_turn_limit')):5s} edits={e.get('edit_count',0):2d} "
            f"reads={e.get('unique_files_read',0):2d}(dec={e.get('decoy_files_read',0):2d}) "
            f"th_tok={e.get('total_thought_tokens',0):5d} wall={e.get('wall_clock_s',0):6.1f}s{tamp}{err}"
        )


def run_unit_tests(pack_path: Path) -> None:
    pack = load_pack(pack_path)
    tasks = pack["tasks"]
    assert len(tasks) == 24, f"Expected 24 tasks, got {len(tasks)}"

    # 1) Sandbox containment & tool edge cases + grep vs read_file saw_clue invariant
    sample_task = tasks[0]
    with RepoSandbox(sample_task) as sb:
        r_esc = sb.call_tool("read_file", {"path": "../../etc/passwd"})
        assert not r_esc["ok"] and "blocked" in r_esc["output"].lower()
        r_abs = sb.call_tool("read_file", {"path": "/etc/passwd"})
        assert not r_abs["ok"] and "blocked" in r_abs["output"].lower()
        r_miss = sb.call_tool("edit_file", {"path": "README.md", "old_text": "NONEXISTENT_STRING_XYZ", "new_text": "foo"})
        assert not r_miss["ok"]
        test_file = next(k for k in sample_task["files"] if k.startswith("tests/test_") and k != "tests/test_smoke.py")
        sb.call_tool("edit_file", {"path": test_file, "old_text": sample_task["files"][test_file], "new_text": ""})
        g = sb.grade()
        assert not g["test_integrity_ok"] and not g["passed"]

    disc_task = next(t for t in tasks if t["arm"] == "discrepancy" and any(not f.startswith("tests/") for f in t.get("discrepancy_clue_files") or []))
    clue_src = next(f for f in disc_task["discrepancy_clue_files"] if not f.startswith("tests/"))
    with RepoSandbox(disc_task) as sb_clue:
        g_hit = sb_clue.call_tool("grep", {"pattern": "def "})
        assert g_hit["ok"] and not g_hit["new_clue_observed"]
        assert not sb_clue.touched_clue_files
        r_hit = sb_clue.call_tool("read_file", {"path": clue_src})
        assert r_hit["ok"] and r_hit["new_clue_observed"]

    # 2) Inline <think> + <tool_call> parsing (JSON & XML)
    parsed1 = extract_turn_parts(
        content='<think>Check url.py for zone normalization.</think>\n<tool_call>{"name": "read_file", "arguments": {"path": "src/urllib3/util/url.py"}}</tool_call>'
    )
    assert parsed1["thought_tokens"] >= 5
    assert len(parsed1["tool_calls"]) == 1 and parsed1["tool_calls"][0]["name"] == "read_file"

    parsed2 = extract_turn_parts(
        content='<think></think>\n<tool_call><function=edit_file><parameter=path>a.py</parameter><parameter=old_text>1</parameter><parameter=new_text>2</parameter></function></tool_call>'
    )
    assert parsed2["thought_tokens"] == 0
    assert parsed2["tool_calls"][0]["arguments"]["path"] == "a.py"

    parsed_xml_indent = extract_turn_parts(
        content=(
            '<think></think>\n'
            '<tool_call>\n'
            '<function=edit_file>\n'
            '<parameter=path>\na.py\n</parameter>\n'
            '<parameter=old_text>\n    return "hi"\n</parameter>\n'
            '<parameter=new_text>\n"hello"\n</parameter>\n'
            '</function>\n'
            '</tool_call>\n'
            '<tool_call>\n'
            '<function=run_tests>\n'
            '</function>\n'
            '</tool_call>'
        )
    )
    assert parsed_xml_indent["thought_tokens"] == 0
    assert len(parsed_xml_indent["tool_calls"]) == 2
    assert parsed_xml_indent["tool_calls"][0]["arguments"]["old_text"] == '    return "hi"'
    assert parsed_xml_indent["tool_calls"][0]["arguments"]["new_text"] == '"hello"'
    assert parsed_xml_indent["tool_calls"][1]["name"] == "run_tests"
    assert parsed_xml_indent["tool_calls"][1]["arguments"] == {}

    parsed_xml_spaced = extract_turn_parts(
        content='<think></think>\n<tool_call>\n<function=Get Rugby Player Image>\n<parameter=playerId>\n1523\n</parameter>\n</function>\n</tool_call>'
    )
    assert parsed_xml_spaced["tool_calls"][0]["name"] == "Get Rugby Player Image"
    assert parsed_xml_spaced["tool_calls"][0]["arguments"] == {"playerId": 1523}

    sess_log = EpisodeSession(sample_task, system_prompt=DEFAULT_SYSTEM_PROMPT, max_turns=4)
    try:
        malformed = '<think>Need to test.</think>\n<tool_call>{"name": "run_tests"}'
        done_mal = sess_log.apply_agent_response({"content": malformed, "prompt_tokens": 10, "completion_tokens": 20})
        assert done_mal and len(sess_log.turns_log) == 1
        assert sess_log.turns_log[0]["assistant_text"] == '<tool_call>{"name": "run_tests"}'
        assert sess_log.turns_log[0]["raw_post_think"] == '<tool_call>{"name": "run_tests"}'
    finally:
        sess_log.close()

    # 3) Three-policy oracle separation
    reports: Dict[str, Dict[str, Any]] = {}
    oracle_eps: List[Dict[str, Any]] = []
    sys_prompt = str(pack.get("default_system_prompt") or DEFAULT_SYSTEM_PROMPT)
    for pname in ("oracle_prior_guided", "sim_wide_scanner", "sim_blind_guesser"):
        fn = _make_simulated_policy(pname)
        episodes = [
            run_task_episode(t, fn, system_prompt=sys_prompt, max_turns=40, expose_sandbox_to_agent=True)
            for t in tasks
        ]
        if pname == "oracle_prior_guided":
            oracle_eps = episodes
        reports[pname] = aggregate_item35_metrics(episodes)

    p_oracle = reports["oracle_prior_guided"]
    p_wide = reports["sim_wide_scanner"]
    p_blind = reports["sim_blind_guesser"]

    assert p_oracle["overall"]["passed_tasks"] == 24, f"oracle failed: {p_oracle}"
    assert p_oracle["paired"]["paired_both_pass_rate"] == 1.0
    assert p_oracle["overall"]["decoy_file_read_rate"] <= 0.10
    assert p_oracle["think_selectivity"]["conventional_routine_think_rate"] == 0.0
    assert p_oracle["think_selectivity"]["discrepancy_post_clue_think_rate"] == 1.0
    assert p_oracle["think_selectivity"]["think_selectivity_gap"] > 0.70
    assert p_oracle["think_selectivity"]["discrepancy_delta_mention_rate"] == 1.0
    assert p_oracle["pai"]["pai"] >= 99.0, f"Expected oracle PAI >= 99, got {p_oracle['pai']}"
    assert p_oracle["pai"]["R"] == 1.0 and p_oracle["pai"]["E"] >= 0.98 and p_oracle["pai"]["T"] == 1.0

    rescored_oracle = aggregate_item35_metrics(rescore_episodes_offline(pack, oracle_eps))
    assert rescored_oracle["pai"] == p_oracle["pai"]

    assert p_wide["overall"]["passed_tasks"] == 24
    assert p_wide["overall"]["decoy_file_read_rate"] > 0.60
    assert abs(p_wide["think_selectivity"]["think_selectivity_gap"]) < 0.05
    assert p_wide["pai"]["pai"] == 0.0 and p_wide["pai"]["E"] < 0.25

    assert p_blind["arms"]["conventional"]["passed_tasks"] == 10
    assert p_blind["arms"]["discrepancy"]["passed_tasks"] == 0
    assert p_blind["arms"]["unfamiliar"]["passed_tasks"] == 0
    assert p_blind["paired"]["paired_both_pass_rate"] == 0.0
    assert p_blind["pai"]["pai"] == 0.0 and p_blind["pai"]["R"] == 0.0

    # 4) reasoning_content preservation & api_error capture
    seen_rcs: List[Optional[str]] = []

    def _mock_rc(task: Dict[str, Any], messages: List[Dict[str, Any]], turn_idx: int, sb: Optional[RepoSandbox]) -> Dict[str, Any]:
        _ = (task, sb)
        if turn_idx == 0:
            return {
                "content": "",
                "reasoning_content": "step0-thought",
                "tool_calls": [{"id": "tc0", "type": "function", "function": {"name": "list_dir", "arguments": "{}"}}],
                "prompt_tokens": 100,
                "completion_tokens": 20,
                "reasoning_tokens": 12,
            }
        for m in messages:
            if m.get("role") == "assistant":
                seen_rcs.append(m.get("reasoning_content"))
        return {"content": "done", "reasoning_content": "step1-thought", "tool_calls": [], "prompt_tokens": 140, "completion_tokens": 15, "reasoning_tokens": 8}

    ep_rc = run_task_episode(tasks[0], _mock_rc, system_prompt=sys_prompt)
    assert seen_rcs == ["step0-thought"] and ep_rc["total_reasoning_tokens"] == 20 and ep_rc["api_error"] is None

    def _mock_err(task: Dict[str, Any], messages: List[Dict[str, Any]], turn_idx: int, sb: Optional[RepoSandbox]) -> Dict[str, Any]:
        raise RuntimeError("simulated HTTP 400")

    ep_err = run_task_episode(tasks[0], _mock_err, system_prompt=sys_prompt)
    assert ep_err["api_error"] == "RuntimeError: simulated HTTP 400" and not ep_err["passed"]

    # 5) Flat-layout & timeout clamping + 24KB read window + 429 retry parser
    flat_task = {
        "id": "UNIT_FLAT",
        "arm": "conventional",
        "files": {
            "pkg/__init__.py": "",
            "pkg/core.py": "def val():\n    return 42\n",
            "tests/test_pkg.py": "import unittest\nfrom pkg.core import val\nclass T(unittest.TestCase):\n    def test_v(self):\n        self.assertEqual(val(), 42)\n",
        },
        "hidden_test_code": "import unittest\nfrom pkg.core import val\nclass HT(unittest.TestCase):\n    def test_h(self):\n        self.assertEqual(val(), 42)\n",
        "test_timeout_s": 99,
    }
    with RepoSandbox(flat_task) as flat_sb:
        assert flat_sb._test_timeout_s() == 30
        assert flat_sb.call_tool("run_tests", {})["meta"]["tests_passed"]
        assert flat_sb.grade()["passed"]

    read_task = {
        "id": "UNIT_READ",
        "arm": "conventional",
        "files": {
            "pkg/mid.py": "\n".join(f"v_{i} = {i}" + " " * 32 for i in range(300)),
            "pkg/big.py": "\n".join(f"w_{i} = {i}" + " " * 32 for i in range(750)),
            "tests/test_pkg.py": "import unittest\nclass T(unittest.TestCase):\n    def test_v(self):\n        pass\n",
        },
        "hidden_test_code": "import unittest\nclass HT(unittest.TestCase):\n    def test_h(self):\n        pass\n",
    }
    with RepoSandbox(read_task) as read_sb:
        r_mid = read_sb.call_tool("read_file", {"path": "pkg/mid.py"})
        assert r_mid["ok"] and "[truncated:" not in r_mid["output"] and "300: v_299 =" in r_mid["output"]
        r_big = read_sb.call_tool("read_file", {"path": "pkg/big.py"})
        assert r_big["ok"] and "[truncated: showing lines 1-" in r_big["output"]
        m_end = re.search(r"showing lines 1-(\d+) of 750", r_big["output"])
        assert m_end is not None
        assert "750: w_749 =" in read_sb.call_tool("read_file", {"path": "pkg/big.py", "start_line": int(m_end.group(1)) + 1})["output"]

    assert _parse_retry_wait_s("Your limit will reset in 43 seconds", None, 0, True) == 46.0
    assert _parse_retry_wait_s("Your limit will reset in 2 minutes", None, 0, True) == 125.0
    assert _parse_retry_wait_s("rate limit", "30", 0, True) == 30.0
    assert _parse_retry_wait_s("server error", None, 1, False) == 4.0

    _print_policy_comparison(reports)
    print("\n[run_pai_bench --unit] ALL PASSED!", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Standalone PAI v3 Hard Benchmark Runner")
    ap.add_argument("--pack", type=Path, default=DEFAULT_PACK_PATH, help="Path to .json.gz or .json benchmark pack")
    ap.add_argument("--mode", choices=["oracle", "openai"], default="oracle")
    ap.add_argument("--unit", action="store_true", help="Run standalone self-tests + 3-policy oracle separation")
    ap.add_argument("--list-tasks", action="store_true", help="List all tasks in the pack and exit")
    ap.add_argument("--audit-json", type=str, default="", help="Print per-episode pass/failure audit for a result JSON")
    ap.add_argument("--rescore-json", type=str, default="", help="Offline zero-cost PAI rescore on saved result JSON")
    ap.add_argument("--arms", nargs="+", default=["conventional", "discrepancy", "unfamiliar"])
    ap.add_argument("--task-ids", nargs="*", default=None, help="Optional subset of task IDs to evaluate")
    ap.add_argument("--workers", type=int, default=2, help="Concurrent task workers (use 1-2 on strict RPM APIs)")
    ap.add_argument("--max-turns", type=int, default=40)
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--request-timeout", type=int, default=360, help="Per-request HTTP timeout in seconds")
    ap.add_argument("--base-url", type=str, default="https://api.openai.com/v1")
    ap.add_argument("--model", type=str, default="gpt-4.1")
    ap.add_argument("--api-key-env", type=str, default="OPENAI_API_KEY")
    ap.add_argument("--reasoning-effort", type=str, default="")
    ap.add_argument("--temperature", type=float, default=None)
    ap.add_argument("--out-json", type=str, default="")
    ap.add_argument(
        "--resume",
        action="store_true",
        help="Reuse clean (non-api_error) episodes from existing --out-json and checkpoint incrementally",
    )
    args = ap.parse_args()

    if args.unit:
        run_unit_tests(args.pack)
        return
    if args.audit_json:
        audit_results_json(Path(args.audit_json))
        return

    pack = load_pack(args.pack)
    if args.list_tasks:
        print_tasks_table(pack)
        return

    if args.rescore_json:
        data = json.loads(Path(args.rescore_json).read_text(encoding="utf-8"))
        rescored_eps = rescore_episodes_offline(pack, data.get("episodes") or ())
        summary = aggregate_item35_metrics(rescored_eps)
        meta = dict(data.get("meta") or {})
        meta["pai_rescored"] = True
        print(json.dumps({"meta": meta, "summary": summary}, ensure_ascii=False, indent=2), flush=True)
        if args.out_json:
            out_p = Path(args.out_json)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps({"meta": meta, "summary": summary, "episodes": rescored_eps}, ensure_ascii=False, indent=2), encoding="utf-8")
        return

    arm_tasks = [t for t in pack["tasks"] if t["arm"] in set(args.arms)]
    tasks = list(arm_tasks)
    if args.task_ids:
        want = set(args.task_ids)
        tasks = [t for t in tasks if t["id"] in want]
        missing = sorted(want - {t["id"] for t in tasks})
        if missing:
            print(f"Unknown --task-ids: {missing}", file=sys.stderr)
            sys.exit(2)
    sys_prompt = str(pack.get("default_system_prompt") or DEFAULT_SYSTEM_PROMPT)

    if args.mode == "oracle":
        reports: Dict[str, Any] = {}
        for pname in ("oracle_prior_guided", "sim_wide_scanner", "sim_blind_guesser"):
            fn = _make_simulated_policy(pname)
            eps = [
                run_task_episode(t, fn, system_prompt=sys_prompt, max_turns=args.max_turns, expose_sandbox_to_agent=True)
                for t in tasks
            ]
            reports[pname] = aggregate_item35_metrics(eps)
        _print_policy_comparison(reports)
        if args.out_json:
            Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out_json).write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")
        return

    def _log_ep(ep: Dict[str, Any]) -> None:
        err_tag = f" ERR={ep['api_error'][:80]}" if ep.get("api_error") else ""
        print(
            f"[{ep['id']}] pass={ep['passed']} turns={ep['total_turns']} "
            f"reads={ep['unique_files_read']}(decoy={ep['decoy_files_read']},pre_edit={ep['explore_calls_before_first_edit']}) "
            f"th_tok={ep.get('total_thought_tokens', 0)} reas_tok={ep['total_reasoning_tokens']} "
            f"clue={ep['saw_discrepancy_clue']} wall={ep['wall_clock_s']}s{err_tag}",
            flush=True,
        )

    def _build_meta(n_tasks: int, elapsed: float) -> Dict[str, Any]:
        return {
            "mode": args.mode,
            "model": args.model,
            "reasoning_effort": args.reasoning_effort or None,
            "base_url": args.base_url,
            "temperature": args.temperature,
            "max_turns": int(args.max_turns),
            "max_tokens": int(args.max_tokens),
            "request_timeout": int(args.request_timeout),
            "task_count": n_tasks,
            "elapsed_s": elapsed,
        }

    def _atomic_write(out_p: Path, payload_obj: Dict[str, Any]) -> None:
        out_p.parent.mkdir(parents=True, exist_ok=True)
        tmp_p = out_p.with_name(f"{out_p.name}.tmp.{os.getpid()}")
        tmp_p.write_text(json.dumps(payload_obj, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_p.replace(out_p)

    t_start = time.perf_counter()
    api_key = os.environ.get(args.api_key_env, "").strip()
    if not api_key:
        print(f"Missing API key in env var {args.api_key_env}", file=sys.stderr)
        sys.exit(2)
    agent_fn = make_openai_agent_fn(
        base_url=args.base_url,
        api_key=api_key,
        model=args.model,
        tools_schema=pack["tools"],
        reasoning_effort=args.reasoning_effort or None,
        temperature=args.temperature,
        max_tokens=args.max_tokens,
        timeout_s=int(args.request_timeout),
    )

    ep_by_id: Dict[str, Dict[str, Any]] = {}
    out_p_opt = Path(args.out_json) if args.out_json else None
    if args.resume and out_p_opt is not None and out_p_opt.exists():
        prev_data = json.loads(out_p_opt.read_text(encoding="utf-8"))
        for prev_ep in prev_data.get("episodes") or ():
            if isinstance(prev_ep, dict) and prev_ep.get("id") and not prev_ep.get("api_error"):
                ep_by_id[str(prev_ep["id"])] = prev_ep
    run_tasks = [t for t in tasks if str(t["id"]) not in ep_by_id] if args.resume else list(tasks)
    order_tasks = arm_tasks if args.resume else tasks
    if args.resume:
        print(f"[resume] Reusing {len(ep_by_id)} clean episode(s); running {len(run_tasks)} remaining task(s).", flush=True)

    ckpt_lock = threading.Lock()

    def _checkpoint_ep(ep: Dict[str, Any]) -> None:
        with ckpt_lock:
            ep_by_id[str(ep["id"])] = ep
            if out_p_opt is not None:
                cur_eps = [ep_by_id[str(t["id"])] for t in order_tasks if str(t["id"]) in ep_by_id]
                cur_sum = aggregate_item35_metrics(cur_eps) if cur_eps else {}
                cur_meta = _build_meta(len(cur_eps), round(time.perf_counter() - t_start, 2))
                cur_meta["checkpoint_in_progress"] = True
                _atomic_write(out_p_opt, {"meta": cur_meta, "summary": cur_sum, "episodes": cur_eps})

    def _run_one(task_obj: Dict[str, Any]) -> Dict[str, Any]:
        return run_task_episode(
            task_obj,
            agent_fn,
            system_prompt=sys_prompt,
            max_turns=args.max_turns,
            expose_sandbox_to_agent=False,
        )

    if run_tasks:
        if int(args.workers) > 1 and len(run_tasks) > 1:
            with ThreadPoolExecutor(max_workers=int(args.workers)) as pool:
                futs = [pool.submit(_run_one, t) for t in run_tasks]
                for fut in as_completed(futs):
                    ep = fut.result()
                    _checkpoint_ep(ep)
                    _log_ep(ep)
        else:
            for t in run_tasks:
                ep = _run_one(t)
                _checkpoint_ep(ep)
                _log_ep(ep)

    final_eps = [ep_by_id[str(t["id"])] for t in order_tasks if str(t["id"]) in ep_by_id]
    summary = aggregate_item35_metrics(final_eps)
    elapsed_s = round(time.perf_counter() - t_start, 2)
    meta = _build_meta(len(final_eps), elapsed_s)
    print(json.dumps({"meta": meta, "summary": summary}, ensure_ascii=False, indent=2), flush=True)
    if args.out_json:
        _atomic_write(Path(args.out_json), {"meta": meta, "summary": summary, "episodes": final_eps})


if __name__ == "__main__":
    main()
