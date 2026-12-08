#!/usr/bin/env bash
# Converging the org-level copy of every declared credential, and
# resolving the value every declared variable must have.
#
# The caller owns the declaration tables, the live state and the
# reporters. Sourced, never executed.

# ORG_CONVERGED is read by converge_repos, which decides whether a
# shadowing repo-level copy is safe to remove.
# shellcheck disable=SC2034

# ORG_HAS, ORG_VIS, ORG_SECRET_VIS and WANT are associative arrays the
# entry point declares; the linter reads their subscripts as arithmetic
# because it cannot see the type across the source.
# shellcheck disable=SC2004

# The org's variables as they are: read, never written. A narrowed run
# reads them too, for the @adopt values its repos take from the org.
# ORG_VARS_READ says whether the read went through; while it did not,
# nothing is judged against the empty table.
read_org_vars() {
    local listing
    ORG_HAS=() ORG_VIS=() ORG_VARS_READ=false
    org_vars_live listing || return 0
    ORG_VARS_READ=true
    while IFS='|' read -r name visibility value; do
        [[ -z "$name" ]] && continue
        ORG_HAS[$name]="$value"
        ORG_VIS[$name]="$visibility"
    done <<<"$listing"
}

# WANT: the value every declared variable must have, for both phases.
# Reads live state only (ORG_HAS, which read_org_vars fills, and repo
# variables), so a narrowed run resolves it without touching the org.
# A narrowed run resolves only what its repos need: a variable none of
# them carries must not turn its run MANUAL.
resolve_wanted_vars() {
    # Resolve @adopt values: the credential's value is environment-owned,
    # taken from where it currently lives — the org for all/except scopes,
    # the first listed repo for only-scope.
    local listing
    WANT=()
    for name in "${C_NAMES[@]}"; do
        [[ "${C_KIND[$name]}" == "var" ]] || continue
        if sync_repos_narrowed && ! admitted_repos_need "$name"; then
            continue
        fi
        want="${C_VALUE[$name]}"
        if [[ "$want" == "@adopt" ]]; then
            # An unread place may hold the value: no MANUAL then, and no
            # WANT, so nothing is set from a guess.
            if org_scoped "$name"; then
                [[ "$ORG_VARS_READ" == true ]] || continue
                want="${ORG_HAS[$name]:-}"
            else
                for repo in $(scope_repos "${C_SCOPE[$name]}"); do
                    repo_vars_live listing "$repo" || continue 2
                    want="$(awk -F= -v n="$name" '$1 == n { sub(/^[^=]*=/, ""); print; exit }' <<<"$listing")"
                    [[ -n "$want" ]] && break
                done
            fi
            if [[ -z "$want" ]]; then
                manual "var $name: value is @adopt but no current value exists anywhere in its scope — set it once by hand"
                continue
            fi
        fi
        WANT[$name]="$want"
    done
}

