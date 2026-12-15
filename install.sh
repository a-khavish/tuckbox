#!/usr/bin/env bash
# Tuckbox installer — system packages, the app, launcher, autostart and
# everything but the keyboard shortcut, in one go.
#
#   git clone <repo> && cd tuckbox && ./install.sh
#
# Options:
#   --no-deps        skip installing distribution packages
#   --no-autostart   install, but don't start at login
#   --shortcut X     bind a key now, e.g. --shortcut '<Alt>space'
#                    (none is bound unless you ask)
#   --no-terminal    skip setting up  tuckbox ?key  in your shell
#   --add-path       add ~/.local/bin to PATH without asking
#   --no-add-path    never touch your shell config
#   --yes            accept every prompt (unattended install)
#   --uninstall      remove everything again

set -uo pipefail

SHORTCUT=""
SKIP_DEPS=0
SKIP_AUTOSTART=0
DO_UNINSTALL=0
PATH_CHOICE=ask        # ask | yes | no
TERM_CHOICE=ask        # ask | yes | no
PASTE_CHOICE=ask       # ask | yes | no
ASSUME_YES=0

while [ $# -gt 0 ]; do
  case "$1" in
    --no-deps)       SKIP_DEPS=1 ;;
    --no-autostart)  SKIP_AUTOSTART=1 ;;
    --shortcut)      SHORTCUT="${2:-}"; shift ;;
    --add-path)      PATH_CHOICE=yes ;;
    --no-add-path)   PATH_CHOICE=no ;;
    --terminal)      TERM_CHOICE=yes ;;
    --no-terminal)   TERM_CHOICE=no ;;
    --paste)         PASTE_CHOICE=yes ;;
    --no-paste)      PASTE_CHOICE=no ;;
    -y|--yes)        ASSUME_YES=1 ;;
    --uninstall)     DO_UNINSTALL=1 ;;
    -h|--help)       sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

say()  { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m !! \033[0m%s\n' "$*"; }
die()  { printf '\033[1;31m !! \033[0m%s\n' "$*" >&2; exit 1; }
note() { printf '    %s\n' "$*"; }

interactive() {
  [ "$ASSUME_YES" = 1 ] && return 1
  [ -t 0 ] && return 0
  [ -r /dev/tty ] && [ -t 1 ] && return 0
  return 1
}

# ask <question> [default y|n] -> 0 for yes, 1 for no
ask() {
  local question="$1" default="${2:-y}" hint reply
  if [ "$default" = y ]; then hint="[Y/n]"; else hint="[y/N]"; fi

  if ! interactive; then
    [ "$default" = y ] && return 0 || return 1
  fi

  while true; do
    printf '\033[1;36m ?\033[0m  %s %s ' "$question" "$hint"
    if [ -r /dev/tty ]; then read -r reply </dev/tty; else read -r reply; fi
    reply="$(printf '%s' "${reply:-$default}" | tr '[:upper:]' '[:lower:]')"
    case "$reply" in
      y|yes) return 0 ;;
      n|no)  return 1 ;;
      *)     note "please answer y or n" ;;
    esac
  done
}

user_shell() { basename "${SHELL:-/bin/bash}"; }

shell_rc() {
  case "$(user_shell)" in
    zsh)  printf '%s/.zshrc' "${ZDOTDIR:-$HOME}" ;;
    fish) printf '%s/.config/fish/config.fish' "$HOME" ;;
    bash) if [ -f "$HOME/.bashrc" ]; then printf '%s/.bashrc' "$HOME"
          else printf '%s/.profile' "$HOME"; fi ;;
    *)    printf '%s/.profile' "$HOME" ;;
  esac
}

path_line() {
  if [ "$(user_shell)" = fish ]; then
    printf 'fish_add_path -g "$HOME/.local/bin"'
  else
    printf 'export PATH="$HOME/.local/bin:$PATH"'
  fi
}

on_path() {
  case ":$PATH:" in *":$HOME/.local/bin:"*) return 0 ;; esac
  return 1
}

