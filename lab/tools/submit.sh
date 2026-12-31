#!/usr/bin/env bash
# Commits this worktree's changes and pushes them to the lab's branch, merging what others pushed meanwhile.
# Prints the pushed commit: the one whose push started the computers, for lab/tools/runs.py.
# Usage: lab/tools/submit.sh "Temporary lab: <what and why>"
set -euo pipefail
BRANCH=claude/project-thread-2ulc8f
message=${1:?a commit message}
cd "$(git rev-parse --show-toplevel)"
python3 lab/tools/lint.py
git add -A
if ! git diff --cached --quiet; then
  git -c user.name="${GIT_AUTHOR_NAME:-Claude}" -c user.email="${GIT_AUTHOR_EMAIL:-noreply@anthropic.com}" commit -q -m "$message" \
    -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01LnrRxLbhXHmt7oL6ASQisT"
fi
for attempt in 1 2 3 4 5 6 7 8; do
  git fetch -q origin "$BRANCH"
  if ! git -c user.name=Claude -c user.email=noreply@anthropic.com merge -q --no-edit FETCH_HEAD >/dev/null 2>&1; then
    echo "submit: others changed the same lines. Resolve the conflict (git status), commit, and run submit again." >&2
    exit 1
  fi
  if git push -q origin "HEAD:$BRANCH" 2>/dev/null; then
    git rev-parse HEAD
    exit 0
  fi
  sleep $((attempt * 4))
done
echo "submit: the push failed eight times" >&2
exit 1
