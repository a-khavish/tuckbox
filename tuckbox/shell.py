"""Running entries from a terminal.

`tuckbox ?key` looks a snippet up and puts it on the next prompt, ready
to read before you press Enter. That last part cannot be done by a
command on its own: a child process cannot type into its parent's
readline buffer. So the work is split — this module resolves the entry
and prints it, and a small shell function, which runs *inside* the
shell, puts the text on the command line.

Each shell has its own way of doing that:

  zsh   print -z   pushes text onto the editor buffer stack
  bash  read -e -i  draws an editable line pre-filled with the text
  fish  commandline --replace  sets the current command line

All three end the same way: the command is in front of you and nothing
has run yet.
"""

from __future__ import annotations

from .db import Database, Entry
from .search import search

#: What `tuckbox ?key` does once it has found something.
MODES = {
    "insert": "put it on the next prompt and wait",
    "run": "run it straight away",
}
DEFAULT_MODE = "insert"


class Ambiguous(Exception):
    """Several entries matched, so the caller must choose."""

    def __init__(self, matches: list[Entry]):
        super().__init__(f"{len(matches)} entries match")
        self.matches = matches


class NotFound(Exception):
    pass


def tidy(query: str) -> str:
    """Normalise a key typed at a prompt.

    Everything after the `?` is the key, spaces and all, so this has to
    cope with however it was typed: trailing spaces from a careless
    keystroke, two spaces between words, a tab pasted in from somewhere.
    """
    return " ".join(query.split())


def resolve(db: Database, query: str, settings: dict | None = None) -> Entry:
    """The one entry `query` means, or an error saying why not.

    An exact key wins outright, even when other entries start with the
    same words: typing a key in full should never be ambiguous.
    """
    query = tidy(query)
    if not query:
        raise NotFound("nothing to look up")

    exact = db.get_by_key(query)
    if exact is None:
        # The key may have been stored with odd spacing, or typed in a
        # different case. Either way the user meant this one.
        wanted = query.casefold()
        for candidate in db.all_entries():
            if tidy(candidate.key).casefold() == wanted:
                exact = candidate
                break
    if exact is not None:
        if exact.blob:
            raise NotFound(f"“{exact.key}” holds a file, not text")
        return exact

    names = {}
    if settings is not None:
        from . import kinds
        names = {k: kinds.label(k)
                 for k in kinds.all_kinds(settings, list(db.kind_counts()))}

    hits = [e for e in search(db.all_entries(), query, limit=10,
                              kind_names=names) if not e.blob]
    if not hits:
        raise NotFound(f"nothing matches “{query}”")
    if len(hits) > 1 and hits[0].score == hits[1].score:
        raise Ambiguous(hits)
    return hits[0]


def mode_of(settings: dict) -> str:
    value = str(settings.get("terminal_action") or DEFAULT_MODE)
    return value if value in MODES else DEFAULT_MODE


#: Exported by the shell function, so the CLI can tell whether the shell
#: that called it has the function loaded. A shell opened before setup
#: ran has not, and nothing explains that on its own.
MARKER = "TUCKBOX_SHELL_FUNCTION"

BASH = r'''
# Tuckbox: `tuckbox ?key` puts an entry on your next prompt.
export TUCKBOX_SHELL_FUNCTION=1
tuckbox() {
  case "$1" in
    '?'*)
      local __tb_key __tb_out __tb_mode __tb_cmd
      # Everything after the ? is the key, spaces included.
      __tb_key="$*"
      __tb_key="${__tb_key#*\?}"
      __tb_out="$(command tuckbox resolve -- "$__tb_key")" || return $?
      __tb_mode="${__tb_out%%$'\n'*}"
      __tb_cmd="${__tb_out#*$'\n'}"
      [ -n "$__tb_cmd" ] || return 1
      if [ "$__tb_mode" = run ]; then
        eval "$__tb_cmd"
      else
        local __tb_line
        IFS= read -r -e -i "$__tb_cmd" -p "" __tb_line || return 1
        [ -n "$__tb_line" ] || return 0
        history -s "$__tb_line"
        eval "$__tb_line"
      fi
      ;;
    *) command tuckbox "$@" ;;
  esac
}
'''

