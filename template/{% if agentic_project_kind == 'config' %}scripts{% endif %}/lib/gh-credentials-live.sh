#!/usr/bin/env bash
# Reading Actions credentials off the live org and its repos.
#
# One LIST call per surface rather than a probe per name: fewer round
# trips, and — the real point — the inventory is complete, so a name
# nobody declared cannot hide inside it.
#
# Each reader puts its listing in the variable named first. A refused
# read prints UNREAD (lib/gh-read.sh) and returns 1, and the caller
# checks nothing that listing would have told it: an unread listing
# must never read as an empty one, which would set every credential
# over values nobody saw.
#
# The caller owns `ORG`, `PUBLIC_REPOS` and `C_SCOPE`, and sources
# scripts/lib/scope.sh. Sourced, never executed.

org_vars_live()    { gh_read "$1" "the org's variables" "orgs/$ORG/actions/variables" --paginate \
    --jq '.variables[] | "\(.name)|\(.visibility)|\(.value)"'; }
org_secrets_live() { gh_read "$1" "the org's secrets" "orgs/$ORG/actions/secrets" --paginate \
    --jq '.secrets[] | "\(.name)|\(.visibility)"'; }
repo_vars_live()    { gh_read "$1" "$2 variables" "repos/$ORG/$2/actions/variables" --paginate \
    --jq '.variables[] | "\(.name)=\(.value)"'; }
repo_secrets_live() { gh_read "$1" "$2 secrets" "repos/$ORG/$2/actions/secrets" --paginate \
    --jq '.secrets[].name'; }
apps_live() { gh_read "$1" "the org's app installations" "orgs/$ORG/installations" --paginate \
    --jq "$2"; }

# Selected-repo membership for an org credential (except-scope only),
# sorted into `selected`: kind (var or secret), name.
org_selected_repos() {
    local kind=$1 name=$2
    gh_read selected "org $kind $name's selected repositories" \
        "orgs/$ORG/actions/${kind/var/variable}s/$name/repositories" --paginate \
        --jq '.repositories[].name' || return 1
    selected="$(sort <<<"$selected")"
}

# The repos an except-scoped credential must be selected for: every
# public repo minus the exclusions (private repos get copies instead).
except_selection() {
    local name=$1 repo out=""
    while read -r repo; do
        [[ -z "$repo" ]] && continue
        scope_lists "$repo" "${C_SCOPE[$name]}" && continue
        out+="${out:+,}$repo"
    done <<<"$PUBLIC_REPOS"
    echo "$out"
}
