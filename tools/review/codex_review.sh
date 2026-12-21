#!/usr/bin/env bash
# Launch a read-only Codex review of one part (or a whole volume) of a casebook.
#
# Usage: codex_review.sh <book-root> <brief.md> <scope> <round> <out-dir>
#   book-root  the content repository (manifests, specs, apparatus); you
#              supply it, it is not part of this engine checkout
#   brief.md   your reviewer brief, relative to book-root; it defines the
#              review standard and the output format
#   scope      what to review, e.g. "part07" or "volume-2"
#   round      review round number (1, 2, ...)
#   out-dir    where the review, log and .done marker go (relative paths are
#              resolved against the current directory, not book-root)
#
# Needs the Codex CLI (`codex`) on PATH, signed in.
#
# Writes <out-dir>/<scope>-r<round>-codex-review.md and, when Codex finishes,
# <scope>-r<round>-codex.done holding the exit status. In round 2 or later the
# prompt asks Codex to read the previous round's reviews and response, which
# should sit in out-dir as <scope>-r<prev>-codex-review.md,
# <scope>-r<prev>-claude-review.md and <scope>-r<prev>-response.md. The
# review's last line is the verdict: 'Verdict: APPROVE' or 'Verdict: REVISE'.
set -euo pipefail
if [ $# -ne 5 ]; then sed -n 2,21p "$0"; exit 2; fi
ROOT=$1; BRIEF=$2; SCOPE=$3; K=$4; OUTDIR=$5
command -v codex > /dev/null || { echo "codex CLI not found on PATH" >&2; exit 2; }
# Absolute paths before anything changes directory, so every artifact lands
# in one out-dir wherever the script is called from.
ROOT=$(cd "$ROOT" && pwd)
mkdir -p "$OUTDIR"
OUTDIR=$(cd "$OUTDIR" && pwd)
OUT="$OUTDIR/$SCOPE-r$K-codex-review.md"
DONE="$OUTDIR/$SCOPE-r$K-codex.done"
LOG="$OUTDIR/$SCOPE-r$K-codex.log"
[ -f "$DONE" ] && rm "$DONE"
PREV=""
if [ "$K" -gt 1 ]; then
  P=$((K-1))
  PREV=" Also read $OUTDIR/$SCOPE-r$P-codex-review.md, $OUTDIR/$SCOPE-r$P-claude-review.md and $OUTDIR/$SCOPE-r$P-response.md, and report the status of every earlier major finding."
fi
PROMPT="You are the Codex reviewer for $SCOPE, review round $K. Read $BRIEF and follow it exactly. Review only $SCOPE.$PREV Do not modify any files. Return the review as your final message. Its last line must be exactly 'Verdict: APPROVE' or 'Verdict: REVISE'."
# The .done marker is written to a temporary name and renamed, so a reader
# never sees it half-written.
nohup bash -c 'cd "$1" && codex exec -s read-only --skip-git-repo-check -C "$1" -o "$2" "$3" > "$4" 2>&1 < /dev/null; rc=$?; echo "exit=$rc" > "$5.tmp" && mv "$5.tmp" "$5"' _ \
  "$ROOT" "$OUT" "$PROMPT" "$LOG" "$DONE" > /dev/null 2>&1 &
echo "started pid $! -> $OUT"