# Offer to set up pasting straight into the app you were using.
#
# Picking an entry always copies it. Pasting it for you means pressing
# Ctrl+V on your behalf, and that needs a tool that can type:
#
#   X11               xdotool, no permissions needed
#   wlroots           wtype, no permissions needed
#   GNOME and KDE     ydotool, which types through /dev/uinput and so
#                     needs that device opened to your user
#
# The last one is the only one that costs anything, and it is spelled
# out before anything is changed.
paste_tool_for_session() {
  if [ "${XDG_SESSION_TYPE:-}" = "x11" ]; then
    echo xdotool
    return
  fi
  case "$(printf '%s' "${XDG_CURRENT_DESKTOP:-}${XDG_SESSION_DESKTOP:-}" \
          | tr 'A-Z' 'a-z')" in
    *sway*|*hyprland*|*wayfire*|*river*|*labwc*|*niri*) echo wtype ;;
    *) echo ydotool ;;
  esac
}

setup_uinput_access() {
  local rule=/etc/udev/rules.d/80-tuckbox-uinput.rules
  note "ydotool types through /dev/uinput, which is closed to users by"
  note "default. This opens it to the 'input' group and adds you to it."
  echo

  if ! ask "Allow that? (needs sudo, and a log out afterwards)" y; then
    note "Skipped. Pasting will not work until /dev/uinput is readable."
    return 1
  fi

  printf 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"\n' \
    | sudo tee "$rule" >/dev/null || { warn "Could not write $rule"; return 1; }
  sudo udevadm control --reload-rules >/dev/null 2>&1
  sudo udevadm trigger --name-match=uinput >/dev/null 2>&1
  sudo usermod -aG input "$USER" || { warn "Could not add you to 'input'"; return 1; }
  say "Done — log out and back in for the group to take effect"
  return 0
}

start_ydotoold() {
  local unit="$HOME/.config/systemd/user/ydotoold.service"

  # Debian, Ubuntu and Fedora ship a unit with the package and enable it.
  # Writing a second one means two daemons contending for /dev/uinput,
  # so use theirs when it is there.
  local shipped
  for shipped in ydotool ydotoold; do
    [ "$shipped.service" = "$(basename "$unit")" ] && [ -e "$unit" ] && continue
    if systemctl --user cat "$shipped.service" >/dev/null 2>&1; then
      if [ -e "$unit" ]; then
        # An earlier run of this installer wrote one before we knew the
        # package shipped its own. Having both is the problem.
        systemctl --user disable --now "$(basename "$unit")" >/dev/null 2>&1
        rm -f "$unit"
        systemctl --user daemon-reload >/dev/null 2>&1
        note "Removed a duplicate daemon this installer added earlier"
      fi
      if systemctl --user enable --now "$shipped.service" >/dev/null 2>&1; then
        say "$shipped.service is running and will start at login"
      else
        warn "Could not start $shipped.service; run it yourself: ydotoold &"
      fi
      return
    fi
  done

  mkdir -p "$(dirname "$unit")"
  cat > "$unit" <<EOF
[Unit]
Description=ydotool daemon (used by Tuckbox to paste)

[Service]
ExecStart=$(command -v ydotoold)
Restart=on-failure

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload >/dev/null 2>&1
  if systemctl --user enable --now ydotoold.service >/dev/null 2>&1; then
    say "ydotoold is running and will start at login"
  else
    warn "Could not start ydotoold; run it yourself with: ydotoold &"
  fi
}

setup_paste() {
  [ "$PASTE_CHOICE" = no ] && return 0
  local tool
  tool="$(paste_tool_for_session)"

  echo
  say "Pasting into the app you were using"
  note "Picking an entry always copies it. Tuckbox can also press Ctrl+V"
  note "for you, so the text lands where you were typing."
  echo

  if command -v "$tool" >/dev/null 2>&1; then
    say "$tool is already installed"
  else
    note "This needs $tool, which is not installed."
    if [ "$PASTE_CHOICE" != yes ] && ! ask "Install $tool?" y; then
      note "Skipped. Entries will still be copied; press Ctrl+V yourself."
      return 0
    fi
    install_one "$tool" || { warn "Could not install $tool"; return 0; }
  fi

  if [ "$tool" = ydotool ]; then
    setup_uinput_access || return 0
    command -v ydotoold >/dev/null 2>&1 && start_ydotoold
  fi

  say "Turning on automatic pasting"
  python3 - <<'PY' 2>/dev/null || true
from tuckbox import config
s = config.load_settings()
s["auto_paste"] = True
config.save_settings(s)
PY
}

