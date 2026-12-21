#!/usr/bin/env bash
# Launch a read-only Codex review of one part (or a whole volume) of a casebook.
#
# Usage: codex_review.sh <book-root> <brief.md> <scope> <round> <out-dir>
#   book-root  the content repository (manifests, specs, apparatus)
#   brief.md   the reviewer brief, relative to book-root; it defines the
#              review standard and the output format
#   scope      what to review, e.g. "part07" or "volume-2"
#   round      review round number (1, 2, ...)
#   out-dir    where the review, log and .done marker go
#
# Writes <out-dir>/<scope>-r<round>-codex-review.md and, when Codex finishes,
# <scope>-r<round>-codex.done holding the exit status. In round 2 or later the
# prompt asks Codex to read the previous round's reviews and response, which
# should sit in out-dir as <scope>-r<prev>-codex-review.md,
# <scope>-r<prev>-claude-review.md and <scope>-r<prev>-response.md.
set -euo pipefail
if [ $# -ne 5 ]; then sed -n 2,16p "$0"; exit 2; fi
ROOT=$1; BRIEF=$2; SCOPE=$3; K=$4; OUTDIR=$5
mkdir -p "$OUTDIR"
OUT="$OUTDIR/$SCOPE-r$K-codex-review.md"
DONE="$OUTDIR/$SCOPE-r$K-codex.done"
LOG="$OUTDIR/$SCOPE-r$K-codex.log"
[ -f "$DONE" ] && rm "$DONE"
PREV=""
if [ "$K" -gt 1 ]; then
  P=$((K-1))
  PREV=" Also read $OUTDIR/$SCOPE-r$P-codex-review.md, $SCOPE-r$P-claude-review.md and $SCOPE-r$P-response.md, and report the status of every earlier major finding."
fi
PROMPT="You are the Codex reviewer for $SCOPE, review round $K. Read $BRIEF and follow it exactly. Review only $SCOPE.$PREV Do not modify any files. Return the review as your final message. Its second line must be exactly 'Verdict: APPROVE' or 'Verdict: REVISE'."
nohup bash -c 'cd "$1" && codex exec -s read-only --skip-git-repo-check -C "$1" -o "$2" "$3" > "$4" 2>&1 < /dev/null; echo "exit=$?" > "$5"' _ \
  "$ROOT" "$OUT" "$PROMPT" "$LOG" "$DONE" > /dev/null 2>&1 &
echo "started pid $! -> $OUT"
