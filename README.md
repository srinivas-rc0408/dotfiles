# Linux Customizations: Arch + niri

A minimal black and white glass desktop on Arch Linux, tuned for an ASUS TUF F15 (i7-11800H, RTX 3050 Ti, hybrid graphics).

## Stack

| Role | Tool |
|---|---|
| Compositor | niri 26.04 (scrollable tiling, Wayland) |
| Bar | Waybar |
| Launcher | rofi 2.0 (custom grid + quick actions) |
| Terminal | Ghostty + fish + starship + fastfetch |
| Notifications | swaync |
| Volume and brightness slider | `s10-osd` (drag, scroll, click to mute) |
| The hand: say it or type it (`Win+H`) | `s10-hand`, `s10-hand-brain`, `s10-hand-ear`, `s10-hand-see`, `s10-hand-setup` |
| Long notifications (60 new mails) cut to three lines | `s10-notify-short`, swaync `config.json` |
| Lock screen | s10-lock (GTK4, animated) with hyprlock as automatic fallback |
| Power menu | rofi (s10-power) |
| Cursor | S10-Pointer (custom, drawn from scratch) |
| Fallback desktop | KDE Plasma 6 |
| Bootloader | systemd-boot (linux + linux-lts) |

## Features

- **Launcher**: 3x3 app grid with hover-select and single-click launch, a random quote card, and a bolt button that switches to quick actions (performance profiles, screenshot, clipboard, lock, sleep, restart, power off).
- **Glass everywhere**: native niri background blur behind the launcher and power menu, a 1.5px white focus ring, no tinted window fill.
- **Power menu**: five identical glass tiles with a custom line-icon set, staggered entrance animation, hover lift, and a toggle on Win+X.
- **Custom cursor**: a pointing glove on a wooden stick, drawn on a 32x48 pixel grid so every edge is crisp. Source in cursor/S10-Pointer/source.svg.
- **Volume OSD**: a slim glass pill with a live percentage, 3 percent steps, and a hard cap at 100 percent.
- **Screenshots and recording**: niri area-select screenshots on PrtSc, region recording on Shift+PrtSc.
- **Automatic power modes**: Turbo on the charger (performance governor, ASUS Performance, NVIDIA Dynamic Boost), Balanced on battery, switched by udev and applied at boot.
- **WiFi failover**: a USB adapter carries traffic, the built-in card stays connected as a hot backup, and route metrics switch traffic instantly if the primary drops.
- **Memory**: zram as first-priority swap with swappiness tuned for it.

## Keybinds

| Keys | Action |
|---|---|
| Win + T | Terminal |
| Win + D | Launcher |
| Win + Q | Close window |
| Win + N | Notification center |
| Win + X | Power menu (press again to close) |
| Win + Alt + L | Lock |
| Win + Shift + V | Clipboard history |
| PrtSc / Ctrl + Win + S | Screenshot a selected area |
| Shift + PrtSc | Record a selected area (press again to stop) |
| Win + Shift + / | Show all keybinds |

## Problems I debugged

1. **System freezing with idle CPU.** Load average was 6.45 while the CPU sat 87 percent idle, with 12.7 percent I/O wait. Processes were stuck in uninterruptible sleep. dmesg showed the MT7921 WiFi driver in a loop of "driver own failed" and "chip reset failed": the chip was failing to wake from runtime power management and blocking kernel threads. Fix: disabled all four sleep layers (PCIe runtime PM through udev, chip runtime-pm and deep-sleep through a boot service, udev hook and resume hook, PCIe ASPM, WiFi power save), and disabled Windows Fast Startup, which leaves the chip in a state Linux cannot take over. Later the built-in chip was blacklisted in favour of the USB adapter, so PCIe power saving could be switched back on: idle draw on battery fell from 36.6 W to 20.8 W.
2. **Unreliable WiFi.** Built a primary and backup setup: two NetworkManager profiles bound by MAC address, with route metrics 100 and 600 so the kernel always prefers the USB adapter and fails over to the built-in card with no reconnect.
3. **Brown tint on transparent windows.** The niri focus ring is drawn as a filled shape behind the window, so a gold ring bled through a translucent terminal. Fix: draw-border-with-background false plus a thin white ring.
4. **Blur that looked like a separate desktop.** Niri blur defaults to xray mode, which shows only the wallpaper. Fix: xray off for overlays that must show live windows.
5. **Slow boot.** systemd-analyze showed 10 seconds spent in the bootloader menu, not in the system itself. Fix: loader timeout 2.

