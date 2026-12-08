#!/usr/bin/env bash
# Converge every repo's rulesets on the canonical bodies declared in
# scripts/repo-rulesets.conf, and report everything else.
#
# Why a script: GitHub Free has no org-level rulesets, so "require this
# everywhere" otherwise means hand-syncing N repos and hoping — the
# same shape of drift the credentials sync (sync-gh-actions-credentials.sh)
# exists to kill. Same model: desired state in git, live state on
# GitHub, this script the reconciler.
#
# Usage:
#   scripts/sync-gh-repo-rulesets.sh --seed      snapshot every repo's live
#                                             rulesets into .secrets/state/
#                                             (normalized — promote one to
#                                             scripts/rulesets/ to manage it)
#   scripts/sync-gh-repo-rulesets.sh --dry-run   report only, change nothing
#   scripts/sync-gh-repo-rulesets.sh             create missing, update
#                                             differing, delete out-of-scope
#                                             managed rulesets
#
# SYNC_REPOS=only:r1,r2 (the scope grammar of lib/scope.sh) narrows a run
# to those repos; it then touches nothing else, org-level state included.
#
# Unmanaged rulesets (no canonical file names them) are reported, never
# deleted — destruction of somebody's hand-made rule stays a human's
# call. Exit 0 when converged, 1 when drift remains, 2 when the org's
# repo listing cannot be read, 3 when the only problem is a read it was
# refused, or a private repo the listing lacks (UNREAD,
# lib/private-repos.sh).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF="${SYNC_RULESETS_CONF:-$REPO_ROOT/scripts/repo-rulesets.conf}"
RULESETS_DIR="${SYNC_RULESETS_DIR:-$REPO_ROOT/scripts/rulesets}"
STATE_DIR="${SYNC_RULESETS_STATE_DIR:-$REPO_ROOT/.secrets/state/rulesets}"

MODE="apply"
case "${1:-}" in
    --dry-run) MODE="dry-run" ;;
    --seed) MODE="seed" ;;
    "") ;;
    *)
        echo "Unknown option: $1" >&2
        echo "Usage: $0 [--seed|--dry-run]" >&2
        exit 2
        ;;
esac

# shellcheck disable=SC1090 # config path is caller-overridable
source "$CONF"

DRIFT=0
# shellcheck disable=SC2034 # raised by lib/report.sh's unread
UNREAD=0

# shellcheck source=scripts/lib/report.sh disable=SC1091
. "$(dirname "$0")/lib/report.sh"
# shellcheck source=scripts/lib/gh-read.sh disable=SC1091
. "$(dirname "$0")/lib/gh-read.sh"
# shellcheck source=scripts/lib/private-repos.sh disable=SC1091
. "$(dirname "$0")/lib/private-repos.sh"

# shellcheck source=scripts/lib/scope.sh disable=SC1091
. "$(dirname "$0")/lib/scope.sh"
sync_repos_check

