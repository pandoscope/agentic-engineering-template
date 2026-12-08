#!/usr/bin/env bash
# Reads from GitHub that keep the forge's reason when they are refused.
#
# A refused read is not drift and asks nobody to act: it makes the run
# "not verified" (lib/report.sh, UNREAD). The line has to say why, so
# gh's stderr is kept rather than thrown away, and its stdout is
# dropped on failure: there gh prints the error body, which a caller
# would otherwise take for data.
#
# The caller sources lib/report.sh and owns `UNREAD`. Sourced, never
# executed.

# gh_try VAR PATH [GH-API-FLAGS...]
# Run `gh api PATH FLAGS...`. On success put its stdout in VAR; on
# failure put the forge's reason in GH_REASON and return 1, reporting
# nothing — for a caller that retries before it gives up.
gh_try() {
    local _gh_var=$1 _gh_path=$2 _gh_out _gh_err _gh_status=0
    shift 2
    _gh_err="$(mktemp)"
    _gh_out="$(gh api "$_gh_path" "$@" 2>"$_gh_err")" || _gh_status=$?
    if [[ "$_gh_status" -eq 0 ]]; then
        rm -f "$_gh_err"
        printf -v "$_gh_var" '%s' "$_gh_out"
        return 0
    fi
    # gh prints "gh: <message> (HTTP <code>)", sometimes followed by a
    # hint such as the scope to request; the lines are joined.
    GH_REASON="$(awk '{ sub(/^gh: /, "") } NF { printf "%s%s", sep, $0; sep = "; " }' "$_gh_err")"
    rm -f "$_gh_err"
    [[ -n "$GH_REASON" ]] || GH_REASON="gh api exited $_gh_status and gave no reason"
    return 1
}

# gh_read VAR WHAT PATH [GH-API-FLAGS...]
# gh_try, and on failure print `UNREAD <WHAT> (<PATH>): <reason>`.
gh_read() {
    local _gh_read_var=$1 _gh_what=$2 _gh_read_path=$3
    shift 3
    gh_try "$_gh_read_var" "$_gh_read_path" "$@" && return 0
    unread "$_gh_what ($_gh_read_path): $GH_REASON"
    return 1
}
