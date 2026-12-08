#!/usr/bin/env bash
# Converge the org's entire Actions credential surface — variables,
# secrets, and app installation coverage, org-level and per-repo — on
# the state declared in scripts/actions-credentials.conf, and report
# everything it cannot fix itself.
#
# Why a script: GitHub Free does not expose org-level variables or
# secrets to private repositories, so every private repo needs its own
# copy of each credential. Hand-copying a multi-line private key
# through a browser form mangles it, and OpenSSL then refuses the key
# (ERR_OSSL_UNSUPPORTED); a stale repo-level override left behind makes
# that repo mint tokens as the wrong app. A script copies the same file
# everywhere and names every copy it did not make.
#
# Each credential is declared exactly once, with a scope (see the conf
# for the grammar): `all` fans out org-wide, `only:` pins it to named
# repos, `except:` is org-wide minus named repos via visibility
# `selected`, recomputed every run. The inventory is total: every
# variable and secret found anywhere is either accounted for by its
# declaration or reported as drift. Nothing lives online unaccounted
# for — that is what keeps next quarter's mystery credential from
# existing.
#
# The conf is the org's, not the template's: the template stamps no
# actions-credentials.conf, because its credentials (app IDs, keys, the
# variables the workflows read) are one org's values. The org writes it
# (pandoscope generates it from the org file); until it exists, this
# script stops at sourcing it.
#
# Usage:
#   scripts/sync-gh-actions-credentials.sh --seed      snapshot everything readable
#                                                   into .secrets/state/ and lay
#                                                   out placeholders for secret
#                                                   material
#   scripts/sync-gh-actions-credentials.sh --dry-run   report only, change nothing
#   scripts/sync-gh-actions-credentials.sh             fix what is detectably wrong
#   scripts/sync-gh-actions-credentials.sh --force     also overwrite every managed
#                                                   secret from .secrets/ (secret
#                                                   values cannot be compared, so
#                                                   only --force rewrites one that
#                                                   already exists), and delete
#                                                   misplaced secrets
#
# Reports name variables and their (non-secret) values; secret CONTENT
# never appears anywhere. Exit 0 when converged, 1 when drift remains,
# 2 when the org's repo listing cannot be read, 3 when the only problem
# is a read it was refused, or a private repo the listing lacks
# (UNREAD, lib/private-repos.sh).
#
# SYNC_REPOS=only:r1,r2 (the scope grammar of lib/scope.sh) narrows a run
# to those repos; it then touches nothing else, org-level state included,
# except that it adds those repos to the managed app's installation (an
# org-level object) where the app does not cover them yet.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF="${SYNC_CREDENTIALS_CONF:-$REPO_ROOT/scripts/actions-credentials.conf}"
SECRETS_DIR="${SYNC_CREDENTIALS_SECRETS_DIR:-$REPO_ROOT/.secrets}"
# shellcheck disable=SC2034 # read by lib/gh-credentials-seed.sh
STATE_DIR="$SECRETS_DIR/state"

MODE="apply"
case "${1:-}" in
    --dry-run) MODE="dry-run" ;;
    --force) MODE="force" ;;
    --seed) MODE="seed" ;;
    "") ;;
    *)
        echo "Unknown option: $1" >&2
        echo "Usage: $0 [--seed|--dry-run|--force]" >&2
        exit 2
        ;;
esac

# shellcheck disable=SC1090 # config path is caller-overridable
source "$CONF"

# ------------------------------------------------- declaration parsing

# shellcheck source=scripts/lib/scope.sh disable=SC1091
. "$(dirname "$0")/lib/scope.sh"
sync_repos_check
# --seed snapshots the whole org; narrowed, it would skip the snapshot
# and fall through to the per-repo phase, which applies fixes.
if [[ "$MODE" == "seed" ]] && sync_repos_narrowed; then
    echo "SYNC_REPOS narrows a converging run; --seed snapshots the whole org and takes none" >&2
    exit 2
fi

declare -A C_KIND=() C_SCOPE=() C_VALUE=()

# State the phases hand to each other: converge_org fills these and
# converge_repos reads them, so they are the entry point's, not either
# phase's. Declared here because `declare -A` inside a function is
# local, and a local table read from the next phase is an unbound
# subscript rather than an empty one.
# shellcheck disable=SC2034 # filled and read by lib/gh-credentials-*.sh
declare -A ORG_HAS=() ORG_VIS=() ORG_SECRET_VIS=() WANT=()
# Whether the org level is known good, which lets converge_repos delete
# a public repo's shadowing copy. converge_org decides it; false until
# then, so a run that skips it (a narrowed one) claims nothing about the
# org and reports a shadow instead of deleting what may be the only
# working copy.
# shellcheck disable=SC2034 # read by lib/gh-credentials-repos.sh
ORG_CONVERGED=false
C_NAMES=()
for entry in "${CREDENTIALS[@]}"; do
    IFS='|' read -r kind name scope value <<<"$entry"
    case "$kind" in var | secret) ;; *)
        echo "Bad kind '$kind' in: $entry" >&2
        exit 2
        ;;
    esac
    if ! scope_valid "$scope"; then
        echo "Bad scope '$scope' in: $entry (all | only:r1,r2 | except:r1,r2)" >&2
        exit 2
    fi
    C_KIND[$name]=$kind
    C_SCOPE[$name]=$scope
    C_VALUE[$name]=$value
    C_NAMES+=("$name")
