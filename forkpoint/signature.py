"""Step signatures: what each step does, to what, and how it turned out.

A signature reduces one tool call to a tool, a category, a set of targets and an outcome
(proposal, Section 5). Alignment compares signatures, never the raw text.

Categories
    edit          edit_file, write_file, and shell commands that write a file inside the repository
    exploration   read_file, search, and shell commands that only look (ls, cat, grep, find, ...)
    test          shell commands that run a test runner
    build         shell commands that compile, type-check, lint, format or install
    vcs           git
    other         every other shell command (ad hoc scripts, inline code, unknown commands)
    done          the harness's `done` tool

Targets are paths relative to the repository root. A Go package pattern such as ./scanner/... becomes
the directory `scanner`; a pytest node id loses its `::` part. Paths outside the repository keep
their absolute form.

The traces hold no model text, so everything here is derived from the tool call and its result.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path

from .trace import Step, Trace, read_trace

REPO_ROOT = "/app"                      # the repository root inside every SWE-bench Pro task container
BUDGET_REASONS = ("max_iterations", "time_limit", "run_time_limit")

EDIT, EXPLORE, TEST, BUILD, VCS, OTHER, DONE = "edit", "exploration", "test", "build", "vcs", "other", "done"


# --------------------------------------------------------------------------- outcome

@dataclass(frozen=True)
class Outcome:
    status: str                  # "ok", "error" or "timeout"
    passed: int | None = None    # test counts parsed from the output, when it shows any
    failed: int | None = None

    @property
    def kind(self) -> str:
        """One of: timeout, tests-fail, error, tests-pass, ok."""
        if self.status == "timeout":
            return "timeout"
        if self.failed:
            return "tests-fail"
        if self.status == "error":
            return "error"
        if self.passed:
            return "tests-pass"
        return "ok"

    @property
    def bad(self) -> bool:
        return self.kind in ("timeout", "tests-fail", "error")

    def describe(self) -> str:
        k = self.kind
        if k == "tests-fail":
            return f"{self.failed} failing" + (f", {self.passed} passing" if self.passed else "")
        if k == "tests-pass":
            return f"{self.passed} passing"
        return {"ok": "succeeds", "error": "fails with an error", "timeout": "times out"}[k]


_EXIT = re.compile(r"\[exit code: (-?\d+)\]\s*$")
_TIMEOUT = "[command timed out after"
_PYTEST = re.compile(r"\b(\d+) (passed|failed|errors?)\b")
_JEST = re.compile(r"^Tests:\s+(.*)$", re.M)
_UNITTEST_RAN = re.compile(r"^Ran (\d+) tests? in ", re.M)
_UNITTEST_FAILED = re.compile(r"^FAILED \((.*)\)", re.M)
_MOCHA_PASS = re.compile(r"^\s*(\d+) passing\b", re.M)
_MOCHA_FAIL = re.compile(r"^\s*(\d+) failing\b", re.M)
_CARGO = re.compile(r"test result: \w+\. (\d+) passed; (\d+) failed")
_GO_TEST_PASS = re.compile(r"^--- PASS", re.M)
_GO_TEST_FAIL = re.compile(r"^--- FAIL", re.M)
_GO_PKG_OK = re.compile(r"^ok\s+\S+", re.M)
_GO_PKG_FAIL = re.compile(r"^FAIL\s+\S+", re.M)


def parse_test_counts(text: str) -> tuple[int | None, int | None]:
    """(passed, failed) as far as the output shows them. Output cut by head or tail gives partial counts."""
    for line in reversed(text.splitlines()):            # pytest: "== 2 failed, 31 passed in 0.4s =="
        if " in " in line and ("passed" in line or "failed" in line or "error" in line):
            found = _PYTEST.findall(line)
            if found:
                passed = sum(int(n) for n, w in found if w == "passed")
                failed = sum(int(n) for n, w in found if w != "passed")
                return passed, failed
    m = _JEST.search(text)                               # jest: "Tests:  1 failed, 5 passed, 6 total"
    if m:
        f = re.search(r"(\d+) failed", m.group(1))
        p = re.search(r"(\d+) passed", m.group(1))
        return int(p.group(1)) if p else 0, int(f.group(1)) if f else 0
    m = _CARGO.search(text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _UNITTEST_RAN.search(text)                       # unittest: "Ran 12 tests in 0.1s" + OK / FAILED (...)
    if m:
        ran = int(m.group(1))
        f = _UNITTEST_FAILED.search(text)
        failed = sum(int(n) for n in re.findall(r"(?:failures|errors)=(\d+)", f.group(1))) if f else 0
        return max(ran - failed, 0), failed
    p, f = _MOCHA_PASS.search(text), _MOCHA_FAIL.search(text)
    if p or f:
        return int(p.group(1)) if p else 0, int(f.group(1)) if f else 0
    tests_ok, tests_bad = len(_GO_TEST_PASS.findall(text)), len(_GO_TEST_FAIL.findall(text))
    pkgs_ok, pkgs_bad = len(_GO_PKG_OK.findall(text)), len(_GO_PKG_FAIL.findall(text))
    if tests_ok or tests_bad:                            # go test -v: one line per top-level test
        return tests_ok, tests_bad or pkgs_bad
    if pkgs_ok or pkgs_bad:                              # go test: one line per package
        return pkgs_ok, pkgs_bad
    return None, None


def outcome_of(step: Step, category: str) -> Outcome:
    text = step.result or ""
    if step.tool == "bash":
        tail = text[-400:]
        if _TIMEOUT in tail:
            status = "timeout"
        else:
            m = _EXIT.search(tail)
            status = "error" if (int(m.group(1)) != 0 if m else step.is_error) else "ok"
    else:
        status = "error" if step.is_error else "ok"
    passed = failed = None
    if step.tool == "bash" and category == TEST:
        passed, failed = parse_test_counts(text)
    return Outcome(status, passed, failed)


# --------------------------------------------------------------------------- paths

_GLOB = re.compile(r"[*?\[]")
_LINE_SUFFIX = re.compile(r":\d+(?:[:-]\d+)?$")
_SUBST_PREFIX = re.compile(r"^(?:\$\([^)]*\)|`[^`]*`|\$\{?\w+\}?)")


def norm_path(raw: str, cwd: str = "") -> str:
    """A path as written in a tool call -> repository-relative form ("." is the root).

    `cwd` is the repository-relative directory a shell command has moved to with cd.
    """
    p = raw.strip().strip("'\"")
    if not p:
        return ""
    p = p.split("::", 1)[0]                              # pytest node id
    p = _LINE_SUFFIX.sub("", p)                          # file.go:120
    if p.endswith("/..."):                               # Go package pattern
        p = p[:-4] or "."
    if p == "...":
        p = "."
    m = _SUBST_PREFIX.match(p)
    if m:                                                # $(go env GOMODCACHE)/x, $HOME/x: outside the repo
        return "~ext/" + posixpath.normpath(p[m.end():].lstrip("/") or ".")
    parts = p.split("/")
    for i, part in enumerate(parts):                     # a glob keeps only its fixed directory prefix
        if _GLOB.search(part):
            p = "/".join(parts[:i]) or ("/" if p.startswith("/") else ".")
            break
    if p == REPO_ROOT or p.startswith(REPO_ROOT + "/"):
        p = p[len(REPO_ROOT):].lstrip("/") or "."
    elif p.startswith("/") or p.startswith("~"):
        return posixpath.normpath(p)
    elif cwd and cwd != ".":
        if cwd.startswith("/") or cwd.startswith("~"):
            return posixpath.normpath(posixpath.join(cwd, p))
        p = posixpath.join(cwd, p)
    p = posixpath.normpath(p)
    if p.startswith("../"):                              # climbed out of the repository
        return "~ext/" + p.lstrip("./")
    return p


def in_repo(path: str) -> bool:
    return bool(path) and not path.startswith(("/", "~"))


_TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|testdata|spec|specs|fixtures|__snapshots__)(/|$)"
                        r"|(_test\.go|[._-]test\.[jt]sx?|[._-]spec\.[jt]sx?|\.snap)$"
                        r"|(^|/)test_[^/]*\.py$|_test\.py$|(^|/)conftest\.py$")


def is_test_path(path: str) -> bool:
    return bool(_TEST_PATH.search(path))


# --------------------------------------------------------------------------- shell commands

@dataclass
class _Segment:
    words: list[str]
    writes: list[str]            # targets of > and >> redirections


_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def strip_heredocs(command: str) -> str:
    """Drop here-document bodies. The line that opens one stays, without the << operator."""
    out, waiting = [], []
    for line in command.split("\n"):
        if waiting:
            if line.strip() == waiting[0]:
                waiting.pop(0)
            continue
        found = _HEREDOC.findall(line)
        if found:
            waiting = [name for _, name in found]
            line = _HEREDOC.sub(" ", line)
        out.append(line)
    return "\n".join(out)


def split_command(command: str) -> list[_Segment]:
    """Split a shell command line into simple commands, honouring quotes and $(...).

    Separators are && || ; | & newlines and parentheses. Redirections leave the word list: output
    targets go to `writes`, everything else is dropped.
    """
    text = strip_heredocs(command)
    segments: list[_Segment] = []
    words: list[str] = []
    writes: list[str] = []
    cur: list[str] = []
    has_word = False
    redirect: str | None = None          # a pending redirection operator waiting for its target
    i, n = 0, len(text)

    def end_word():
        nonlocal cur, has_word, redirect
        if has_word:
            w = "".join(cur)
            if redirect is not None:
                if redirect == ">" and not w.startswith("&"):
                    writes.append(w)
                redirect = None
            else:
                words.append(w)
        cur, has_word = [], False

    def end_segment():
        nonlocal words, writes, redirect
        end_word()
        redirect = None
        if words or writes:
            segments.append(_Segment(words, writes))
        words, writes = [], []

    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            if text[i + 1] != "\n":
                cur.append(text[i + 1]); has_word = True
            i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            j = n if j < 0 else j
            cur.append(text[i + 1:j]); has_word = True
            i = j + 1
        elif c == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            cur.append(text[i + 1:j]); has_word = True
            i = j + 1
        elif c == "`":
            j = text.find("`", i + 1)
            j = n if j < 0 else j
            cur.append(text[i:j + 1]); has_word = True
            i = j + 1
        elif c == "$" and text[i + 1:i + 2] == "(":
            depth, j = 0, i + 1
            while j < n:
                if text[j] == "(":
                    depth += 1
                elif text[j] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            cur.append(text[i:j + 1]); has_word = True
            i = j + 1
        elif c in " \t":
            end_word(); i += 1
        elif c == "\n" or c in ";()":
            end_segment(); i += 1
        elif c == "#" and not has_word:
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif c in "&|":
            if c == "&" and text[i + 1:i + 2] == ">":        # &> file
                end_word(); redirect = ">"
                i += 3 if text[i + 2:i + 3] == ">" else 2
                continue
            end_segment()
            i += 2 if text[i + 1:i + 2] == c else 1
        elif c in "<>":
            if has_word and "".join(cur).isdigit():          # 2> : the file descriptor is not a word
                cur, has_word = [], False
            end_word()
            j = i + 1
            while j < n and text[j] in "<>":
                j += 1
            if text[j:j + 1] == "&":                         # >&2, 2>&1, <&0: a descriptor, not a file
                j += 1
                while j < n and (text[j].isdigit() or text[j] == "-"):
                    j += 1
                redirect = None
            else:
                redirect = ">" if c == ">" else "<"
            i = j
        else:
            cur.append(c); has_word = True
            i += 1
    end_segment()
    return segments


_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_WRAPPERS = {"sudo", "time", "nohup", "command", "exec", "nice", "stdbuf", "unbuffer",
             "do", "then", "else", "if", "elif", "while", "until", "!"}
_XARGS_WITH_VALUE = {"-I", "-n", "-P", "-d", "-L", "-s", "-E"}

_TEST_RUNNERS = {"pytest", "py.test", "jest", "mocha", "vitest", "tox", "nosetests", "phpunit", "rspec", "ctest",
                 "ansible-test", "karma", "ava", "tap", "unittest", "nose2", "gotestsum"}
_BUILD_TOOLS = {"gofmt", "goimports", "golangci-lint", "staticcheck", "golint", "tsc", "eslint", "prettier",
                "flake8", "ruff", "mypy", "pylint", "black", "pyflakes", "isort", "pycodestyle", "pyright",
                "rustfmt", "javac", "gcc", "g++", "clang", "cc", "cmake", "ninja", "webpack", "babel", "rollup",
                "vite", "protoc", "buf", "stylelint"}
_PY_BUILD_MODULES = {"py_compile", "compileall", "pip", "flake8", "mypy", "ruff", "black", "pylint", "pyflakes",
                     "isort", "build", "venv"}
_PY_TEST_MODULES = {"pytest", "unittest", "tox", "nose", "nose2"}
_JS_RUNNERS = {"npm", "yarn", "pnpm", "npx", "bun", "bunx"}
_JS_BUILD_WORDS = {"install", "ci", "add", "remove", "build", "lint", "tsc", "typecheck", "type-check", "compile",
                   "format", "prettier", "eslint", "i", "link", "rebuild", "dedupe", "upgrade", "update"}
_LOOK = {"ls", "cat", "head", "tail", "grep", "egrep", "fgrep", "rg", "ag", "ack", "find", "fd", "awk", "wc",
         "tree", "file", "stat", "which", "whereis", "pwd", "nl", "less", "more", "diff", "cmp", "sort", "uniq",
         "cut", "tr", "xxd", "od", "strings", "du", "df", "ps", "printenv", "type", "jq", "yq", "readlink",
         "realpath", "basename", "dirname", "date", "whoami", "uname", "id", "hostname", "column", "tac", "rev",
         "zcat", "bat", "md5sum", "sha256sum", "sha1sum", "locate", "env"}
_PATTERN_FIRST = {"grep", "egrep", "fgrep", "rg", "ag", "ack", "awk", "jq", "yq", "sed", "perl"}
_WRITE_TOOLS = {"rm", "mv", "cp", "mkdir", "touch", "chmod", "chown", "ln", "patch", "tee", "truncate", "rmdir",
                "install", "unzip", "tar", "dd"}
_NOISE = {"echo", "printf", "true", "false", "test", "[", "[[", "sleep", "export", "set", "unset", "source", ".",
          "wait", "exit", "return", "read", "shift", "local", "declare", "fi", "for",
          "done", "case", "esac", "in", "function", "{", "}", "clear", "ulimit", "umask",
          "trap", "alias", "kill", "pkill", ":", "break", "continue"}
_INTERPRETERS = {"python", "python2", "python3", "node", "nodejs", "ruby", "perl", "php", "bash", "sh", "zsh",
                 "deno", "ts-node", "tsx", "java", "dotnet", "lua", "Rscript"}

_GO_VALUE_OPTS = {"-run", "-bench", "-count", "-timeout", "-tags", "-coverprofile", "-o", "-p", "-parallel",
                  "-cpu", "-covermode", "-coverpkg", "-ldflags", "-gcflags", "-mod", "-skip", "-exec", "-C"}
_TEST_VALUE_OPTS = {"-k", "-m", "-p", "-o", "-c", "-n", "-W", "--rootdir", "--deselect", "--ignore", "-t",
                    "--testNamePattern", "--config", "-w", "--maxWorkers", "--grep", "-g", "--reporter"}
_GREP_VALUE_OPTS = {"-e", "-f", "-A", "-B", "-C", "-m", "--include", "--exclude", "--exclude-dir", "--max-count",
                    "--context", "-g", "-t", "--type", "--glob"}

_PRIORITY = {TEST: 6, BUILD: 5, EDIT: 4, OTHER: 3, VCS: 2, EXPLORE: 1, "noise": 0}

_PATHISH_EXT = re.compile(r"^[\w.@+-]+\.[A-Za-z][A-Za-z0-9]{0,5}$")
_BAD_PATH_CHARS = re.compile(r"[\s=,;{}<>|^%!#&\\\"'()]")


def looks_like_path(word: str) -> bool:
    if not word or word.startswith(("-", "http://", "https://", "git@")) or len(word) > 300:
        return False
    core = _LINE_SUFFIX.sub("", _SUBST_PREFIX.sub("", word).split("::", 1)[0])
    if _BAD_PATH_CHARS.search(core) or "$" in core or "`" in core or ":" in core:
        return False
    if word in (".", "..", "./...", "..."):
        return True
    if "/" in core:
        return any(ch.isalnum() for ch in core)
    return bool(_PATHISH_EXT.match(core)) and not core.replace(".", "").isdigit()


def _strip_prefixes(words: list[str]) -> list[str]:
    """Drop leading VAR=value assignments and wrapper commands (timeout 60, sudo, env, xargs ...)."""
    w = list(words)
    while w:
        head = posixpath.basename(w[0])
        if _ASSIGN.match(w[0]):
            w = w[1:]
        elif head in _WRAPPERS:
            w = w[1:]
        elif head == "env":
            rest = w[1:]
            while rest and (rest[0].startswith("-") or _ASSIGN.match(rest[0])):
                rest = rest[1:]
            if not rest:
                return w                                   # plain `env`: it lists the environment
            w = rest
        elif head == "timeout":
            w = w[1:]
            while w and w[0].startswith("-"):
                w = w[2:] if w[0] in ("-s", "-k", "--signal", "--kill-after") else w[1:]
            w = w[1:]                                      # the duration
        elif head == "xargs":
            w = w[1:]
            while w and w[0].startswith("-"):
                w = w[2:] if w[0] in _XARGS_WITH_VALUE else w[1:]
        else:
            break
    return w


def _positional(args: list[str], skip_first: bool = False) -> list[str]:
    """Path-like arguments. `skip_first` drops the first non-option argument (a pattern or script)."""
    out, skipped = [], not skip_first
    for a in args:
        if a.startswith("-"):
            continue
        if not skipped:
            skipped = True
            continue
        if looks_like_path(a):
            out.append(a)
    return out


def _classify_segment(seg: _Segment) -> tuple[str, str, list[str], list[str]] | None:
    """One simple command -> (category, verb, path arguments, written paths). None for `cd`."""
    w = _strip_prefixes(seg.words)
    writes = list(seg.writes)
    if not w:
        return ("noise", "", [], writes)
    head = posixpath.basename(w[0])
    args = w[1:]
    sub = next((a for a in args if not a.startswith("-")), "")
    paths = _positional(args)

    if head == "cd":
        return None
    if head == "git":
        gargs = _drop_option_values(args, {"-C", "-c", "--git-dir", "--work-tree"})
        gsub = next((a for a in gargs if not a.startswith("-")), "")
        rest = gargs[gargs.index(gsub) + 1:] if gsub else []
        return (VCS, f"git {gsub}".strip(), _positional(rest), writes)
    if head == "go":
        rest = _drop_option_values(args[args.index(sub) + 1:] if sub in args else [], _GO_VALUE_OPTS)
        gpaths = [a for a in rest if not a.startswith("-") and looks_like_path(a)]
        if sub == "test":
            return (TEST, "go test", gpaths, writes)
        if sub in ("build", "vet", "install", "generate", "mod", "get", "fmt", "work", "clean"):
            return (BUILD, f"go {sub}", gpaths, writes)
        if sub == "run":
            return (OTHER, "go run", gpaths, writes)
        return (EXPLORE, f"go {sub}".strip(), gpaths, writes)
    if head in _TEST_RUNNERS:
        return (TEST, head, _positional(_drop_option_values(args, _TEST_VALUE_OPTS)), writes)
    if head in ("python", "python2", "python3") or re.fullmatch(r"python3\.\d+", head):
        if "-m" in args:
            k = args.index("-m")
            module = args[k + 1] if k + 1 < len(args) else ""
            rest = _positional(args[k + 2:])
            if module.split(".")[0] in _PY_TEST_MODULES:
                rest = _positional(_drop_option_values(args[k + 2:], _TEST_VALUE_OPTS))
                return (TEST, "pytest" if module == "pytest" else f"python -m {module}", rest, writes)
            if module.split(".")[0] in _PY_BUILD_MODULES:
                return (BUILD, f"python -m {module}", rest, writes)
            return (OTHER, f"python -m {module}", rest, writes)
        if "-c" in args or "-" in args:                      # inline code, or code on standard input
            return (OTHER, "python -c", [], writes)
        if not sub:
            return (EXPLORE if args else OTHER, "python", [], writes)   # python --version, or a bare REPL
        return (OTHER, "python", paths[:1], writes)
    if head in _JS_RUNNERS:
        named = [a for a in args if not a.startswith("-")]
        if named[:1] in (["run"], ["exec"], ["dlx"], ["--"]):
            named = named[1:]
        first = named[0] if named else ""
        tail_paths = [a for a in _drop_option_values(args, _TEST_VALUE_OPTS)
                      if not a.startswith("-") and a not in ("run", "exec", "dlx", first) and looks_like_path(a)]
        if not first and head in ("yarn", "pnpm", "bun"):       # bare `yarn` installs
            return (BUILD, f"{head} install", [], writes)
        if posixpath.basename(first) in _TEST_RUNNERS or first == "test" or first.startswith("test:"):
            return (TEST, f"{head} {first}", tail_paths, writes)
        if first in _JS_BUILD_WORDS or posixpath.basename(first) in _BUILD_TOOLS or first.startswith(("build:", "lint:")):
            return (BUILD, f"{head} {first}", tail_paths, writes)
        if first in ("ls", "list", "view", "why", "outdated", "info", "config", "bin", "root", "prefix"):
            return (EXPLORE, f"{head} {first}", [], writes)
        return (OTHER, f"{head} {first}".strip(), tail_paths, writes)
    if head in ("node", "nodejs") and any(posixpath.basename(a) in _TEST_RUNNERS for a in args[:3]):
        runner = next(a for a in args[:3] if posixpath.basename(a) in _TEST_RUNNERS)
        return (TEST, f"node {posixpath.basename(runner)}", _positional(args[args.index(runner) + 1:]), writes)
    if head in ("make", "gmake", "just", "task", "mage"):
        if any(t in ("test", "tests", "check", "unit", "unit-test") or t.startswith("test") for t in args if not t.startswith("-")):
            return (TEST, f"{head} test", [], writes)
        return (BUILD, head, [], writes)
    if head in ("cargo", "mvn", "gradle", "gradlew", "dotnet", "bundle", "composer", "swift", "bazel", "sbt", "mix"):
        if "test" in args or "rspec" in args:
            return (TEST, f"{head} test", paths, writes)
        return (BUILD, f"{head} {sub}".strip(), paths, writes)
    if head in ("pip", "pip3", "poetry", "uv", "pipenv", "conda", "apt", "apt-get", "apk", "yum", "brew", "gem"):
        if sub in ("show", "list", "freeze", "search", "info", "check", "index"):
            return (EXPLORE, f"{head} {sub}", [], writes)
        return (BUILD, f"{head} {sub}".strip(), [], writes)
    if head in _BUILD_TOOLS:
        return (BUILD, head, paths, writes)
    if head == "sed":
        in_place = any(a == "--in-place" or re.fullmatch(r"-[a-zA-Z]*i[a-zA-Z.]*", a) for a in args)
        has_script_opt = any(a in ("-e", "-f", "--expression", "--file") for a in args)
        files = _positional(_drop_option_values(args, {"-e", "-f", "--expression", "--file"}),
                            skip_first=not has_script_opt)
        if in_place:
            return (EDIT, "sed -i", [], writes + files)
        return (EXPLORE, "sed", files, writes)
    if head == "perl" and any(re.fullmatch(r"-[a-zA-Z]*i[a-zA-Z.]*", a) for a in args):
        return (EDIT, "perl -i", [], writes + _positional(_drop_option_values(args, {"-e"}), skip_first="-e" not in args))
    if head in _WRITE_TOOLS:
        targets = paths
        if head == "tee":
            targets = [a for a in args if not a.startswith("-")]
        elif head in ("cp", "mv", "ln", "install") and len(paths) >= 2:
            targets = paths[1:] if head in ("cp", "ln", "install") else paths      # cp writes the destination only
        elif head in ("chmod", "chown"):
            targets = _positional(args, skip_first=True)
        elif head in ("tar", "unzip", "dd"):
            targets = []
        return (EDIT, head, [], writes + targets)
    if head in _LOOK:
        if head == "find":
            roots = []
            for a in args:
                if a.startswith("-") or a in ("(", ")", "!"):
                    break
                roots.append(a)
            return (EXPLORE, head, [r for r in roots if looks_like_path(r)] or ["."], writes)
        if head in _PATTERN_FIRST:
            has_pattern_opt = any(a in ("-e", "-f") for a in args)
            return (EXPLORE, head, _positional(_drop_option_values(args, _GREP_VALUE_OPTS),
                                               skip_first=not has_pattern_opt), writes)
        return (EXPLORE, head, _positional(args), writes)
    if head in _INTERPRETERS:
        if any(a in ("-c", "-e", "--eval", "-p", "--print", "-") for a in args):
            return (OTHER, f"{head} -c", [], writes)
        if not sub:
            return (EXPLORE if args else OTHER, head, [], writes)
        return (OTHER, head, paths[:1], writes)
    if head in _NOISE:
        return ("noise", head, [], writes)
    if looks_like_path(w[0]) and ("/" in w[0]):                # ./script.sh, /work/scratch/check
        return (OTHER, "run", [w[0]], writes)
    return (OTHER, head, paths, writes)


def _drop_option_values(args: list[str], with_value: set[str]) -> list[str]:
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        if a in with_value:
            skip = True
            continue
        out.append(a)
    return out


def classify_shell(command: str) -> tuple[str, str, tuple[str, ...]]:
    """A shell command line -> (category, verb, targets).

    A line with several simple commands takes the category of the most telling one, in the order
    test > build > edit > other > vcs > exploration. Its targets are the paths named by the simple
    commands of that category. Writing a file outside the repository (a scratch script) does not
    make the line an edit.
    """
    cwd = ""
    found: list[tuple[str, str, list[str]]] = []
    for seg in split_command(command):
        res = _classify_segment(seg)
        if res is None:                                      # cd
            w = _strip_prefixes(seg.words)
            dest = next((a for a in w[1:] if not a.startswith("-")), "")
            cwd = norm_path(dest, cwd) if dest else ""
            continue
        category, verb, paths, writes = res
        read_targets = [t for t in (norm_path(p, cwd) for p in paths) if t]
        write_targets = [t for t in (norm_path(p, cwd) for p in writes)
                         if t and t not in ("/dev/null", "/dev/stderr", "/dev/stdout", "/dev/tty")]
        repo_writes = [t for t in write_targets if in_repo(t)]
        if repo_writes:
            if category == EDIT:
                found.append((EDIT, verb, repo_writes))
            else:                                            # e.g. `cat > src/x.go`, `python gen.py > out.json`
                found.append((EDIT, f"{verb} >".strip(), repo_writes))
                if category in (TEST, BUILD, VCS):
                    found.append((category, verb, read_targets))
        elif category == EDIT or (write_targets and category in ("noise", EXPLORE)):
            found.append(("scratch", verb, write_targets))       # a scratch file, or nothing we can name
        else:
            found.append((category, verb, read_targets))
    if not found:
        return (OTHER, "", ())
    rank = dict(_PRIORITY, scratch=1.5)
    best = max(rank[c] for c, _, _ in found)
    winners = [(c, v, t) for c, v, t in found if rank[c] == best]
    category = winners[0][0]
    verb = winners[0][1]
    targets = sorted({t for _, _, ts in winners for t in ts})
    if category in ("noise", "scratch"):
        category = OTHER
    if category == EDIT:                                     # rm + cat >, sed -i, tee: all "write this file"
        verb = "write"
    if category == OTHER and not targets:                    # inline code, echo: identical only if the text is
        digest = hashlib.sha1(" ".join(command.split()).encode()).hexdigest()[:8]
        verb = f"{verb}#{digest}"
    return (category, verb, tuple(targets))


# --------------------------------------------------------------------------- signatures

@dataclass(frozen=True)
class Signature:
    n: int                       # step number in its trace
    tool: str
    category: str
    verb: str                    # the tool, or the shell command's leading words ("go test", "git diff")
    targets: tuple[str, ...]     # sorted repository-relative paths
    outcome: Outcome
    attempt: int
    tier: str

    @property
    def key(self) -> tuple:
        """Two steps with equal keys count as the same action on the same target."""
        return (self.tool, self.category, self.verb, self.targets)


def signature(step: Step) -> Signature:
    a = step.args if isinstance(step.args, dict) else {}
    tool = step.tool
    if tool == "bash":
        category, verb, targets = classify_shell(str(a.get("command", "")))
    elif tool == "read_file":
        category, verb, targets = EXPLORE, tool, _one(a.get("path"))
    elif tool in ("edit_file", "write_file"):
        category, verb, targets = EDIT, tool, _one(a.get("path"))
    elif tool == "search":
        where = a.get("path") or a.get("glob") or "."
        category, verb, targets = EXPLORE, f"search {str(a.get('pattern', ''))!r}", _one(where)
    elif tool == "done":
        category, verb, targets = DONE, tool, ()
    else:
        category, verb, targets = OTHER, tool, ()
    return Signature(n=step.n, tool=tool, category=category, verb=verb, targets=targets,
                     outcome=outcome_of(step, category), attempt=step.attempt, tier=step.tier)


def _one(path) -> tuple[str, ...]:
    p = norm_path(str(path)) if path else ""
    return (p,) if p else ()


def signatures(trace: Trace) -> list[Signature]:
    return [signature(s) for s in trace.steps]


# --------------------------------------------------------------------------- phase markers

@dataclass(frozen=True)
class Marker:
    kind: str        # "tier_change", "attempt_end" or "stop"
    step: int        # tier_change: the first step under the new tier; otherwise the last step before the event
    detail: str      # "standard -> expert", "attempt 0", "max_iterations"


@dataclass
class RunTrace(Trace):
    """A trace plus the position of each run_end: how many steps were logged before it."""
    stop_steps: list[int] = field(default_factory=list)


def load_trace(path: str | Path) -> RunTrace:
    """read_trace, plus where each run_end falls. The steps and their numbers are read_trace's own."""
    trace = read_trace(path)
    path = Path(path)
    stops, calls = [], 0
    opener = gzip.open(path, "rt", encoding="utf-8") if path.suffix == ".gz" else open(path, encoding="utf-8")
    with opener as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                kind = json.loads(line).get("event")
            except (json.JSONDecodeError, AttributeError):
                continue
            if kind == "tool_call":
                calls += 1
            elif kind == "run_end":
                stops.append(calls)
    return RunTrace(**vars(trace), stop_steps=stops)