install_one() {
  local pkg="$1"
  case "$(detect_distro)" in
    *debian*|*ubuntu*) sudo apt-get install -y "$pkg" ;;
    *fedora*|*rhel*)   sudo dnf install -y "$pkg" ;;
    *arch*)            sudo pacman -S --needed --noconfirm "$pkg" ;;
    *suse*)            sudo zypper install -y "$pkg" ;;
    *) warn "Install $pkg with your package manager"; return 1 ;;
  esac
}

# Offer to wire up `tuckbox ?key` in the terminal.
#
# Two pieces: a function in the startup file, and - for fish only - one
# setting, because fish reads a question mark as a wildcard and gives up
# before the function is reached. Both are offered in plain words; the
# user should not have to know either of those facts.
setup_terminal() {
  local rc sh line marker added=1
  sh="$(user_shell)"
  case "$sh" in bash|zsh|fish) ;; *) return 0 ;; esac

  [ "$TERM_CHOICE" = no ] && return 0

  rc="$(shell_rc)"
  marker="# added by the Tuckbox installer"
  # Guarded, so removing Tuckbox later leaves a line that does nothing
  # instead of an error on every shell that starts.
  if [ "$sh" = fish ]; then
    line='type -q tuckbox; and tuckbox shell-init fish | source'
  else
    line="command -v tuckbox >/dev/null && eval \"\$(tuckbox shell-init $sh)\""
  fi

  echo
  say "Looking up snippets from the terminal"
  note "Type  tuckbox ?your search key  and the command appears on the"
  note "next line, ready to read. Nothing runs until you press Enter."
  echo

  if grep -qsF "$line" "$rc" 2>/dev/null; then
    say "Your $(basename "$rc") is already set up for this"
    added=0
  elif [ "$TERM_CHOICE" = yes ] || ask "Set that up in $(basename "$rc")?" y
  then
    mkdir -p "$(dirname "$rc")"
    {
      printf '\n%s\n' "$marker"
      printf '%s\n' "$line"
    } >> "$rc"
    say "Added it to $rc"
    added=0
  else
    note "To do it later, add this line to $rc:"
    note "  $line"
  fi

  # fish only: a bare ? is a wildcard there, so the shell rejects the
  # line before tuckbox ever sees it.
  if [ "$sh" = fish ] && [ "$added" = 0 ]; then
    if fish -c 'status test-feature qmark-noglob' >/dev/null 2>&1; then
      say "Question marks already work normally in your fish"
    else
      echo
      note "One more thing, just for fish: it reads a question mark as a"
      note "wildcard, so 'tuckbox ?my key' would fail before it starts."
      note "This turns that off, so you can type it plainly."
      note "The only change: a '?' in a filename pattern stops matching"
      note "any single character. Almost nobody relies on that."
      echo
      if [ "$TERM_CHOICE" = yes ] || \
         ask "Make question marks work normally?" y; then
        if fish -c 'set -U fish_features qmark-noglob' >/dev/null 2>&1; then
          say "Done — type  tuckbox ?your search key  as it reads"
        else
          warn "Could not change it; quote the key instead:"
          note '  tuckbox "?your search key"'
        fi
      else
        note "Then put quotes around the key:"
        note '  tuckbox "?your search key"'
      fi
    fi
  fi
}