ZSH = r'''
# Tuckbox: `tuckbox ?key` puts an entry on your next prompt.
export TUCKBOX_SHELL_FUNCTION=1

tuckbox() {
  case "$1" in
    '?'*)
      local __tb_key __tb_out __tb_mode __tb_cmd
      # Everything after the ? is the key, spaces included.
      __tb_key="$*"
      __tb_key="${__tb_key#*\?}"
      __tb_out="$(command tuckbox resolve -- "$__tb_key")" || return $?
      __tb_mode="${__tb_out%%$'\n'*}"
      __tb_cmd="${__tb_out#*$'\n'}"
      [[ -n "$__tb_cmd" ]] || return 1
      if [[ "$__tb_mode" == run ]]; then
        eval "$__tb_cmd"
      else
        print -z -- "$__tb_cmd"
      fi
      ;;
    *) command tuckbox "$@" ;;
  esac
}

# zsh treats ? as a wildcard and gives up before the function is ever
# called, so globbing is turned off for this one command. This has to
# come after the function, or it would expand inside its definition.
alias tuckbox='noglob tuckbox'
'''

FISH = r'''
# Tuckbox: `tuckbox ?key` puts an entry on your next prompt.
#
# fish treats ? as a wildcard, so an unquoted key fails before this
# function is ever reached. Two ways round it:
#
#   tuckbox "?go to downloads"          quote the key, or
#   set -U fish_features qmark-noglob   make ? an ordinary character
#
# The second is a fish feature flag, set once and remembered. It is how
# fish itself means to behave in a later release, and it applies to
# every fish session, not just this command.
set -gx TUCKBOX_SHELL_FUNCTION 1
function tuckbox
    # A regex, not a glob: with qmark-noglob on, fish stops
    # honouring a backslash-escaped ? inside a glob pattern,
    # and the test then fails without saying anything.
    if string match -qr '^\?' -- $argv[1]
        # Everything after the ? is the key, spaces included.
        set -l __tb_key (string join ' ' -- $argv | string replace -r '^[^?]*\\?' '')
        set -l __tb_out (command tuckbox resolve -- $__tb_key)
        or return $status
        set -l __tb_mode $__tb_out[1]
        set -l __tb_cmd (string join \n $__tb_out[2..-1])
        test -n "$__tb_cmd"; or return 1
        if test "$__tb_mode" = run
            eval $__tb_cmd
        else
            commandline --replace -- $__tb_cmd
        end
    else
        command tuckbox $argv
    end
end
'''

SNIPPETS = {"bash": BASH, "zsh": ZSH, "fish": FISH}


def snippet(shell: str) -> str:
    try:
        return SNIPPETS[shell].strip() + "\n"
    except KeyError:
        raise ValueError(
            f"no shell function for {shell!r}; "
            f"try one of {', '.join(sorted(SNIPPETS))}"
        ) from None


#: Shown after printing a snippet, where a shell needs more than the line.
NOTES = {
    "fish": (
        "fish treats ? as a wildcard, so an unquoted key never reaches "
        "tuckbox.\nEither quote it:  tuckbox \"?go to downloads\"\n"
        "or make ? an ordinary character, once:\n"
        "    set -U fish_features qmark-noglob\n"
        "That is a fish feature flag and it applies to every fish session."
    ),
}


def rc_line(shell: str) -> str:
    """The one line to add to a shell's startup file.

    Guarded, so that uninstalling Tuckbox later leaves a line that does
    nothing rather than an error on every shell that starts.
    """
    if shell == "fish":
        return "type -q tuckbox; and tuckbox shell-init fish | source"
    return ('command -v tuckbox >/dev/null && '
            'eval "$(tuckbox shell-init %s)"' % shell)