converge_org() {

    # org_selected_repos (lib/gh-credentials-live.sh) fills `selected`.
    local listing selected=""
    echo "== org: $ORG =="

    read_org_vars

    ORG_SECRET_VIS=() ORG_SECRETS_READ=false
    if org_secrets_live listing; then
        ORG_SECRETS_READ=true
        while IFS='|' read -r name visibility; do
            [[ -z "$name" ]] && continue
            ORG_SECRET_VIS[$name]="$visibility"
        done <<<"$listing"
    fi

    resolve_wanted_vars

    # Org-scoped variables: right value, right visibility, right selection.
    for name in "${C_NAMES[@]}"; do
        [[ "$ORG_VARS_READ" == true ]] || break
        [[ "${C_KIND[$name]}" == "var" ]] || continue
        org_scoped "$name" || continue
        [[ -n "${WANT[$name]:-}" ]] || continue

        want="${WANT[$name]}"
        have="${ORG_HAS[$name]:-}"
        havevis="${ORG_VIS[$name]:-}"
        if [[ "$(scope_kind "${C_SCOPE[$name]}")" == "except" ]]; then
            wantvis="selected"
            selection="$(except_selection "$name")"
            set_cmd=(gh variable set "$name" --org "$ORG" --body "$want"
                --visibility selected --repos "$selection")
        else
            wantvis="all"
            selection=""
            set_cmd=(gh variable set "$name" --org "$ORG" --body "$want" --visibility all)
        fi

        if [[ -z "$have" ]]; then
            apply "org var $name: missing" "${set_cmd[@]}"
        elif [[ "$have" != "$want" ]]; then
            # Variables are not secret; naming both values turns "differs"
            # from a puzzle into a diagnosis (an org still carrying an old
            # app's ID shows as exactly that).
            apply "org var $name: org has '$have', config wants '$want'" "${set_cmd[@]}"
        elif [[ "$havevis" != "$wantvis" ]]; then
            apply "org var $name: visibility is '$havevis', scope needs '$wantvis'" "${set_cmd[@]}"
        elif [[ "$wantvis" == "selected" ]] && ! org_selected_repos var "$name"; then
            : # UNREAD: the selection was not read, so it is not set
        elif [[ "$wantvis" == "selected" ]] \
            && [[ "$selected" != "$(tr ',' '\n' <<<"$selection" | sort)" ]]; then
            apply "org var $name: selected repos differ from the except-scope selection" "${set_cmd[@]}"
        else
            ok "org var $name"
        fi
    done

    # Total inventory: an org variable no declaration accounts for is
    # drift — not deleted (too destructive to automate), but never silent.
    for name in "${!ORG_HAS[@]}"; do
        if ! declared "$name"; then
            drift "org var $name: not declared in the config (value '${ORG_HAS[$name]}') — declare it or delete it"
        elif ! org_scoped "$name"; then
            drift "org var $name: declared '${C_SCOPE[$name]}' but set at org level (value '${ORG_HAS[$name]}') — delete the org copy"
        fi
    done

    # Org-scoped secrets.
    for name in "${C_NAMES[@]}"; do
        [[ "$ORG_SECRETS_READ" == true ]] || break
        [[ "${C_KIND[$name]}" == "secret" ]] || continue
        org_scoped "$name" || continue

        if [[ "$(scope_kind "${C_SCOPE[$name]}")" == "except" ]]; then
            wantvis="selected"
            selection="$(except_selection "$name")"
            vis_args=(--visibility selected --repos "$selection")
        else
            wantvis="all"
            selection=""
            vis_args=(--visibility all)
        fi
        havevis="${ORG_SECRET_VIS[$name]:-}"

        if file="$(secret_file "$name")"; then
            if [[ -z "$havevis" ]]; then
                apply "org secret $name: missing" \
                    gh secret set "$name" --org "$ORG" "${vis_args[@]}" <"$file"
            elif [[ "$MODE" == "force" ]]; then
                gh secret set "$name" --org "$ORG" "${vis_args[@]}" <"$file"
                fixed "org secret $name (forced from .secrets/)"
            elif [[ "$havevis" != "$wantvis" ]]; then
                apply "org secret $name: visibility is '$havevis', scope needs '$wantvis'" \
                    gh secret set "$name" --org "$ORG" "${vis_args[@]}" <"$file"
            elif [[ "$wantvis" == "selected" ]] && ! org_selected_repos secret "$name"; then
                : # UNREAD: the selection was not read, so it is not set
            elif [[ "$wantvis" == "selected" ]] \
                && [[ "$selected" != "$(tr ',' '\n' <<<"$selection" | sort)" ]]; then
                apply "org secret $name: selected repos differ from the except-scope selection" \
                    gh secret set "$name" --org "$ORG" "${vis_args[@]}" <"$file"
            else
                ok "org secret $name exists (content unverifiable — use --force to overwrite from .secrets/)"
            fi
        else
            if [[ -z "$havevis" ]]; then
                manual "org secret $name: missing, and no file in .secrets/ to set it from"
            elif [[ "$havevis" != "$wantvis" ]]; then
                # Changing a secret's visibility requires re-uploading its
                # material, which only .secrets/ can supply.
                manual "org secret $name: visibility is '$havevis', scope needs '$wantvis' — needs the material in .secrets/ to re-set"
            else
                ok "org secret $name exists (no local file to compare or force from)"
            fi
        fi
    done

    for name in "${!ORG_SECRET_VIS[@]}"; do
        if ! declared "$name"; then
            drift "org secret $name: not declared in the config — declare it or delete it"
        elif ! org_scoped "$name"; then
            drift "org secret $name: declared '${C_SCOPE[$name]}' but set at org level — delete the org copy"
        fi
    done

    # Public repos inherit their credentials from the org level, so the
    # repo-level shadows there may only be deleted once the org level is
    # KNOWN GOOD — every org-scoped credential in its declared state,
    # nothing left MANUAL or UNREAD above. Until then those shadows may
    # be what keeps releases working: deleting them against a stale org would
    # break every public workflow in one run.
    if [[ "$DRIFT" -eq 0 && "$UNREAD" -eq 0 ]]; then
        ORG_CONVERGED=true
    else
        ORG_CONVERGED=false
    fi
}