## Repo layout

    .config/        app configs (niri, rofi, waybar, swaync, ghostty, fish, ...)
    .local/bin/     launcher, quick-actions, screenrec
    cursor/         S10-Pointer cursor theme and its source SVG
    system/         /etc, /usr and /boot tweaks (review before copying)
    packages/       pacman, AUR and flatpak package lists
    install.sh      symlinks configs into place with automatic backups

## Install

    git clone https://github.com/srinivas-rc0408/dotfiles.git
    cd dotfiles
    sudo pacman -S --needed - < packages/pacman.txt
    ./install.sh --dry-run
    ./install.sh --apply

Install AUR packages from packages/aur.txt with your AUR helper. Files in system/ change system behaviour and some are hardware-specific (the WiFi rules match this laptop), so read each one before copying it into place.

Wallpapers and character images are not included. Add your own at ~/Pictures/wall.jpg, ~/Pictures/lock.jpg and ~/.config/rofi/hero.png.

## Lock screen

`s10-lock` starts `s10-lock-ui`, a GTK4 client of the `ext-session-lock` protocol. The compositor, not the
app, keeps the desktop hidden: if the interface crashes or freezes, the session stays locked and hyprlock
takes over. The screen unlocks in one place only, after PAM accepts the password. `s10-lockauth` removes the
wait after a wrong password for the lock screen alone, and tests the new rules with the real password before
installing them. Failed attempts still count towards the lockout (`faillock`).

## Window layout

`niri-autosplit` keeps windows in screen-wide pairs: one window is full width, two share the screen, a third
opens full width beside them. It talks to niri's socket directly. When a pair forms it holds the view still
while the old window shrinks, so the new one slides in attached to its edge as a single movement. Scrolling,
moving and resizing share one spring without bounce. If the service stops, windows open full width.

## Bar panels

`s10-panels` is one resident program with four panels: Wi-Fi, Bluetooth, battery and sound, plus the app launcher and the power screen. Click the item on the bar.
Wi-Fi and Bluetooth talk to NetworkManager and BlueZ over D-Bus, so the radar turns exactly as long as the real scan
runs and every dot is a device that was found. Passwords go straight to NetworkManager and never appear on a command
line. Pairing requests are refused unless the Bluetooth panel is open. Nothing polls or draws while the panels are closed.


### Power screen

`Win+X` or the bar icon opens `s10-powerscreen`. Lock and sleep act at once; log out, restart and power off must be held
until the ring closes. It warns when an update, copy or phone backup is still running, and comes back with the reason if
the system refuses. When a hold completes the eyes fall asleep in the middle of the screen, where the shutdown animation
picks them up.

### Launcher

Tap Win. `s10-launchpad` filters as you type (tiles glide to their new places), puts the apps you use most first, does
sums (`12*8+4`), offers quick actions under the bolt and searches the web when nothing matches. The glass is painted from
your wallpaper, so text behind it never shows through. If it is not running, `launcher` opens rofi instead.

## Boot animation

`s10-splash` installs a Plymouth theme: a drop of black chrome lands, opens the two eyes from the bar, splits into three
that circle while the laptop starts, and melts back together near the end. On the first lock screen after start-up the
drop opens to a ring and becomes the clock (`s10-drop`). In the power menu it sits in the middle: the button you hold becomes a bead that it swallows. Then it falls
asleep and shrinks to a breathing light (power off) or splits and circles (restart), and Plymouth goes on from that picture.
Every picture is rendered beforehand with reflections and motion blur (`render.py` makes `frames.zip`; you only need it
after changing the design), so Plymouth just plays them.