# Offer to put ~/.local/bin on PATH, and show the command either way.
setup_path() {
  local rc line marker
  rc="$(shell_rc)"
  line="$(path_line)"
  marker="# added by the Tuckbox installer"

  if on_path; then
    say "~/.local/bin is already on your PATH"
    return 0
  fi

  if grep -qsF "$line" "$rc" 2>/dev/null; then
    say "Your $(basename "$rc") already has it — it just needs a new shell"
    note "run:  source $rc"
    return 0
  fi

  echo
  warn "~/.local/bin is not on your PATH."
  note "That is where pip puts the 'tuckbox' command, so without it you"
  note "would have to type the full path every time."
  note ""
  note "Would add to $rc:"
  note "  $line"
  echo

  local wants=1
  case "$PATH_CHOICE" in
    yes) wants=0 ;;
    no)  wants=1 ;;
    *)   if ask "Add it now?" y; then wants=0; else wants=1; fi ;;
  esac

  if [ "$wants" = 0 ]; then
    mkdir -p "$(dirname "$rc")"
    {
      printf '\n%s\n' "$marker"
      printf '%s\n' "$line"
    } >> "$rc" || { warn "could not write to $rc"; wants=1; }
  fi

  if [ "$wants" = 0 ]; then
    say "Added to $rc"
    note "This shell will not see it until you run:"
    note "  source $rc"
    note "New terminals pick it up by themselves."
  else
    echo
    say "Left your shell config alone. To do it later, run:"
    note ""
    note "  echo '$line' >> $rc && source $rc"
    note ""
    note "Until then, Tuckbox still works — start it with:"
    note "  $HOME/.local/bin/tuckbox"
  fi
}

check_gtk() {
  python3 - <<'PY' 2>/dev/null
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk
raise SystemExit(0)
PY
}

check_openpyxl() { python3 -c "import openpyxl" 2>/dev/null; }

# What is missing, in words. GTK being present says nothing about the
# rest, and skipping the whole step because of it used to leave people
# without a clipboard tool or without the reader for .xlsx files.
missing_deps() {
  local gone=""
  check_gtk        || gone="$gone GTK4"
  check_openpyxl   || gone="$gone openpyxl(.xlsx-files)"
  if [ "${XDG_SESSION_TYPE:-}" = "x11" ]; then
    command -v xclip >/dev/null 2>&1 || gone="$gone xclip"
  else
    command -v wl-copy >/dev/null 2>&1 || gone="$gone wl-clipboard"
  fi
  command -v notify-send >/dev/null 2>&1 || gone="$gone libnotify"
  command -v update-desktop-database >/dev/null 2>&1 \
    || gone="$gone desktop-file-utils"
  printf '%s' "${gone# }"
}

# Sourcing with TUCKBOX_INSTALL_LIB=1 gives you the helpers above and
# nothing else, which is how the tests exercise them.
if [ "${TUCKBOX_INSTALL_LIB:-0}" = 1 ]; then
  return 0 2>/dev/null || exit 0
fi

# ----------------------------------------------------------------- uninstall

if [ "$DO_UNINSTALL" = 1 ]; then
  if command -v tuckbox >/dev/null 2>&1; then
    exec tuckbox uninstall
  fi
  exec python3 -m tuckbox.cli uninstall
fi

# ------------------------------------------------------------- system packages

detect_distro() {
  if [ -r /etc/os-release ]; then
    # shellcheck disable=SC1091
    . /etc/os-release
    echo "${ID_LIKE:-$ID}"
  else
    echo unknown
  fi
}

install_deps() {
  local family; family="$(detect_distro)"
  local clip="wl-clipboard"
  [ "${XDG_SESSION_TYPE:-}" = "x11" ] && clip="xclip"

  case "$family" in
    *debian*|*ubuntu*)
      say "Installing packages with apt"
      sudo apt-get update -qq
      sudo apt-get install -y python3-gi python3-gi-cairo gir1.2-gtk-4.0 \
        libnotify-bin "$clip" python3-pip python3-openpyxl \
        desktop-file-utils ;;
    *fedora*|*rhel*)
      say "Installing packages with dnf"
      sudo dnf install -y python3-gobject gtk4 libnotify "$clip" python3-pip \
        python3-openpyxl desktop-file-utils ;;
    *arch*)
      say "Installing packages with pacman"
      sudo pacman -S --needed --noconfirm python-gobject gtk4 libnotify \
        "$clip" python-pip python-openpyxl desktop-file-utils ;;
    *suse*)
      say "Installing packages with zypper"
      sudo zypper install -y python3-gobject python3-gobject-Gdk gtk4 \
        libnotify-tools "$clip" desktop-file-utils ;;
    *)
      warn "Unrecognised distribution — install these yourself:"
      warn "  PyGObject, GTK 4, $clip, libnotify"
      warn "  openpyxl is optional — only needed to read .xlsx files"
      return 1 ;;
  esac
}

