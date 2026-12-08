#!/usr/bin/env bash
# Converging each repo's own copies, and the app's installation.
#
# A repo-level copy silently SHADOWS the org value, so a copy that
# should not exist is as much drift as one that is missing.
#
# The caller owns the declaration tables, the live state and the
# reporters. Sourced, never executed.

converge_repos() {
    local listing vars_read secrets_read

    while read -r repo visibility _; do
        [[ -z "$repo" ]] && continue
        echo "== repo: $repo ($visibility) =="

        # An unread listing leaves its table empty and its kind
        # unchecked below: nothing is set or deleted over it.
        declare -A REPO_HAS=()
        vars_read=false secrets_read=false REPO_SECRET_NAMES=""
        if repo_vars_live listing "$repo"; then
            vars_read=true
            while IFS='=' read -r name value; do
                [[ -z "$name" ]] && continue
                REPO_HAS[$name]="$value"
            done <<<"$listing"
        fi
        repo_secrets_live REPO_SECRET_NAMES "$repo" && secrets_read=true

        # Everything this repo must carry.
        for name in "${C_NAMES[@]}"; do
            repo_needs_copy "$repo" "$visibility" "$name" || continue
            if [[ "${C_KIND[$name]}" == "var" ]]; then
                [[ "$vars_read" == true ]] || continue
                [[ -n "${WANT[$name]:-}" ]] || continue
                want="${WANT[$name]}"
                have="${REPO_HAS[$name]:-}"
                if [[ "$have" == "$want" ]]; then
                    ok "$repo var $name"
                elif [[ -z "$have" ]]; then
                    apply "$repo var $name: missing" \
                        gh variable set "$name" --repo "$ORG/$repo" --body "$want"
                else
                    apply "$repo var $name: repo has '$have', config wants '$want'" \
                        gh variable set "$name" --repo "$ORG/$repo" --body "$want"
                fi
            elif [[ "$secrets_read" == true ]]; then
                if ! grep -qx "$name" <<<"$REPO_SECRET_NAMES"; then
                    if file="$(secret_file "$name")"; then
                        apply "$repo secret $name: missing" \
                            gh secret set "$name" --repo "$ORG/$repo" <"$file"
                    else
                        manual "$repo secret $name: missing, and no file in .secrets/ to set it from"
                    fi
                elif [[ "$MODE" == "force" ]]; then
                    if file="$(secret_file "$name")"; then
                        gh secret set "$name" --repo "$ORG/$repo" <"$file"
                        fixed "$repo secret $name (forced from .secrets/)"
                    else
                        ok "$repo secret $name exists (no local file to force from)"
                    fi
                else
                    ok "$repo secret $name exists (content unverifiable — use --force to overwrite from .secrets/)"
                fi
            fi
        done

        # Everything this repo must NOT carry, and the undeclared rest.
        # `declared` comes first: the scope helpers are only defined for
        # declared names (a no-match case in repo_needs_copy would read as
        # "needs a copy" and silently skip the drift report).
        for name in "${!REPO_HAS[@]}"; do
            if ! declared "$name"; then
                drift "$repo var $name: not declared in the config (value '${REPO_HAS[$name]}') — declare it (e.g. scope 'only:$repo') or delete it"
                continue
            fi
            repo_needs_copy "$repo" "$visibility" "$name" && continue
            if [[ "$visibility" == "public" ]] && org_scoped "$name" \
                && ! scope_lists "$repo" "${C_SCOPE[$name]}"; then
                # A repo-level copy silently SHADOWS the org value: a
                # leftover copy of an app ID makes the repo mint as an
                # app the org no longer uses.
                if [[ "$ORG_CONVERGED" != "true" ]]; then
                    drift "$repo var $name: repo-level copy shadows the org value (deletion deferred until the org level converges — it may be the only working copy)"
                else
                    apply "$repo var $name: repo-level copy shadows the org value" \
                        gh variable delete "$name" --repo "$ORG/$repo"
                fi
            else
                # Declared, but this repo is outside its scope (excluded, or
                # not in the only-list).
                apply "$repo var $name: outside the credential's scope '${C_SCOPE[$name]}'" \
                    gh variable delete "$name" --repo "$ORG/$repo"
            fi
        done
        while read -r name; do
            [[ -z "$name" ]] && continue
            if ! declared "$name"; then
                drift "$repo secret $name: not declared in the config — declare it (e.g. scope 'only:$repo') or delete it"
                continue
            fi
            repo_needs_copy "$repo" "$visibility" "$name" && continue
            if [[ "$ORG_CONVERGED" != "true" ]] && org_scoped "$name"; then
                drift "$repo secret $name: repo-level copy shadows the org secret (deletion deferred until the org level converges)"
            elif [[ "$MODE" == "force" ]]; then
                # </dev/null: this loop's stdin is the repo list, and a
                # child that reads stdin would eat the remaining repos.
                gh secret delete "$name" --repo "$ORG/$repo" </dev/null
                fixed "$repo secret $name: misplaced repo-level copy deleted (forced)"
            else
                # A misplaced secret MIGHT hold a value someone relies on —
                # unverifiable, so deleting it needs --force.
                drift "$repo secret $name: outside the credential's scope '${C_SCOPE[$name]}' (use --force to delete)"
            fi
        done <<<"$REPO_SECRET_NAMES"
    done <<<"$REPOS"

    # ------------------------------------------- app installation coverage
    # Every app in MANAGED_APPS must cover every repo. Adding a repo to an
    # installation IS automatable (PUT on the installation's repo list);
    # installing the app on the org at all is not.

    for app in "${MANAGED_APPS[@]}"; do
        echo "== app: $app =="
        apps_live installation ".installations[] | select(.app_slug == \"$app\")" || continue
        if [[ -z "$installation" ]]; then
            manual "app $app: not installed on the org at all"
            continue
        fi
        selection="$(jq -r .repository_selection <<<"$installation")"
        if [[ "$selection" == "all" ]]; then
            ok "app $app installed on all repositories"
            continue
        fi
        install_id="$(jq -r .id <<<"$installation")"
        # An unreadable repo list must not read as "installed nowhere":
        # a token that cannot list it would report every repo
        # uninstalled while the app works on all of them.
        covered=""
        gh_read covered "app $app's repositories" "user/installations/$install_id/repositories" \
            --paginate --jq '.repositories[].name' || continue
        while read -r repo _ repo_id; do
            [[ -z "$repo" ]] && continue
            if grep -qx "$repo" <<<"$covered"; then
                ok "app $app covers $repo"
            else
                apply "app $app: not installed on $repo" \
                    gh api -X PUT "user/installations/$install_id/repositories/$repo_id" --silent
            fi
        done <<<"$REPOS"
    done
}