It builds the new start-up image next to the current one, checks it, and keeps the
old one. The LTS entry is never touched. `s10-splash --undo` goes back.

`s10-quiet` keeps the firmware's "ACPI BIOS Error" lines and service messages off the screen while starting and switching
off. They stay in the log. It changes only the main entry, keeps a copy, and `--undo` puts everything back.

### The hand

`Win+H`, then talk or type. Simple things ("open brave", "volume 40", "search GitHub for ...", "type hello") happen at once, without
the AI. For the rest a local model (Ollama) picks one step at a time from a short list of moves, using the names of the buttons on
the screen, and `niri-computer-use` presses them. You see the hand go there first.

- **Private**: speech and thinking run on the laptop. A kernel lock-box (Landlock) shuts the parts that think and hear out of Documents, Downloads and
  the internet; it can only talk to the model on port 11434. What the opened apps do online is up to them.
- **It works beside you**: a task that needs thinking runs on a desk of its own, a second niri without a monitor
  (`niri-computer-use desk`), with its own browser profile. The panel shows it live. You keep your windows, mouse and keyboard, and
  can give it more tasks: they queue. When it needs your own screen (an app that runs only once) it asks: now, or when you are away.
  Sign in once with gear, "Sign in to websites". Say "in the background" or "on my screen" to choose yourself.
- **It sees**: buttons by the names the app gives them, and where an app gives none (Telegram, games, pictures) `s10-hand-see` reads
  the text on the screen. "What is on my screen?" or "summarise this page" answers in words.
- **It stays awake.** Win+H, then sentence after sentence. It never takes your keyboard. What you say while it works waits in line; it holds still
  while you speak. "Stop" ends the work, "no, the second one" corrects it. After 20 s without a word (90 s while it works) the microphone goes off;
  also when a video plays or a call is on. Click the pill, or Win+Shift+H, to type.
- **Plain steps need no AI** and take about a second: "copy the output from terminal and paste it in claude chat", "copy the last 3 commands output and paste it in claude",
  "on the open youtube tab search brawlhalla and play the first video", "click compose",
  "new tab", "go back", "type hello in the search box", "copy the link and paste it in telegram". It pastes, it does not send.
  Nothing is ever typed in a terminal: Ghostty hands over its text on one fixed shortcut (`write_screen_file` in its config).
- **From another workspace**: it goes to the app, does it and brings you back. It looks whether pasted text arrived and says so if not.
  "Copy the output from terminal and ask claude to explain it" also presses Enter, because you asked it to.
- **Every day**: "increase the volume", "go to tab 2", "scroll to the top", "play lofi beats", "turn off bluetooth", "how much battery is left", "open downloads folder",
  "remind me in 10 minutes to drink water", "new chat in claude", "do it again", "repeat that three times", "keep scrolling down" (until you say stop).
  "Skip 10 seconds", "stop the music", "dim the screen", "how much ram is free", "find ram prices on flipkart", "connect to wifi", "start screen recording", "open the latest download".
- **Reminders** survive a restart (`~/.local/share/s10-hand/reminders.json`): "remind me at 6 pm to call amma", "wake me up at 7", "show my reminders", "cancel all my reminders".
- **Routines**: do a few things, then "save the last three steps as my morning setup". Later: "run my morning setup", "what are my routines", "forget the routine morning setup".
- **Does it work here?** `s10-hand --check` measures the model, the screen reader and every open app on this laptop. It clicks nothing.
- **Claude and the terminal**: "after Claude finishes, download the files, run the command in the terminal, paste the output back and press enter". It waits for the end of
  the answer, copies all of it with Claude's own button, and shows the exact commands (only marked fish/bash blocks). Nothing runs before your yes; what can change the
  system (sudo, rm, git push, ...) needs a click. They run in a new terminal you see. You can also answer "only the second one", "in Linux-Customizations" or
  "just run it". Then the output goes back to Claude, and it waits for the next answer: round after round, until an answer holds no command. Other requests are done meanwhile.
