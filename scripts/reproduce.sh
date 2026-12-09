#!/usr/bin/env bash
# Rebuild every number and figure from the raw files in data/ and results/.
#
#   bash scripts/reproduce.sh [--with-models] [--with-grading] [--suite a4]
#
# Order: tests, the seeded held-out draw (kept if it exists), the fit on the development labels,
# the scores, the figures. Model calls (scripts/baseline.py, needs ANTHROPIC_API_KEY and .venv) and
# transplant grading (needs Docker and the course grader) are made only with the flags; without them
# the existing results/ files are used and the script says what it skipped. Writes
# results/environment.txt with the hardware and software the numbers were produced on.
set -euo pipefail
cd "$(dirname "$0")/.."

WITH_MODELS=0; WITH_GRADING=0; SUITE=a4
for a in "$@"; do
  case "$a" in
    --with-models) WITH_MODELS=1 ;;
    --with-grading) WITH_GRADING=1 ;;
    --suite) ;;                               # value handled below
    a3|a4) SUITE="$a" ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) echo "unknown argument $a" >&2; exit 2 ;;
  esac
done
PY=python3
VENV_PY=.venv/bin/python
SKIPPED=()
mkdir -p results

echo "== environment"
{
  echo "date: $(date -Is)"
  echo "git: $(git rev-parse --short HEAD 2>/dev/null || echo no-git)$(git status --porcelain 2>/dev/null | grep -q . && echo ' +dirty' || true)"
  echo "frozen tag: $(git tag -l frozen 2>/dev/null | grep -q frozen && git rev-parse --short frozen || echo none)"
  echo "python: $($PY --version 2>&1)"
  echo "os: $(uname -srmo 2>/dev/null || uname -a)"
  [ -r /etc/os-release ] && echo "distro: $(. /etc/os-release && echo "$PRETTY_NAME")"
  echo "cpu: $(grep -m1 'model name' /proc/cpuinfo 2>/dev/null | cut -d: -f2- | sed 's/^ //' || sysctl -n machdep.cpu.brand_string 2>/dev/null || echo unknown) x$(nproc 2>/dev/null || echo ?)"
  echo "ram: $(awk '/MemTotal/ {printf "%.1f GB", $2/1024/1024}' /proc/meminfo 2>/dev/null || echo unknown)"
  echo "docker: $(docker --version 2>/dev/null || echo 'not available')"
  if [ -x "$VENV_PY" ]; then echo "venv: $($VENV_PY --version 2>&1)"; echo "pip freeze:"; .venv/bin/pip freeze 2>/dev/null | sed 's/^/  /'; else echo "venv: none (.venv missing)"; fi
} > results/environment.txt
cat results/environment.txt

echo "== tests"
$PY -m unittest discover tests

echo "== held-out draw"
if [ -f data/heldout_draw.csv ]; then
  echo "data/heldout_draw.csv exists (seed $(tail -n1 data/heldout_draw.csv | cut -d, -f7)); kept"
else
  $PY -m forkpoint draw --seed 2680
fi

if [ "$WITH_GRADING" = 1 ]; then
  echo "== transplant grading (accuracy pairs)"
  for pair in $(awk -F, 'NR>1 && $3=="accuracy" {print $4}' data/heldout_draw.csv); do
    $PY -m forkpoint transplant "$pair" --grade --controls || echo "grading failed for $pair" >&2
  done
else
  SKIPPED+=("transplant grading (pass --with-grading)")
fi

if [ "$WITH_MODELS" = 1 ]; then
  echo "== model baselines (accuracy pairs)"
  if [ ! -x "$VENV_PY" ]; then echo ".venv missing: python3 -m venv .venv && .venv/bin/pip install -r scripts/requirements.txt" >&2; exit 2; fi
  if [ -z "${ANTHROPIC_API_KEY:-}" ]; then echo "ANTHROPIC_API_KEY is not set" >&2; exit 2; fi
  # shellcheck disable=SC2046
  $VENV_PY scripts/baseline.py $(awk -F, 'NR>1 && $3=="accuracy" {print $4}' data/heldout_draw.csv)
else
  SKIPPED+=("model calls (pass --with-models)")
fi

echo "== fit"
# The frozen fit allows at most 3 parameters to move; the cap was chosen by leave-one-run-out
# cross-validation before the freeze (docs/protocol.md, change log 2026-12-05).
set +e
$PY -m forkpoint fit --max-moves 3; rc=$?
set -e
if [ "$rc" = 3 ]; then SKIPPED+=("fit: development labels incomplete (see message above)"); elif [ "$rc" != 0 ]; then exit "$rc"; fi
if [ "$rc" = 0 ] && git rev-parse -q --verify frozen >/dev/null 2>&1; then
  if diff -q <(git show frozen:results/fit/config.json) results/fit/config.json >/dev/null; then
    echo "fit: the regenerated results/fit/config.json is identical to the frozen one (tag frozen)"
  else
    echo "ERROR: the regenerated results/fit/config.json differs from the frozen one (tag frozen)" >&2
    exit 4
  fi
fi

echo "== score ($SUITE)"
set +e
$PY -m forkpoint score --suite "$SUITE"; rc=$?
set -e
if [ "$rc" = 3 ]; then SKIPPED+=("score: blinding guard or no pairs (see message above)"); elif [ "$rc" != 0 ]; then exit "$rc"; fi

echo "== figures"
if [ -x "$VENV_PY" ] && $VENV_PY -c "import matplotlib" 2>/dev/null; then
  FIG_OUT=results/figures; [ "$SUITE" = a3 ] && FIG_OUT=results/figures/a3   # a3 figures never overwrite the held-out ones
  $VENV_PY scripts/figures.py --score-dir "results/score/$SUITE" --out "$FIG_OUT"
else
  SKIPPED+=("figures: matplotlib not installed in .venv (pip install -r scripts/requirements.txt)")
fi

if [ "$SUITE" = a4 ]; then
  echo "== follow-up pairs, timing pilot, blog figures"
  $PY scripts/score_followup.py
  $PY scripts/pool_followup.py
  $PY scripts/score_pilot.py
  $PY scripts/exploratory_labels.py
  $PY scripts/exploratory_review.py
  if [ -x "$VENV_PY" ] && $VENV_PY -c "import matplotlib, PIL" 2>/dev/null; then
    $VENV_PY scripts/blog_figures.py
  else
    SKIPPED+=("blog figures: matplotlib or Pillow not installed in .venv")
  fi
fi

echo "== done"
if [ "${#SKIPPED[@]}" -gt 0 ]; then
  printf 'skipped:\n'; printf '  - %s\n' "${SKIPPED[@]}"
fi
