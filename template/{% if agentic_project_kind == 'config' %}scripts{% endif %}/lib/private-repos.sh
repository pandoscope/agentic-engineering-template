#!/usr/bin/env bash
# Whether the org's repo listing reached the private repositories.
#
# A token that cannot see a private repository lists the rest of the
# org and leaves that one out, without an error. A per-repo reconciler
# then checks fewer repos than the org holds and reads as converged.
# This check says so, as UNREAD:
#
#   1. gh's token names its scopes and `repo` is not among them: one
#      UNREAD line for the private repositories, with the refresh.
#   2. Otherwise each repository the org file declares private and the
#      listing lacks is UNREAD.
#   3. Neither: no line. An org without private repositories reads
#      clean.
#
# The org file is org.yml at the repository root (SYNC_ORG_FILE
# overrides it). pandoscope writes it, and a repository is private
# unless its entry says `private: false`. The confs know no
# visibility. A file for another org than $ORG declares nothing.
#
# The caller sources lib/report.sh, lib/gh-read.sh and lib/scope.sh
# and owns `ORG`. Sourced, never executed.

PRIVATE_REPOS_ORG_FILE="${SYNC_ORG_FILE:-$(dirname "${BASH_SOURCE[0]}")/../../org.yml}"

# The repositories private_repos_check reported UNREAD, one per line.
# sync_repos_narrow (lib/scope.sh) prints no MANUAL line for them.
PRIVATE_REPOS_UNREAD=""

# The repositories the org file declares private for $ORG, one per
# line. Reads the file's top-level `org` and the `name` and `private`
# keys of each entry under `repos`, as pandoscope writes them.
private_repos_declared() {
    [[ -f "$PRIVATE_REPOS_ORG_FILE" ]] || return 0
    awk -v org="$ORG" '
        # A scalar without its trailing comment and its quotes.
        function scalar(text) {
            sub(/[ \t]+#.*$/, "", text)
            gsub(/^[ \t]+|[ \t]+$/, "", text)
            if (text ~ /^\042.*\042$/ || text ~ /^\047.*\047$/)
                text = substr(text, 2, length(text) - 2)
            return text
        }
        # End the entry read so far; keep its name when it is private.
        function end_entry() {
            if (name != "" && private) names = names name "\n"
            name = ""
            private = 1
        }
        BEGIN { private = 1 }
        /^[^ \t#-]/ {
            if (in_repos) end_entry()
            in_repos = /^repos:/
            if (/^org:/) file_org = scalar(substr($0, 5))
            next
        }
        !in_repos { next }
        {
            # "- " opens an entry; its keys sit at the column after it.
            if (match($0, /^[ \t]*-[ \t]+/)) {
                end_entry()
                indent = RLENGTH
            } else {
                match($0, /^[ \t]*/)
                if (RLENGTH != indent) next
            }
            key = substr($0, RLENGTH + 1)
            if (key ~ /^name:/) name = scalar(substr(key, 6))
            if (key ~ /^private:/) private = tolower(scalar(substr(key, 9))) !~ /^(false|no|off)$/
        }
        END {
            if (in_repos) end_entry()
            if (file_org == org) printf "%s", names
        }
    ' "$PRIVATE_REPOS_ORG_FILE"
}

# The scopes gh's token names in the X-OAuth-Scopes header, one per
# line. Returns 1 when they cannot be read: the read failed, or the
# answer has no such header (a fine-grained or an app token). The same
# read as pandoscope's forge.token_scopes, so both judge one header.
private_repos_scopes() {
    local answer
    gh_try answer user --include || return 1
    awk '
        { sub(/\r$/, "") }
        $0 == "" { exit }
        tolower($0) ~ /^x-oauth-scopes:/ {
            found = 1
            n = split(substr($0, index($0, ":") + 1), scopes, ",")
            for (i = 1; i <= n; i++) {
                gsub(/^[ \t]+|[ \t]+$/, "", scopes[i])
                if (scopes[i] != "") print scopes[i]
            }
        }
        END { exit found ? 0 : 1 }
    ' <<<"$answer"
}

# private_repos_check LISTING_VAR SCOPE
# Judge the "name visibility ..." listing in the variable named
# LISTING_VAR against the org file, for the repositories SCOPE (the
# grammar of lib/scope.sh) admits; a narrowed run judges only those.
# Runs in the caller's shell, so `unread` raises the caller's UNREAD.
private_repos_check() {
    local var=$1 scope=$2 declared="" listed scopes held repo
    for repo in $(private_repos_declared); do
        scope_admits "$repo" "$scope" && declared+="$repo"$'\n'
    done
    if scopes="$(private_repos_scopes)" && ! grep -qxF repo <<<"$scopes"; then
        # A narrowed run that holds no declared private repository
        # misses nothing for want of the scope.
        [[ "$scope" != all && -z "$declared" ]] && return 0
        held="$(paste -sd, - <<<"$scopes" | sed 's/,/, /g')"
        unread "the private repositories (orgs/$ORG/repos): gh's token lacks the repo scope (it holds: ${held:-none}), so the listing shows none of them. Refresh it: gh auth refresh -s repo"
        PRIVATE_REPOS_UNREAD="$declared"
        return 0
    fi
    listed="$(awk '{ print $1 }' <<<"${!var}")"
    for repo in $declared; do
        grep -qxF -- "$repo" <<<"$listed" && continue
        unread "$repo (orgs/$ORG/repos): ${PRIVATE_REPOS_ORG_FILE##*/} declares it private, and the org's repo listing lacks it. gh's token may not see it, or it is archived or not created yet"
        PRIVATE_REPOS_UNREAD+="$repo"$'\n'
    done
}