- **YouTube**: "search in youtube the best headset and play the most viewed video" (or latest, longest, shortest, second). It asks YouTube for the result list,
  chooses there and opens that video directly, without pointer or keys. Only the search words go out. `s10-hand --youtube "best headset"` shows what it reads.
- **Numbers**: "show numbers" puts a number on everything in the window that can be pressed, "click 7" presses exactly that. For what has no name, or a name it hears wrong.
- **Sending**: "paste it in Claude and send it" presses Enter and looks whether the text really left the box; while a long text is still being attached it presses again. A word that is no app
  ("plot", "clot"), right after copying from the terminal, is Claude misheard. To people (Telegram, mail) it still asks before it sends.
- **Another one**: "play another one" takes the next result of the same search. "best", "recent", "latest", "most viewed" choose the video, they are not only searched for.
- **Aim**: before it clicks on text it read a moment ago, it looks once more whether the text is still there, and follows it when the page moved. At its start it turns on the desktop's
  accessibility switch (`org.a11y.Status IsEnabled`), so that Firefox, KDE and GTK apps tell it their real buttons. Off again: `gsettings set org.gnome.desktop.interface toolkit-accessibility false`.
- **One browser**: the one you name, else the one you are in, else the one you used last. An app that is open already is not opened twice.
- **Your hands first**: while you type or move the mouse it waits before it takes the keyboard, ten seconds per task at most.
- **Tabs**: "click on the second tab", "click on the YouTube tab", "close tab 3", "next tab". In a browser, or in the one next to you; without a browser on the screen, "tab 2" is workspace 2.
  Names come from the app (`ACCESSIBILITY_ENABLED` in the niri config, read when an app starts), else from Brave's own tab search.
- **It analyses first.** Known commands run at once. Everything else is first written down as steps, which you see as a list, then done one by one: direct steps
  without AI, the others by looking at the page. The plan is compared with your words: names and numbers must match. `s10-hand-brain --plans "your request"` shows a plan without doing it.
  Work goes to your screen; to the background desk only when you say "in the background" or have signed in to websites there.
- **It keeps going**: "press refresh 3 times", "check my mail every 5 minutes until Asha answers", "keep looking for a phone under
  15000 until you find one", "next song again and again". "Stop" ends it; it also stops after 6 hours or three failures in a row.
- **It asks** before it sends, deletes, buys or posts. It never types passwords or into terminals. `Win+Shift+Esc` stops it at once
  (`niri-computer-use resume` allows it again), "stop" or the cross ends the task.
- **It learns**: ask the same again and it repeats what worked, without the AI choosing the steps. "That was wrong" removes a task and
  asks what you wanted instead. "Remember that ..." adds a fact; "when I say study mode, open code and set volume to 20" makes a command.
  Your standing instructions are behind the gear. All of it is in `~/.local/share/s10-hand`, as plain files.
- What it did, step by step, is in `history.jsonl` there (the last 60 tasks).
- `s10-hand-setup --allow off` drops the Allow click for this program only (`on` brings it back).
- `s10-hand-setup` installs the speech model and lets every installed model do an exam; the best one is used.
  `s10-hand-setup --swap` changes to another model safely: download, exam of old and new, you choose, then it asks for every old one whether it may go.
  `s10-hand-setup --fresh comb-llm` does all of it at once and keeps only the new model and the ones you name.
  When the system partition is nearly full it offers to move the models to `/home/ollama` first (undo: delete `z-s10-place.conf` in `/etc/systemd/system/ollama.service.d` after copying them back).
  `s10-hand-setup --exam qwen3.5:4b` tries one more. Names it hears wrong go into `my-words.txt`, one per line.

## Volume, music, disk space

