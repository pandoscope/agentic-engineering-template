#!/usr/bin/env bash
# The converger's verdict vocabulary, shared by every sync script.
#
# One line per subject, one word in the first column, so a run is
# skimmed rather than read and a diff of two runs is the drift. The
# words are the contract the tests assert against:
#
#     OK      already as declared — nothing to do
#     NOTE    live state worth naming, outside what this script owns
#     FIXED   was wrong, this run changed it
#     DRIFT   was wrong, this run did not change it
#     MANUAL  was wrong and no script can fix it — a human must act
#     UNREAD  the forge refused a read, so what it names was not checked;
#             the line ends in the forge's reason and asks nobody to act;
#             a private repo the listing lacks is one too (private-repos.sh)
#
# DRIFT and MANUAL both raise the caller's `DRIFT` counter, which is
# what the exit status is built from: a dry run that found nothing and
# an apply run that fixed everything both end at zero, and every other
# ending is a number a human reads. UNREAD raises `UNREAD` instead: a
# run whose only problem is refused reads is not verified, and exits 3
# (unread_verdict); one that also found drift still exits 1, a seed
# among them (seed_verdict).
#
# The caller owns `DRIFT` and `UNREAD` (initialise both to 0 before
# sourcing this) and `MODE` (`dry-run` or anything else). Sourced,
# never executed.

ok()     { printf 'OK      %s\n' "$1"; }
note()   { printf 'NOTE    %s\n' "$1"; }
fixed()  { printf 'FIXED   %s\n' "$1"; }
drift()  { printf 'DRIFT   %s\n' "$1"; DRIFT=$((DRIFT + 1)); }
manual() { printf 'MANUAL  %s\n' "$1"; DRIFT=$((DRIFT + 1)); }
unread() { printf 'UNREAD  %s\n' "$1"; UNREAD=$((UNREAD + 1)); }

# The ending of a run that printed no DRIFT or MANUAL line: exit 3 when
# a read was refused, so a partly read run never says converged;
# otherwise return, and the caller prints its own converged line.
unread_verdict() {
    [[ "$UNREAD" -eq 0 ]] && return 0
    echo "Not verified — see the UNREAD lines above: what they name was not read."
    exit 3
}

# The ending of a seed. A seed without an UNREAD line exits 0 whatever
# else it printed, as it always has. A seed with one ends as every
# other run does: exit 1 when it also printed a DRIFT or MANUAL line,
# otherwise exit 3 (unread_verdict).
seed_verdict() {
    if [[ "$UNREAD" -gt 0 && "$DRIFT" -gt 0 ]]; then
        echo "Drift remains — see DRIFT/MANUAL lines above."
        exit 1
    fi
    unread_verdict
    exit 0
}

# In dry-run, report the fix without doing it; otherwise do it and
# report it done. The fix is a function name plus args.
apply() {
    local description=$1
    shift
    if [[ "$MODE" == "dry-run" ]]; then
        drift "$description (would fix)"
    else
        "$@"
        fixed "$description"
    fi
}

# The same question as `apply`'s branch, asked where the work does not
# fit one call — a caller that must set several things up before it can
# report anything.
applying() { [[ "$MODE" != "dry-run" ]]; }

die() {
    echo "error: $*" >&2
    exit 1
}
