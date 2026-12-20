#!/usr/bin/env bash
# Link individual files, never replace whole configuration trees.
set -euo pipefail
repo="$(cd "$(dirname "$0")" && pwd -P)"
apply=false
upgrade=false
for arg in "$@"; do
  case "$arg" in
    --apply) apply=true ;;
    --upgrade) upgrade=true ;;
    --dry-run) ;;
    *) echo "Usage: $0 [--dry-run|--apply] [--upgrade]" >&2; exit 2 ;;
  esac
done
backup="$HOME/.local/state/s10-install/$(date +%Y%m%d-%H%M%S)-$$"
link_file() {
  local rel="$1" src="$repo/$1" dest="$HOME/$1" parent
  [[ -f "$src" ]] || return 0
  # Existing directory-level symlinks to this repo are already managed.
  if [[ -e "$dest" && "$(realpath "$dest")" == "$(realpath "$src")" ]]; then return; fi
  parent="$(dirname "$dest")"
  if [[ "$(realpath -m "$parent")" != "$parent" ]]; then
    echo "SKIP: symlinked parent $parent (review manually)"
    return
  fi
  if [[ -d "$dest" && ! -L "$dest" ]]; then
    echo "SKIP: directory at $dest (review manually)"
    return
  fi
  printf '%s %s\n' "$(if $apply; then echo LINK; else echo PLAN; fi)" "$rel"
  $apply || return 0
  mkdir -p "$parent"
  if [[ -e "$dest" || -L "$dest" ]]; then
    mkdir -p "$backup/$(dirname "$rel")"
    mv -- "$dest" "$backup/$rel"
    echo "  backed up to $backup/$rel"
  fi
  if ! ln -s -- "$src" "$dest"; then
    if [[ -e "$backup/$rel" || -L "$backup/$rel" ]]; then mv -- "$backup/$rel" "$dest"; fi
    return 1
  fi
}
if $upgrade; then
  # Targeted widget and portability upgrade, without touching unrelated dotfiles.
  files=(
    .config/niri/config.kdl .config/waybar/config.jsonc .config/waybar/style.css
    .config/rofi/config.rasi .config/xdg-desktop-portal/niri-portals.conf
    .config/s10-widgets/style.css .config/fish/config.fish
    .config/systemd/user/s10-widgets.service
    .config/systemd/user/s10-dash.service .config/systemd/user/s10-dash-input.service
    .local/bin/s10-widgets .local/bin/s10-doctor .local/bin/s10-repair
    .local/share/applications/s10-widgets.desktop .local/share/applications/antigravity-ide.desktop
  )
  for rel in "${files[@]}"; do link_file "$rel"; done
else
  while IFS= read -r -d '' src; do
    rel="${src#"$repo/"}"
    case "$rel" in
      */__pycache__/*|*.pyc|*/jobhunter-morning.service) continue ;;
    esac
    link_file "$rel"
  done < <(find "$repo/.config" "$repo/.local/bin" "$repo/.local/share/applications" -type f -print0)
  icon="$HOME/.local/share/icons/S10-Pointer"
  if [[ ! -e "$icon" && ! -L "$icon" ]]; then
    echo "Cursor: $icon"
    if $apply; then mkdir -p "$(dirname "$icon")"; ln -s "$repo/cursor/S10-Pointer" "$icon"; fi
  fi
fi
if $apply; then
  echo "Done. Original files (if any): $backup"
  echo 'Run systemctl --user daemon-reload; then start s10-widgets.service from a niri session.'
else
  echo "Dry run only. Add --apply when ready. No changes made."
fi
echo "System, EFI and boot files are never installed by this script."