Volume, microphone and brightness keys show one slider (`s10-osd`): drag it, scroll on it, click the sign to mute. Keys move
in steps of 5 and stop at 100 %; Shift + volume up goes on to 150 %. The number is read back from the system each time.

`s10-media` decides what counts as music for the bar, the widget, the dashboard and the lock screen: a browser tab without an
artist or channel is left out. `s10-clean --root` does the same for the system partition and offers to move the AI models to `/home`. `s10-clean` (or `tidy`) shows what can go, asks once, and deletes only caches, old package
versions, trash older than a week and Downloads copies that are identical to files in this repo's history. Your own big folders are only listed.

`s10-btfix` stops the Bluetooth chip from auto-suspending and restarts it when its firmware fails to load
(`--status` shows what the chip is doing, `--undo` removes everything).

## Sounds

The sound on the desktop (`viz-daemon`) is drawn as silk threads that follow the music: move over them to pull them, click to pause,
drag along the line to jump, scroll for the volume. `Ctrl+Win+Alt+M` switches it off. It sleeps while windows cover the desktop.

`s10-sound` makes its sounds from sine waves: a water drop and three quiet notes on the first lock screen after
start-up, a hum while you hold a power button, falling notes for sleep and power off, rising ones for a restart. They follow your volume and mute.
`s10-sound off` silences them, `s10-sound on` brings them back.

## Everyday commands

| Command | What it does |
|---|---|
| `s10-apply "message"` | Link, validate, test and reload everything, then commit and push |
| `s10-repair` | Check and fix boot, lock screen, services, security |
| `s10-privacy` | Audit privacy and list what can be cleaned (`--apply` to do it) |
| `s10-checkup` | Full read-only system report |

## Desktop widgets (S10 Widgets)

A native Wayland desktop widget service using GTK3 and gtk-layer-shell. It uses one
resident process and bottom-layer windows (not tiled application windows); normal
windows can cover the cards. The manager is searchable, with toggles for Clock,
System, Calendar, Battery, Now playing, Search, Storage, and Note.

- **Win + Ctrl + Space:** open the widget catalog.
- **Win + Ctrl + Shift + Space:** show/hide all widgets without losing the layout.
- **Waybar ▦:** left-click to arrange; right-click to show/hide.
- Drag cards in the arrangement preview or select one and use the arrow buttons.
  The preview is approximate on unusual display scales; placement is constrained
  to the primary display and reserves space for the top bar.
- Search opens the existing app launcher. Music controls require an MPRIS player.
  The sticky note is local, not synced; do not store passwords in it.
- CPU and memory refresh every 2 seconds (the same window as the bar), battery every 5, storage every minute.
  The Flow clock draws only while no window covers the desktop. Warnings appear at 20, 10 and 5 % battery.
  Media queries use a bounded background task, and hidden cards stop polling.
  Positions and notes persist in `$XDG_STATE_HOME/s10-widgets/layout.json`
  (default `~/.local/state/s10-widgets/layout.json`).

### Install or upgrade

The installer now defaults to a **dry run**, links individual files instead of
replacing config directories, and backs up conflicting files under
`~/.local/state/s10-install/`. Review output before applying; unrelated files are
left alone. Existing symlinked parent directories are skipped rather than followed.
For a minimal upgrade on an existing S10 installation:

```sh
./install.sh --upgrade
./install.sh --upgrade --apply
systemctl --user daemon-reload
systemctl --user start s10-widgets.service
s10-widgets --catalog
```

Reload Waybar or sign out and sign back in for its new button. Niri config is
validated with `niri validate`. The service starts during subsequent niri sessions.
To stop widgets immediately: `systemctl --user stop s10-widgets.service`.
You can hide the cards instead without stopping the manager.

The GTK, layer-shell and playerctl dependencies are listed in the package manifest.
On a new Arch installation review the hardware-specific package list before
installing it; the user-space installer never changes `/etc`, EFI or the bootloader.

See [boot recovery and performance notes](docs/boot-recovery.md) for the
reported dual-boot incident and safe diagnostic checks.
