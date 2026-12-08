#!/usr/bin/env bash
# Converge every repo's SETTINGS on the values declared in
# scripts/repo-settings.conf, and report everything else it can see.
#
# Third reconciler, same model as sync-gh-actions-credentials.sh and
# sync-gh-repo-rulesets.sh: desired state in git, live state on GitHub,
# this script the reconciler. Settings are properties of the repository
# object itself (PATCH /repos/{org}/{repo}) — a ruleset rejects the
# wrong action at press time, a setting removes the button, and where
# both exist they must say the same thing.
#
# Usage:
#   scripts/sync-gh-repo-settings.sh --seed      snapshot every repo's live
#                                             settings into .secrets/state/
#                                             (adopt from reality, then
#                                             declare what should hold)
#   scripts/sync-gh-repo-settings.sh --dry-run   report only, change nothing
#   scripts/sync-gh-repo-settings.sh             PATCH every declared setting
#                                             that differs
#
# SYNC_REPOS=only:r1,r2 (the scope grammar of lib/scope.sh) narrows a run
# to those repos; it then touches nothing else, org-level state included.
#
# Unlike rulesets there is no unmanaged-object report: the repository
# object carries dozens of server-owned fields, and "not declared" is
# the ordinary state of most of them, not drift. A setting the current
# plan does not expose (the GET returns null for it) is a NOTE, never a
# MANUAL — there is nothing to converge until the plan changes, and the
# line stops printing the day it does. Exit 0 when converged, 1 when
# drift remains, 2 when the org's repo listing cannot be read, 3 when
# the only problem is a repo whose settings it was refused, or a
# private repo the listing lacks (UNREAD, lib/private-repos.sh).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF="${SYNC_SETTINGS_CONF:-$REPO_ROOT/scripts/repo-settings.conf}"
STATE_DIR="${SYNC_SETTINGS_STATE_DIR:-$REPO_ROOT/.secrets/state/repo-settings}"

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
# shellcheck source=scripts/lib/scope.sh disable=SC1091
. "$(dirname "$0")/lib/scope.sh"
sync_repos_check

DRIFT=0
# shellcheck disable=SC2034 # raised by lib/report.sh's unread
UNREAD=0

# shellcheck source=scripts/lib/report.sh disable=SC1091
. "$(dirname "$0")/lib/report.sh"
# shellcheck source=scripts/lib/gh-read.sh disable=SC1091
. "$(dirname "$0")/lib/gh-read.sh"
# shellcheck source=scripts/lib/private-repos.sh disable=SC1091
. "$(dirname "$0")/lib/private-repos.sh"

# ------------------------------------------------- declaration parsing

S_KEYS=()
declare -A S_VALUE=() S_SCOPE=()
for entry in "${SETTINGS[@]}"; do
    IFS='|' read -r key value scope <<<"$entry"
    case "$scope" in all | only:* | except:*) ;; *)
        echo "Bad scope '$scope' in: $entry (all | only:r1,r2 | except:r1,r2)" >&2
        exit 2
        ;;
    esac
    S_KEYS+=("$key")
    S_VALUE[$key]=$value
    S_SCOPE[$key]=$scope
done

repo_in_scope() {
    local repo=$1 s="${S_SCOPE[$2]}" x
    case "${s%%:*}" in
        all) return 0 ;;
        only)
            for x in $(tr ',' ' ' <<<"${s#*:}"); do
                [[ "$x" == "$repo" ]] && return 0
            done
            return 1
            ;;
        except)
            for x in $(tr ',' ' ' <<<"${s#*:}"); do
                [[ "$x" == "$repo" ]] && return 1
            done
            return 0
            ;;
    esac
}

# Booleans PATCH as real JSON booleans (-F); anything else as a string.
field_flag() {
    case "$1" in true | false) echo "-F" ;; *) echo "-f" ;; esac
}

# ------------------------------------------------------------ live state

REPOS="$(gh api "orgs/$ORG/repos" --paginate \
    --jq '.[] | select(.archived | not) | "\(.name) \(.visibility)"')" ||
    sync_read_refused "orgs/$ORG/repos" "the org's repo listing"

private_repos_check REPOS "$(sync_repos_scope)"

# A narrowed run sees only its repos (lib/scope.sh, SYNC_REPOS), and
# a repo it names that the listing lacks is MANUAL, unless the check
# above printed it as UNREAD.
sync_repos_narrow REPOS

# Read one repo's settings into `body`; a refused read is UNREAD.
read_repo_body() {
    body=""
    gh_read body "$1 repository settings" "repos/$ORG/$1"
}

# The slice of the repository object this reconciler is about — seeds
# stay readable and diffs stay meaningful.
SEED_FILTER='{delete_branch_on_merge, allow_merge_commit,
  allow_squash_merge, allow_rebase_merge, allow_auto_merge,
  allow_update_branch, has_issues, has_projects, has_wiki,
  has_discussions}'

# ------------------------------------------------------------------ seed

if [[ "$MODE" == "seed" ]]; then
    mkdir -p "$STATE_DIR"
    while read -r repo _; do
        [[ -z "$repo" ]] && continue
        read_repo_body "$repo" || continue
        jq -S "$SEED_FILTER" <<<"$body" >"$STATE_DIR/$repo.json"
    done <<<"$REPOS"
    echo "Seeded $STATE_DIR — one settings snapshot per repo."
    echo "Declare the values that should hold in $CONF to manage them."
    seed_verdict
fi

# ------------------------------------------------------- per-repo state

while read -r repo _; do
    [[ -z "$repo" ]] && continue
    echo "== repo: $repo =="

    read_repo_body "$repo" || continue

    for key in "${S_KEYS[@]}"; do
        repo_in_scope "$repo" "$key" || continue
        want="${S_VALUE[$key]}"
        have="$(jq -r ".$key" <<<"$body")"
        if [[ "$have" == "null" ]]; then
            # The plan does not expose this property. Nothing to
            # converge until it does — and this line stops printing the
            # day the plan changes, with no edit here.
            note "$repo $key: not exposed on the current plan — nothing to converge"
        elif [[ "$have" == "$want" ]]; then
            ok "$repo $key = $want"
        else
            apply "$repo $key: $have, declared $want" \
                gh api -X PATCH "repos/$ORG/$repo" \
                "$(field_flag "$want")" "$key=$want" --silent
        fi
    done
done <<<"$REPOS"

# ---------------------------------------------------------------- verdict

echo
if [[ "$DRIFT" -eq 0 ]]; then
    unread_verdict
    echo "Converged: every repo's settings match the declared state."
else
    echo "Drift remains — see DRIFT/MANUAL lines above."
    exit 1
fi
