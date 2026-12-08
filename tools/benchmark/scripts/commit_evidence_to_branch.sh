#!/usr/bin/env bash
# Cloud-agent helper: commit a staged phase-3+ PGN .zst onto the orphan
# ``bench/evidence`` branch and push ONLY that ref to origin.
#
# Usage (from a checkout that remotes the intended origin):
#   tools/benchmark/scripts/commit_evidence_to_branch.sh \
#       <run_id> <path-to-local-*.pgn.zst>
#
# Layout on the branch:
#   evidence/<run_id>/<run_id>.pgn.zst
#
# Push policy (hard-coded): ``git push origin <sha>:refs/heads/bench/evidence``
# with no --force and no +refspec. A non-fast-forward remote fails closed.
# Never opens a PR. Never updates main.
#
# Always prints one JSON object on stdout (success or failure).
set -euo pipefail

BRANCH="bench/evidence"
REFSPEC_DST="refs/heads/bench/evidence"
REMOTE_NAME="origin"

json_escape() {
  # Minimal JSON string escape for our fixed fields.
  python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$1"
}

emit_json() {
  # Usage: emit_json ok run_id relpath branch commit sha err
  local ok="$1" run_id="$2" relpath="$3" branch="$4" commit="$5" sha="$6" err="$7"
  printf '{"ok":%s,"run_id":%s,"relpath":%s,"branch":%s,"branch_commit_sha":%s,"branch_sha256":%s,"error":%s}\n' \
    "$ok" \
    "$(json_escape "$run_id")" \
    "$(json_escape "$relpath")" \
    "$(json_escape "$branch")" \
    "$(json_escape "$commit")" \
    "$(json_escape "$sha")" \
    "$(json_escape "$err")"
}

fail() {
  local code="$1" err="$2"
  emit_json false "${RUN_ID:-}" "${RELPATH:-}" "$BRANCH" "" "" "$err"
  exit "$code"
}

if [[ $# -ne 2 ]]; then
  RUN_ID=""
  RELPATH=""
  fail 2 "usage: commit_evidence_to_branch.sh <run_id> <path-to-pgn.zst>"
fi

RUN_ID="$1"
SRC="$2"
RELPATH="evidence/${RUN_ID}/${RUN_ID}.pgn.zst"

# F4: validate run_id; reject . / .. and anything outside [A-Za-z0-9_.-].
if [[ "$RUN_ID" == "." || "$RUN_ID" == ".." ]]; then
  fail 2 "invalid run_id: ${RUN_ID}"
fi
if [[ ! "$RUN_ID" =~ ^[A-Za-z0-9_.-]+$ ]]; then
  fail 2 "invalid run_id charset: ${RUN_ID}"
fi

if [[ ! -f "$SRC" ]]; then
  fail 1 "source zst missing: ${SRC}"
fi

REPO_ROOT="$(git rev-parse --show-toplevel)"
cd "$REPO_ROOT"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/nabla-evidence.XXXXXX")"
WT_ADDED=0
cleanup() {
  if [[ "$WT_ADDED" -eq 1 ]]; then
    git worktree remove --force "$WORK" >/dev/null 2>&1 || true
    git worktree prune >/dev/null 2>&1 || true
  fi
  rm -rf "$WORK" >/dev/null 2>&1 || true
}
trap cleanup EXIT

OLD_REF=""
if git show-ref --verify --quiet "refs/heads/${BRANCH}"; then
  OLD_REF="$(git rev-parse "refs/heads/${BRANCH}")"
  git worktree add --detach "$WORK" "$BRANCH" >/dev/null
  WT_ADDED=1
else
  git worktree add --detach "$WORK" "$(git rev-parse HEAD)" >/dev/null
  WT_ADDED=1
  git -C "$WORK" checkout --orphan "$BRANCH" >/dev/null
  # Fail closed if the orphan tree cannot be cleared (no ``|| true``).
  if [[ -n "$(git -C "$WORK" ls-files)" ]]; then
    git -C "$WORK" rm -rf -q .
  fi
fi

DEST_DIR="$WORK/evidence/${RUN_ID}"
DEST="$DEST_DIR/${RUN_ID}.pgn.zst"
SRC_SHA="$(sha256sum "$SRC" | awk '{print $1}')"

# F5: refuse existing run_id with different content; identical → idempotent OK.
if [[ -f "$DEST" ]]; then
  EXIST_SHA="$(sha256sum "$DEST" | awk '{print $1}')"
  if [[ "$EXIST_SHA" == "$SRC_SHA" ]]; then
    # Already present with same bytes — prefer the current branch tip blob hash.
    if git -C "$WORK" cat-file -e "HEAD:${RELPATH}" 2>/dev/null; then
      BLOB="$(git -C "$WORK" rev-parse "HEAD:${RELPATH}")"
      BRANCH_SHA256="$(git -C "$WORK" cat-file -p "$BLOB" | sha256sum | awk '{print $1}')"
      COMMIT="$(git -C "$WORK" rev-parse HEAD)"
      emit_json true "$RUN_ID" "$RELPATH" "$BRANCH" "$COMMIT" "$BRANCH_SHA256" ""
      exit 0
    fi
  else
    fail 1 "run_id already exists with different content: ${RUN_ID}"
  fi
fi

mkdir -p "$DEST_DIR"
cp -f "$SRC" "$DEST"

git -C "$WORK" add -- "$RELPATH"
if git -C "$WORK" diff --cached --quiet; then
  fail 1 "nothing to commit for ${RELPATH}"
fi
git -C "$WORK" -c user.email="nabla-evidence@local" -c user.name="Nabla Evidence" \
  commit -m "evidence: ${RUN_ID}" >/dev/null
COMMIT="$(git -C "$WORK" rev-parse HEAD)"

# Read the committed blob back and hash it BEFORE moving the branch ref.
BLOB="$(git -C "$WORK" rev-parse "HEAD:${RELPATH}")"
BRANCH_SHA256="$(git -C "$WORK" cat-file -p "$BLOB" | sha256sum | awk '{print $1}')"
if [[ "$BRANCH_SHA256" != "$SRC_SHA" ]]; then
  fail 1 "committed blob sha mismatch"
fi

# F4: CAS update-ref after successful read-back (old value required when present).
if [[ -n "$OLD_REF" ]]; then
  git update-ref "refs/heads/${BRANCH}" "$COMMIT" "$OLD_REF"
else
  git update-ref "refs/heads/${BRANCH}" "$COMMIT"
fi

# Push ONLY the hard-coded refspec. No --force, no + prefix, no other refs.
REFSPEC="${COMMIT}:${REFSPEC_DST}"
if [[ "$REFSPEC" != "${COMMIT}:refs/heads/bench/evidence" ]]; then
  fail 1 "refused non-hardcoded refspec"
fi
if ! git push "$REMOTE_NAME" "$REFSPEC"; then
  fail 1 "push non-fast-forward or rejected: ${REFSPEC}"
fi

emit_json true "$RUN_ID" "$RELPATH" "$BRANCH" "$COMMIT" "$BRANCH_SHA256" ""