echo
say "Tuckbox setup"
note "This will:"
note "  1. install GTK 4, a clipboard tool and the spreadsheet reader,"
note "     if any of them are missing"
note "  2. install the tuckbox command"
note "  3. offer to put ~/.local/bin on your PATH"
note "  4. create the application-menu launcher"
[ "$SKIP_AUTOSTART" = 0 ] && note "  5. start Tuckbox at login"
note "  6. remind you to choose a shortcut"
echo

if [ "$SKIP_DEPS" = 0 ]; then
  gaps="$(missing_deps)"
  if [ -z "$gaps" ]; then
    say "Everything Tuckbox needs is already installed"
  else
    say "Still needed: $gaps"
    install_deps || warn "Carrying on — install the packages above if it fails"
  fi
else
  say "Skipping distribution packages (--no-deps)"
fi

check_gtk || warn "GTK 4 still isn't importable; the windows won't open yet"

# -------------------------------------------------------------- the package

# An already-running Tuckbox keeps serving its own windows from the code it
# started with, so upgrading on top of it looks like nothing changed.
if command -v tuckbox >/dev/null 2>&1; then
  say "Stopping any running copy"
  tuckbox quit >/dev/null 2>&1 || true
  sleep 1
fi
pkill -f '[t]uckbox (daemon|pick|open|manage)' 2>/dev/null || true

say "Installing Tuckbox"
PIP_OUT=""
if ! PIP_OUT="$(python3 -m pip install --user --upgrade --force-reinstall --no-deps . 2>&1)"; then
  if printf '%s' "$PIP_OUT" | grep -q externally-managed-environment; then
    warn "This distribution protects the system Python."
    if command -v pipx >/dev/null 2>&1; then
      say "Falling back to pipx"
      pipx install --force . || die "pipx install failed"
    else
      say "Retrying with --break-system-packages (user site only)"
      python3 -m pip install --user --break-system-packages --upgrade \
        --force-reinstall --no-deps . || die "pip install failed"
    fi
  else
    printf '%s\n' "$PIP_OUT" >&2
    die "pip install failed"
  fi
fi

# Offer to make the command reachable before using it below.
setup_path
setup_terminal
setup_paste

# Whatever was decided, this shell needs it for the rest of the script.
export PATH="$HOME/.local/bin:$PATH"
command -v tuckbox >/dev/null 2>&1 || die "tuckbox did not land on PATH"

# ------------------------------------------------------------ configuration

say "Configuring"
SETUP_ARGS=()
[ -n "$SHORTCUT" ] && SETUP_ARGS+=(--shortcut "$SHORTCUT")
[ "$SKIP_AUTOSTART" = 1 ] && SETUP_ARGS+=(--no-autostart)
tuckbox setup "${SETUP_ARGS[@]}"

say "Starting the background process"
(tuckbox daemon >/dev/null 2>&1 &) || true
sleep 1
say "Running version: $(tuckbox --version 2>/dev/null || echo unknown)"

echo
say "Installed."
if on_path || grep -qsF "$(path_line)" "$(shell_rc)" 2>/dev/null; then
  note "Run 'tuckbox' for the library. Set a shortcut in Preferences."
else
  note "Run '$HOME/.local/bin/tuckbox' for the library. Set a shortcut in Preferences."
fi
note "Remove it any time with:  tuckbox uninstall"