def stop_positions(trace: Trace) -> list[int]:
    """Steps logged before each run_end. Known for a RunTrace; otherwise only when it is unambiguous."""
    known = getattr(trace, "stop_steps", None)
    if known is not None and len(known) == len(trace.stop_reasons):
        return list(known)
    ends = [prev.n for prev, cur in zip(trace.steps, trace.steps[1:]) if cur.attempt != prev.attempt]
    if trace.steps:
        ends.append(trace.steps[-1].n)
    return ends if len(ends) == len(trace.stop_reasons) else []     # one run_end per attempt, in order


def stop_reason_by_attempt(trace: Trace) -> dict[int, str]:
    """The run_end reason of each attempt that logged one."""
    out: dict[int, str] = {}
    for reason, count in zip(trace.stop_reasons, stop_positions(trace)):
        if 1 <= count <= len(trace.steps):
            out[trace.steps[count - 1].attempt] = reason
    return out


def markers(trace: Trace) -> list[Marker]:
    out: list[Marker] = []
    steps = trace.steps
    for prev, cur in zip(steps, steps[1:]):
        if cur.attempt != prev.attempt:
            out.append(Marker("attempt_end", prev.n, f"attempt {prev.attempt}"))
        if cur.tier != prev.tier:
            out.append(Marker("tier_change", cur.n, f"{prev.tier} -> {cur.tier}"))
    if steps:
        out.append(Marker("attempt_end", steps[-1].n, f"attempt {steps[-1].attempt}"))
    for reason, count in zip(trace.stop_reasons, stop_positions(trace)):
        if 1 <= count <= len(steps):
            out.append(Marker("stop", count, reason))
    order = {"attempt_end": 0, "stop": 1, "tier_change": 2}
    return sorted(out, key=lambda m: (m.step, order[m.kind]))
