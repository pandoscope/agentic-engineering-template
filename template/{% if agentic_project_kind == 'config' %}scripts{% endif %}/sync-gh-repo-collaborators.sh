#!/usr/bin/env bash
# Hold every non-owner collaborator at the managed role on each private
# repo where the merge bot merges. Why: repo-collaborators.conf.
#
# This script is the fourth reconciler, after the credentials, rulesets
# and settings syncs: desired state lives in git, live state on GitHub,
# and the script reconciles the two. It declares no scope of its own.
# A repo is in scope when it is private and carries the SWITCH
# variable. The rendered bot-merge workflow checks the same two facts
# before it merges, so humans lose write exactly where the bot gains it.
#
# Usage:
#   scripts/sync-gh-repo-collaborators.sh --dry-run   report only
#   scripts/sync-gh-repo-collaborators.sh             PUT every drifting role
#
# Org owners keep admin on every repo, whatever this script does. No
# script can change that, so this one names them as NOTE, never DRIFT.
# It exits 0 when converged, 1 when drift remains, 2 when it cannot
# read the org's repos or owners, and 3 when the only problem is a
# repo's read it was refused, or a private repo the listing lacks
# (UNREAD, lib/private-repos.sh).
#
# SYNC_REPOS=only:r1,r2 (the scope grammar of lib/scope.sh) narrows a run
# to those repos; it then touches nothing else, org-level state included.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF="${SYNC_COLLABORATORS_CONF:-$REPO_ROOT/scripts/repo-collaborators.conf}"

MODE="apply"
# shellcheck disable=SC2034 # MODE is read by lib/report.sh's apply
case "${1:-}" in
    --dry-run) MODE="dry-run" ;;
    "") ;;
    *)
        echo "Unknown option: $1" >&2
        echo "Usage: $0 [--dry-run]" >&2
        exit 2
        ;;
esac

# shellcheck disable=SC1090 # config path is caller-overridable
source "$CONF"
# shellcheck source=scripts/lib/report.sh disable=SC1091
source "$REPO_ROOT/scripts/lib/report.sh"
# shellcheck source=scripts/lib/gh-read.sh disable=SC1091
. "$(dirname "$0")/lib/gh-read.sh"
# shellcheck source=scripts/lib/private-repos.sh disable=SC1091
. "$(dirname "$0")/lib/private-repos.sh"
# shellcheck source=scripts/lib/scope.sh disable=SC1091
. "$(dirname "$0")/lib/scope.sh"
sync_repos_check

DRIFT=0
# shellcheck disable=SC2034 # raised by lib/report.sh's unread
UNREAD=0

# ------------------------------------------------------------ live state

REPOS="$(gh api "orgs/$ORG/repos" --paginate \
    --jq '.[] | select(.archived | not) | "\(.name) \(.visibility)"')" ||
    sync_read_refused "orgs/$ORG/repos" "the org's repo listing"

private_repos_check REPOS "$(sync_repos_scope)"

# A narrowed run sees only its repos (lib/scope.sh, SYNC_REPOS), and
# a repo it names that the listing lacks is MANUAL, unless the check
# above printed it as UNREAD.
sync_repos_narrow REPOS

OWNERS="$(gh api "orgs/$ORG/members?role=admin" --paginate --jq '.[].login')" ||
    sync_read_refused "orgs/$ORG/members?role=admin" "the org's owners"

is_owner() {
    grep -qx "$1" <<<"$OWNERS"
}

# Is the switch of this repo readable, and is it set? Puts "yes" or
# "no" in `switched`; a refused read is UNREAD and returns 1, never "not
# switched". The function captures the listing first, because `grep -q`
# on a live pipe closes the pipe on its first match; under pipefail the
# producer then dies of SIGPIPE, and that death reads as "not switched".
read_switch() {
    local listing
    gh_read listing "$1 actions variables" "repos/$ORG/$1/actions/variables" --paginate \
        --jq '.variables[] | "\(.name)=\(.value)"' || return 1
    switched=no
    grep -qx "$SWITCH=true" <<<"$listing" && switched=yes
    return 0
}

set_role() {
    gh api -X PUT "repos/$ORG/$1/collaborators/$2" -f "permission=$MANAGED_ROLE" --silent
}

# ------------------------------------------------------- per-repo state

while read -r repo visibility _; do
    [[ -z "$repo" ]] && continue
    switched=no
    if [[ "$visibility" == "private" ]]; then
        read_switch "$repo" || continue
    fi
    if [[ "$switched" == no ]]; then
        ok "$repo: not switched, collaborators left alone"
        continue
    fi
    echo "== repo: $repo =="
    collaborators=""
    gh_read collaborators "$repo collaborators" "repos/$ORG/$repo/collaborators?affiliation=direct" \
        --paginate --jq '.[] | "\(.login) \(.role_name)"' || continue
    while read -r login role; do
        [[ -z "$login" ]] && continue
        if is_owner "$login"; then
            note "$repo $login: org owner keeps admin. The bot is a convenience for owners and a rule for everyone else"
        elif [[ "$role" == "$MANAGED_ROLE" ]]; then
            ok "$repo $login = $MANAGED_ROLE"
        else
            apply "$repo $login: $role, declared $MANAGED_ROLE" set_role "$repo" "$login"
        fi
    done <<<"$collaborators"
done <<<"$REPOS"

# ---------------------------------------------------------------- verdict

echo
if [[ "$DRIFT" -eq 0 ]]; then
    unread_verdict
    echo "Converged: every switched repo holds its non-owners at $MANAGED_ROLE."
else
    echo "Drift remains. See the DRIFT and MANUAL lines above."
    exit 1
fi
