#!/usr/bin/env bash
# Cloud-agent helper: commit a staged phase-3+ PGN .zst onto the orphan
# ``bench/evidence`` branch. The harness NEVER runs this (and never pushes).
#
# Usage (from repo root, after a run left evidence_status=PENDING):
#   tools/benchmark/scripts/commit_evidence_to_branch.sh \
#       <run_id> <path-to-local-*.pgn.zst>
#
# Layout on the branch:
#   evidence/<run_id>/<run_id>.pgn.zst
#
# Prints JSON with branch_commit_sha and branch_sha256 (sha of the committed
# blob, read back via ``git cat-file``). Feed those into:
#   python3 tools/benchmark/run_harness.py finalize-evidence \
#       --result-json PATH --branch-sha256 … --branch-commit-sha …
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: $0 <run_id> <path-to-pgn.zst>" >&2
  exit 2
fi

RUN_ID="$1"
SRC="$2"
BRANCH="bench/evidence"
RELPATH="evidence/${RUN_ID}/${RUN_ID}.pgn.zst"

if [[ ! -f "$SRC" ]]; then
  echo "source zst missing: $SRC" >&2
  exit 1
fi

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/nabla-evidence.XXXXXX")"
cleanup() { rm -rf "$WORK"; }
trap cleanup EXIT

# Orphan branch: create if absent, else check it out into a detached worktree.
if git show-ref --verify --quiet "refs/heads/${BRANCH}"; then
  git worktree add --detach "$WORK" "$BRANCH"
else
  git worktree add --detach "$WORK" "$(git rev-parse HEAD)"
  git -C "$WORK" checkout --orphan "$BRANCH"
  git -C "$WORK" rm -rf . >/dev/null 2>&1 || true
fi

DEST_DIR="$WORK/evidence/${RUN_ID}"
mkdir -p "$DEST_DIR"
DEST="$DEST_DIR/${RUN_ID}.pgn.zst"
cp -f "$SRC" "$DEST"

git -C "$WORK" add -- "$RELPATH"
git -C "$WORK" -c user.email="nabla-evidence@local" -c user.name="Nabla Evidence" \
  commit -m "evidence: ${RUN_ID}"
COMMIT="$(git -C "$WORK" rev-parse HEAD)"

# Point the local branch at this commit (no push).
git update-ref "refs/heads/${BRANCH}" "$COMMIT"

# Read the committed blob back and hash it (not the working-tree copy alone).
BLOB="$(git -C "$WORK" rev-parse "HEAD:${RELPATH}")"
BRANCH_SHA256="$(git -C "$WORK" cat-file -p "$BLOB" | sha256sum | awk '{print $1}')"

printf '{"run_id":"%s","relpath":"%s","branch":"%s","branch_commit_sha":"%s","branch_sha256":"%s"}\n' \
  "$RUN_ID" "$RELPATH" "$BRANCH" "$COMMIT" "$BRANCH_SHA256"