done

declared() { [[ -n "${C_KIND[$1]:-}" ]]; }

# An org-level copy covers every scope but `only`, which names its
# repos and gets repo-level copies alone.
org_scoped() { [[ "$(scope_kind "${C_SCOPE[$1]}")" != "only" ]]; }

# Does this repo need its own repo-level copy of the credential?
# An org-level copy does not reach a private repo, so a private repo
# the scope admits needs one of its own; a public repo is covered by
# the org copy unless the scope named it explicitly.
repo_needs_copy() {
    local repo=$1 visibility=$2 scope="${C_SCOPE[$3]}"
    case "$(scope_kind "$scope")" in
        all | except) [[ "$visibility" == "private" ]] && scope_admits "$repo" "$scope" ;;
        only) scope_admits "$repo" "$scope" ;;
    esac
}

# Does any repo of this run carry its own copy of the credential? A
# narrowed run resolves only those (lib/gh-credentials-org.sh).
admitted_repos_need() {
    local repo visibility
    while read -r repo visibility _; do
        [[ -z "$repo" ]] && continue
        repo_needs_copy "$repo" "$visibility" "$1" && return 0
    done <<<"$REPOS"
    return 1
}

DRIFT=0
# shellcheck disable=SC2034 # raised by lib/report.sh's unread
UNREAD=0

# shellcheck source=scripts/lib/report.sh disable=SC1091
. "$(dirname "$0")/lib/report.sh"
# shellcheck source=scripts/lib/gh-read.sh disable=SC1091
. "$(dirname "$0")/lib/gh-read.sh"
# shellcheck source=scripts/lib/private-repos.sh disable=SC1091
. "$(dirname "$0")/lib/private-repos.sh"

secret_file() {
    local name=$1 file="$SECRETS_DIR/${C_VALUE[$1]}"
    # -s, not -f: --seed lays out empty placeholders, and an empty file
    # uploaded as a secret would replace a working credential with
    # nothing.
    [[ -s "$file" ]] && { echo "$file"; return 0; }
    return 1
}

# ------------------------------------------------------------ live state
# One LIST call per surface instead of a probe per name: fewer round
# trips, and — the real point — the inventory is complete, so names
# nobody declared cannot hide.

# "name visibility id" per line, archived repos excluded.
REPOS="$(gh api "orgs/$ORG/repos" --paginate \
    --jq '.[] | select(.archived | not) | "\(.name) \(.visibility) \(.id)"')" ||
    sync_read_refused "orgs/$ORG/repos" "the org's repo listing"

private_repos_check REPOS "$(sync_repos_scope)"

# Every public repo, for computing `except` selections.
# shellcheck disable=SC2034 # read by lib/gh-credentials-live.sh
PUBLIC_REPOS="$(awk '$2 == "public" { print $1 }' <<<"$REPOS")"

# A narrowed run sees only its repos (lib/scope.sh, SYNC_REPOS), and
# a repo it names that the listing lacks is MANUAL, unless the check
# above printed it as UNREAD.
sync_repos_narrow REPOS

# shellcheck source=scripts/lib/gh-credentials-live.sh disable=SC1091
. "$(dirname "$0")/lib/gh-credentials-live.sh"

# ------------------------------------------------------------------ seed
# shellcheck source=scripts/lib/gh-credentials-seed.sh disable=SC1091
. "$(dirname "$0")/lib/gh-credentials-seed.sh"

# A narrowed run leaves the org-level state and the seed alone.
sync_repos_narrowed || seed_credentials

# ------------------------------------------------------- org-level state
# shellcheck source=scripts/lib/gh-credentials-org.sh disable=SC1091
. "$(dirname "$0")/lib/gh-credentials-org.sh"

# A narrowed run reads the org's variables for the values its repos
# take from there, and writes and reports nothing at org level but the
# app installation's coverage of its own repos (converge_repos).
if sync_repos_narrowed; then
    read_org_vars
    resolve_wanted_vars
else
    converge_org
fi

# ------------------------------------------------------- per-repo state
# shellcheck source=scripts/lib/gh-credentials-repos.sh disable=SC1091
. "$(dirname "$0")/lib/gh-credentials-repos.sh"

converge_repos

# ---------------------------------------------------------------- verdict

echo
if [[ "$DRIFT" -eq 0 ]]; then
    unread_verdict
    echo "Converged: everything checked is in the desired state."
else
    echo "Drift remains — see DRIFT/MANUAL lines above."
    exit 1
fi
