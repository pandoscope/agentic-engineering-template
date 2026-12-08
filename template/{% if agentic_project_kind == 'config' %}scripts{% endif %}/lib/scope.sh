#!/usr/bin/env bash
# The scope grammar every per-repo converger declares against.
#
#     all              every repo in the org
#     only:r1,r2       exactly these
#     except:r1,r2     every repo but these
#
# One grammar, one parser. It was written twice — once for the
# credentials sync, once for the rulesets sync, whose config file says
# "same grammar as the credentials sync" — and a grammar spelled out in
# two places is one that can mean two things.
#
# These take the scope STRING, not a credential or ruleset name, so the
# caller keeps its own declaration table and this file stays ignorant
# of it. Sourced, never executed.

# The word before the colon: all, only, or except.
scope_kind() { echo "${1%%:*}"; }

# The listed repos, space-separated. Empty for `all`, which lists none.
scope_repos() {
    local scope=$1
    [[ "$scope" == *:* ]] && tr ',' ' ' <<<"${scope#*:}"
    return 0
}

# Is this repo one of the listed ones? Asks about the list itself, not
# about admission — `except:a` lists `a` and admits everything else.
scope_lists() {
    local repo=$1 scope=$2 listed
    for listed in $(scope_repos "$scope"); do
        [[ "$listed" == "$repo" ]] && return 0
    done
    return 1
}

# Does the scope admit this repo?
scope_admits() {
    local repo=$1 scope=$2
    case "$(scope_kind "$scope")" in
        all) return 0 ;;
        only) scope_lists "$repo" "$scope" ;;
        except) ! scope_lists "$repo" "$scope" ;;
    esac
}

# Refuse a scope the grammar does not cover, naming the whole grammar:
# a typo here silently narrows what a sync touches, and a converger
# that skips a repo looks exactly like one that found it converged.
scope_valid() {
    case "$1" in all | only:* | except:*) return 0 ;; esac
    return 1
}

# SYNC_REPOS narrows one run of a per-repo converger to the repos its
# scope admits. Unset means `all`. A narrowed
# run touches nothing outside those repos, org-level state included,
# with one exception: the credentials sync adds an admitted repo to its
# managed app's installation, an org-level object, and adds no other
# repo. Narrowing a conf's scopes instead would read every other repo
# as out of scope, and the rulesets sync deletes what it finds out of
# scope.
sync_repos_scope() { echo "${SYNC_REPOS:-all}"; }

sync_repos_narrowed() { [[ "$(sync_repos_scope)" != all ]]; }

# Callers that narrow a run (pandoscope's `repo sync`) require this
# value before they pass SYNC_REPOS; bump it when the narrowing's
# meaning or the report a caller reads changes, so a caller pinned to
# the old meaning refuses. 2: a refused read prints an UNREAD line, and
# a run whose only problem is UNREAD lines exits 3 (lib/report.sh).
# shellcheck disable=SC2034 # read by those callers, not by this repo
SYNC_REPOS_CONTRACT=2

# Refuse a SYNC_REPOS outside the grammar, or one that lists no repo,
# before anything is read: either would narrow the run to nothing and
# report it converged.
sync_repos_check() {
    local scope
    scope="$(sync_repos_scope)"
    if ! scope_valid "$scope"; then
        echo "SYNC_REPOS='$SYNC_REPOS' is not a scope; use all, only:r1,r2 or except:r1,r2" >&2
        exit 2
    fi
    if [[ "$scope" != all && -z "$(scope_repos "$scope" | tr -d ' ')" ]]; then
        echo "SYNC_REPOS='$SYNC_REPOS' names no repo; use all, only:r1,r2 or except:r1,r2" >&2
        exit 2
    fi
}

# Stop on a read the run cannot do without, such as the org's repo
# listing that every narrowed run filters: exit 2, as a refused
# SYNC_REPOS does. Under `set -e` a failed read would exit 1, which is
# the code for "drift remains", with no line saying why.
#     REPOS="$(gh api "orgs/$ORG/repos" ...)" || sync_read_refused "orgs/$ORG/repos" "the org's repo listing"
sync_read_refused() {
    echo "error: cannot read $1 ($2) with this token; nothing was checked" >&2
    exit 2
}

# The "name ..." lines on stdin whose repo the run's scope admits.
sync_repos_filter() {
    local scope line
    scope="$(sync_repos_scope)"
    while IFS= read -r line; do
        [[ -z "$line" ]] && continue
        scope_admits "${line%% *}" "$scope" && printf '%s\n' "$line"
    done
    return 0
}

# Narrow the listing held in the variable named $1 to the run's scope,
# in place, and report as MANUAL each repo an `only:` scope names that
# the listing lacks: a typo, the wrong case or a repo created seconds
# ago would otherwise leave nothing to check and a run that reads as
# converged. Names match exactly, as GitHub lists them; a match in
# another case is named in the line, never taken. A repo the private
# check already printed as UNREAD (lib/private-repos.sh) gets no MANUAL
# line. Runs in the caller's shell (not in $(...)), so its `manual`
# raises the caller's DRIFT.
sync_repos_narrow() {
    local var=$1 scope listed named hint other
    scope="$(sync_repos_scope)"
    listed="$(awk '{ print $1 }' <<<"${!var}")"
    printf -v "$var" '%s' "$(sync_repos_filter <<<"${!var}")"
    [[ "$(scope_kind "$scope")" == only ]] || return 0
    for named in $(scope_repos "$scope"); do
        grep -qxF -- "$named" <<<"$listed" && continue
        grep -qxF -- "$named" <<<"${PRIVATE_REPOS_UNREAD:-}" && continue
        hint=""
        other="$(grep -ixF -m1 -- "$named" <<<"$listed" || true)"
        [[ -n "$other" ]] && hint=" (the listing has '$other'; names match exactly)"
        manual "$named: named by SYNC_REPOS but not in the org's repo listing (archived repos are left out), so nothing was checked for it. Check the name$hint, or rerun if the repo was just created"
    done
}