# The API decorates a ruleset with server-owned fields and returns
# rules in its own order; strip and sort so live and canonical compare
# byte-for-byte. Seeded snapshots go through the same filter, so a
# promoted snapshot is already in canonical form.
normalize() {
    jq -S 'del(.id, .node_id, .source, .source_type, .created_at,
               .updated_at, ._links, .current_user_can_bypass)
           | .rules |= (. // [] | sort_by(.type))
           | .bypass_actors |= (. // [])'
}

# ------------------------------------------------- declaration parsing

declare -A R_SCOPE=() R_FILE=()
R_NAMES=()
for entry in "${RULESETS[@]}"; do
    IFS='|' read -r file scope <<<"$entry"
    if ! scope_valid "$scope"; then
        echo "Bad scope '$scope' in: $entry (all | only:r1,r2 | except:r1,r2)" >&2
        exit 2
    fi
    path="$RULESETS_DIR/$file"
    if [[ ! -f "$path" ]]; then
        echo "Canonical ruleset file missing: $path" >&2
        exit 2
    fi
    name="$(jq -r .name "$path")"
    R_SCOPE[$name]=$scope
    R_FILE[$name]=$path
    R_NAMES+=("$name")
done

declared() { [[ -n "${R_SCOPE[$1]:-}" ]]; }
repo_in_scope() { scope_admits "$1" "${R_SCOPE[$2]}"; }

# ------------------------------------------------------------ live state

REPOS="$(gh api "orgs/$ORG/repos" --paginate \
    --jq '.[] | select(.archived | not) | "\(.name) \(.visibility)"')" ||
    sync_read_refused "orgs/$ORG/repos" "the org's repo listing"

private_repos_check REPOS "$(sync_repos_scope)"

# A narrowed run sees only its repos (lib/scope.sh, SYNC_REPOS), and
# a repo it names that the listing lacks is MANUAL, unless the check
# above printed it as UNREAD.
sync_repos_narrow REPOS

# The words of the forge's refusal of a private repo's rulesets under
# GitHub Free; the pandoscope CLI matches the same words (PLAN_REFUSAL).
PLAN_REFUSAL="Upgrade to GitHub Pro"

# Read one repo's "id name" ruleset pairs into `index`. The list
# endpoint omits the rule bodies, so convergence fetches each by id.
read_ruleset_index() {
    local repo=$1 visibility=$2
    index=""
    gh_try index "repos/$ORG/$repo/rulesets" --paginate \
        --jq '.[] | "\(.id) \(.name)"' && return 0
    if [[ "$visibility" == "private" && "$GH_REASON" == *"$PLAN_REFUSAL"* ]]; then
        # Not a token problem: rulesets do not exist for private
        # repos on the Free plan, so the API refuses the listing.
        # Not drift either — there is nothing to converge until the
        # plan changes, at which point this branch stops firing and
        # the repo joins the sync automatically. Any other refusal
        # is UNREAD, on a private repo as on a public one.
        note "$repo: rulesets are unavailable on private repos under the current GitHub plan — nothing to converge"
    else
        unread "$repo rulesets (repos/$ORG/$repo/rulesets): $GH_REASON"
    fi
    return 1
}

# Read one ruleset's body into `body`: repo, id, name.
read_ruleset_body() {
    body=""
    gh_read body "$1 ruleset '$3'" "repos/$ORG/$1/rulesets/$2"
}

# ------------------------------------------------------------------ seed

if [[ "$MODE" == "seed" ]]; then
    while read -r repo visibility _; do
        [[ -z "$repo" ]] && continue
        read_ruleset_index "$repo" "$visibility" || continue
        mkdir -p "$STATE_DIR/$repo"
        while read -r id name; do
            [[ -z "$id" ]] && continue
            read_ruleset_body "$repo" "$id" "$name" || continue
            normalize <<<"$body" >"$STATE_DIR/$repo/$name.json"
        done <<<"$index"
    done <<<"$REPOS"
    echo "Seeded $STATE_DIR — one normalized JSON per live ruleset, per repo."
    echo "Promote one to $RULESETS_DIR/ and declare it in the conf to manage it."
    seed_verdict
fi

# ------------------------------------------------------- per-repo state

while read -r repo visibility _; do
    [[ -z "$repo" ]] && continue
    echo "== repo: $repo =="

    read_ruleset_index "$repo" "$visibility" || continue

    declare -A LIVE_ID=()
    while read -r id name; do
        [[ -z "$id" ]] && continue
        LIVE_ID[$name]=$id
    done <<<"$index"

    for name in "${R_NAMES[@]}"; do
        want="$(normalize <"${R_FILE[$name]}")"
        if repo_in_scope "$repo" "$name"; then
            if [[ -z "${LIVE_ID[$name]:-}" ]]; then
                apply "$repo ruleset '$name': missing" \
                    gh api -X POST "repos/$ORG/$repo/rulesets" \
                    --input "${R_FILE[$name]}" --silent
            elif read_ruleset_body "$repo" "${LIVE_ID[$name]}" "$name"; then
                have="$(normalize <<<"$body")"
                if [[ "$have" == "$want" ]]; then
                    ok "$repo ruleset '$name'"
                else
                    apply "$repo ruleset '$name': differs from the canonical body" \
                        gh api -X PUT "repos/$ORG/$repo/rulesets/${LIVE_ID[$name]}" \
                        --input "${R_FILE[$name]}" --silent
                fi
            fi
        elif [[ -n "${LIVE_ID[$name]:-}" ]]; then
            # The canonical body is in git, so deleting an out-of-scope
            # copy loses nothing that cannot be re-applied.
            apply "$repo ruleset '$name': outside the ruleset's scope '${R_SCOPE[$name]}'" \
                gh api -X DELETE "repos/$ORG/$repo/rulesets/${LIVE_ID[$name]}" --silent
        fi
    done

    for name in "${!LIVE_ID[@]}"; do
        declared "$name" && continue
        drift "$repo ruleset '$name': not declared in the config — promote its seed snapshot to $RULESETS_DIR/ or delete it"
    done
done <<<"$REPOS"

# ---------------------------------------------------------------- verdict

echo
if [[ "$DRIFT" -eq 0 ]]; then
    unread_verdict
    echo "Converged: every repo's rulesets match the declared state."
else
    echo "Drift remains — see DRIFT/MANUAL lines above."
    exit 1
fi
