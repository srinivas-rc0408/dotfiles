function fetch
    # bolt beside the info whenever it fits (a half-screen terminal is ~90 columns);
    # only very narrow windows put the bolt on top
    if test $COLUMNS -lt 84
        fastfetch --logo ~/.config/fastfetch/s10.txt --logo-type file --logo-color-1 default \
                  --logo-position top --logo-padding-top 1 --logo-padding-left 12
    else
        fastfetch --logo ~/.config/fastfetch/s10.txt --logo-type file --logo-color-1 default \
                  --logo-padding-top 2 --logo-padding-left 2 --logo-padding-right 4
    end
    set -g __fetch_fresh 1
    # keep the numbers live until the first command: a tiny timer signals this shell every 5 s
    if status is-interactive; and not set -q __fetch_timer
        sh -c "while sleep 5; do kill -USR1 $fish_pid 2>/dev/null || exit; done" &
        set -g __fetch_timer $last_pid
        disown $__fetch_timer 2>/dev/null
    end
end

function __fetch_refresh --on-signal USR1
    set -q __fetch_fresh; or return
    test -z "$(commandline)"; or return      # never redraw under something being typed
    printf '\e[?2026h'                       # synchronized update: the terminal swaps the frame in one go
    clear
    fetch
    printf '\e[?2026l'
    commandline -f repaint
end

# While the terminal is fresh (no command run yet), redraw on every resize so the
# output always fits — niri narrows earlier windows when a new one opens.
function __fetch_on_resize --on-signal WINCH
    set -q __fetch_fresh; or return
    set -q __fetch_pending; and return
    set -g __fetch_pending 1
    sleep 0.08                      # let the resize settle (columns stop changing)
    set -e __fetch_pending
    clear
    fetch
    commandline -f repaint
end

function __fetch_done --on-event fish_preexec
    set -e __fetch_fresh
    if set -q __fetch_timer
        kill $__fetch_timer 2>/dev/null
        set -e __fetch_timer
    end
end
