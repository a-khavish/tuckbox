# Tuckbox

**A place to keep the things you keep retyping, and one key to get them back.**

Your email signature. A postal address. A bank account number. That command
you look up every single time. An emoji buried three menus deep.

Press one key combination — anywhere, in any app — type a few letters, press
Enter. It's on your clipboard. Paste it.

![Version](https://img.shields.io/badge/version-1.0.0-4682b4)
![Platform](https://img.shields.io/badge/platform-Linux-informational)
![Desktop](https://img.shields.io/badge/desktop-Wayland%20%7C%20X11-informational)
![Licence](https://img.shields.io/badge/licence-MIT-green)

<p align="center">
  <img src="docs/screenshots/picker-search.png"
       alt="The Tuckbox picker, part-way through a search for 'address'"
       width="720">
</p>

<p align="center">
  <em>Press your shortcut anywhere. Type. Press Enter. It's on your
  clipboard.</em>
</p>

---

## Contents

- [Is this for me?](#is-this-for-me)
- [Platforms tested](#platforms-tested)
- [Installing](#installing)
- [Your first five minutes](#your-first-five-minutes)
- [The picker](#the-picker)
- [The library](#the-library)
- [Every feature](#every-feature)
- [Settings](#settings)
- [When something is not working](#when-something-is-not-working)
- [Where your things are kept](#where-your-things-are-kept)
- [Uninstalling](#uninstalling)
- [For developers](#for-developers)

---

## Is this for me?

Probably, if you have ever:

- retyped your address into a delivery form for the hundredth time
- gone hunting through old emails for a reference number
- searched the web for the same command you ran last week
- kept a scratch file of snippets you have to open and scroll through

Tuckbox is a small Linux app. It is not a note-taking app and not a password
manager. It holds short things you need often and makes them one keystroke
away.

**Everything stays on your own computer.** There is no account, no sync, and
no network connection of any kind. Your things live in one file you can copy
to back up.

---

## Platforms tested

| Platform | Version tested | Status |
|---|---|:---:|
| **Linux — Ubuntu** | 26.04 | ✅ Tested, working correctly |
| Linux — Fedora | — | ❌ Not tested |
| Linux — Arch | — | ❌ Not tested |
| Linux — Debian | — | ❌ Not tested |
| Linux — openSUSE | — | ❌ Not tested |
| macOS | — | ❌ Not supported |
| Windows | — | ❌ Not supported |

Tuckbox is built for Linux and uses Linux desktop plumbing throughout, so
macOS and Windows are not planned. The untested Linux distributions have
install steps written for them and should work — they just have not been
confirmed by anyone yet. If you try one, opening an issue to say how it went
is genuinely useful.

**Desktops:** works on both Wayland and X11, on GNOME, KDE, and wlroots
compositors such as Sway and Hyprland. Automatic pasting needs a bit of extra
setup on Wayland, which the installer handles and explains.

---

## Installing

### Ubuntu and Debian

Download `tuckbox_1.0.0_all.deb` from the
[latest release](https://github.com/khavishauckaloo/tuckbox/releases/latest),
then:

```bash
sudo apt install ./tuckbox_1.0.0_all.deb
```

`apt install ./file.deb` rather than `dpkg -i` so the dependencies come
with it. Then run `tuckbox setup` once to pick your shortcut and turn on
the optional extras.

### Fedora

```bash
sudo dnf install ./tuckbox-1.0.0-1.noarch.rpm
```

### Arch

```bash
makepkg -si   # from packaging/PKGBUILD
```

### Any distribution, from source

You need three commands. Copy them one at a time into a terminal.

```bash
git clone https://github.com/khavishauckaloo/tuckbox.git
cd tuckbox
./setup.py
```

Works on any distribution. The installer asks a few plain-language questions along the way,
and every one of them has a sensible default — if you are not sure, press
Enter.

**What it asks about:**

| Question | What it means |
|---|---|
| Install missing pieces? | GTK 4 and a clipboard tool, if your system hasn't got them. Needs your password, the same as installing anything else. |
| Add `~/.local/bin` to your PATH? | Lets you type `tuckbox` in a terminal. Harmless either way. |
| Set up terminal lookups? | Adds one line to your shell so `tuckbox ?something` works. |
| Set up automatic pasting? | Installs a small helper so Tuckbox can press Ctrl+V for you. Optional — copying works without it. |

When it finishes you'll have Tuckbox in your applications menu, an icon on
your desktop, and it will start automatically when you log in.

**One thing is not set for you: the keyboard shortcut.** No combination is
free on every desktop, and picking one that silently does nothing on your
machine would be worse than picking none. So you choose it — first thing in
[Your first five minutes](#your-first-five-minutes).

> **Updating later?** `git pull` then `./setup.py` again. Your entries and
> settings are untouched.

---

## Your first five minutes

### 1. Choose your shortcut

Open Tuckbox from your applications menu. In the sidebar click
**Preferences**. Under **Global shortcut**, click the key field, press the
combination you want, and click **Apply**.

Good choices: `Ctrl+Alt+Space`, `Super+V`, `Ctrl+Shift+Space`.

Avoid anything your desktop already uses. If you press your new shortcut and
nothing happens, something else owns it — go back and pick another.

### 2. Add something

Click **New entry**. Fill in:

- **Search key** — what you'll type to find it. Make it something you'd
  actually think of. `work email`, not `em1`.
- **Content** — the thing itself.

Click **Save**.

### 3. Try it

Click into any other window — a browser, a text editor, anything. Press your
shortcut. Type a few letters of your search key. Press Enter.

It's on your clipboard. Press Ctrl+V.

That's the whole app. Everything below is detail.

---

## The picker

The small window your shortcut opens. Deliberately plain: a search box, some
filters, your results.

### Searching

<img src="docs/screenshots/picker-open.png"
     alt="The picker when it first opens, showing all entries"
     width="700">

Type anything. Results narrow as you type. **A whole phrase works as well as
a single word** — spaces are part of what you're searching for, not a
separator, so `invoice footer note` is one search and not three.

Three buttons decide where the search looks:

| Button | Searches |
|---|---|
| **Search key** | The name you gave the entry |
| **Keywords** | The extra words you tagged it with |
| **Type** | The category it's in |

Turn off the ones you don't want. At least one stays on, because searching
nowhere finds nothing. Your choice is remembered.

Below that is a row of chips, one per type you actually have entries in, plus
**All**. Click a chip to show only that type; click it again to go back.

> **The content of your entries is never searched.** That's deliberate — it
> keeps results predictable. If you want something findable by a word that
> isn't in its name, add that word to **Keywords**.

### Keys

| Key | What it does |
|---|---|
| `Enter` | Copy the highlighted entry and close |
| `Shift` + `Enter` | The alternate action — see below |
| `↑` `↓` | Move between results |
| Right-click | Show everything about an entry |
| `Esc` | Close without copying |

**The alternate action** depends on the entry. For a command set to run, it
inserts instead of running. For a file, it copies the file itself rather
than its path.

The picker only ever reads from your library. There is nothing you can break
in there by accident.

---

## The library

The main window, in three columns: types on the left, your entries in the
middle, the editor on the right.

![The Tuckbox library window](docs/screenshots/library.png)

### The editor fields

![The entry editor](docs/screenshots/editor.png)

| Field | What it's for |
|---|---|
| **Search key** | What you type to find this. The field that matters most. No two entries can share one. |
| **Type** | Which group it's in — your own categories. |
| **Keywords** | Other words that should find it. Comma separated. |
| **Description** | A note to yourself about what this is. Shown under the search key in the picker. Grows as you type. |
| **Content** | The thing itself. **Text** for anything typed; **File** for a picture, PDF or signature image, up to 20 MB. |

Switching between **Text** and **File** clears the other side, and tells you
before it does.

If you start editing and then click away — to another entry, another type, or
Preferences — Tuckbox stops and asks whether to save. It will not lose your
work quietly.

### Types

A type is a label you group entries under, with an icon so you can tell them
apart at a glance. Addresses. Git commands. SQL snippets. Whatever matches
how you actually think about your own material.

**Tuckbox ships with no types at all, on purpose.** Categories somebody else
chose are usually wrong for you, and half-used ones are worse than none. The
first type you make is one you wanted.

- **Make one** — the `＋` at the top of the sidebar. Name it, give it an icon
  (an emoji, one or two letters, or an image file you upload).
- **Delete some** — **Delete types…** at the bottom. Tick several, confirm.
  You're asked what to do with the entries inside: keep them, or remove them
  too.
- **Rename** — not directly. Make the new type, move the entries over, delete
  the old one.

### Deleting entries

Click **Delete entries**. A tick box appears on every row. Tick what you want
gone and confirm. **The confirmation lists exactly what will be removed, by
name, before anything happens.** Click a ticked row again to untick it.

---

## Every feature

### Import from a spreadsheet

Already keep this stuff in a spreadsheet? Don't retype it. **From sheet**
reads `.xlsx` and `.csv`.

Put a header row at the top and name your columns. Tuckbox is relaxed about
capitals and wording:

| Column | Holds | Required |
|---|---|:---:|
| `key` | The search key | ✅ |
| `kind` | The type — created for you if it doesn't exist | |
| `note` | The description (also `description`, `purpose`, `about`, `why`, `comment`) | |
| `body` | The content | |
| `tags` | Keywords, comma separated | |

**The first press shows you what it found** — how many rows, how many new
types, anything it couldn't read — without changing a thing. Press again to
go ahead. Nothing is imported until that second press.

### Terminal lookups

If you live in a shell, type a question mark and your search key:

```
tuckbox ?git undo
```

The matching command appears on your next prompt, written out and ready to
read. **Nothing runs until you press Enter yourself.** Everything after the
question mark is the search key, spaces and all.

Works in **bash**, **zsh** and **fish**. The installer offers to set it up.

> In fish, `?` is normally a wildcard character. The installer offers to turn
> that off (`set -U fish_features qmark-noglob`) so question marks behave
> like ordinary characters. If you'd rather not change that, quote it
> instead: `tuckbox "?git undo"`.

### Automatic pasting

Choosing an entry always copies it. Turn on **Paste automatically after
choosing** and Tuckbox goes one step further and presses Ctrl+V for you, so
the text lands where you were typing.

**How does it know where?** It doesn't, and doesn't need to. The picker
hides, your desktop hands focus back to whatever had it before, and a moment
later the keystroke goes in at system level — landing wherever focus now is.
That's what **Paste delay** is for: handing focus back isn't instant.

This needs a small helper, and which one depends on your session:

| Your session | Helper | Extra setup |
|---|---|---|
| X11 | `xdotool` | None |
| Sway, Hyprland, other wlroots | `wtype` | None |
| GNOME, KDE | `ydotool` | Needs access to a device file, and a log out and back in |

`./setup.py` works out which you need, offers to install it, and explains any
permission **before** changing anything.

If a paste ever fails you get a notification saying why. The entry is on your
clipboard either way, so Ctrl+V still works.

### Files, not just text

An entry can hold a file instead of text — a signature image, a logo, a PDF
you send often, up to 20 MB. Choosing it puts the **file itself** on your
clipboard, so it pastes into a chat or an email as a real attachment.

### Tray icon

An icon near your clock. Click for the picker, right-click for a menu. Turn
it off in Preferences if you'd rather not have one.

### Starts at login

On by default, so your shortcut works straight after a reboot without you
opening anything.

### Export and packs

Three buttons sit along the top of the library window:

| Button | What it does |
|---|---|
| **Export** | Saves your entries as a `.tuckbox` pack file |
| **From sheet** | Loads entries from a `.csv` or `.xlsx` spreadsheet |
| **Import** | Installs a `.tuckbox` pack somebody shared with you |

A **pack** is a bundle of ready-made entries in a single file. Install one and
it appears as its own section in the sidebar, kept separate from your own
entries.

---

## Settings

![Preferences](docs/screenshots/preferences.png)

Everything in **Preferences**, in order. Changes save as you make them —
there is no save button and nothing to confirm.

| Setting | What it does |
|---|---|
| **Key that opens the picker** | Your shortcut. None is set until you choose one. |
| **Start Tuckbox when I log in** | Runs the background process at login so the shortcut works after a reboot. |
| **Show a tray icon while running** | An icon near your clock. |
| **Closing a window keeps Tuckbox running** | On: closing hides the window, shortcut keeps working. Off: closing quits entirely. |
| **Show created dates in lists** | Adds the date each entry was added. |
| **Paste automatically after choosing** | Presses Ctrl+V for you. Off by default — copying always works, pasting needs a helper. |
| **Send Ctrl+Shift+V instead of Ctrl+V** | Terminals use the shifted form. |
| **Close the picker after choosing** | Off keeps it open so you can copy several things in a row. |
| **Results shown in the picker** | How many rows at most, 5 to 200. |
| **Paste delay (ms)** | How long to wait for focus to return. Raise it if an automatic paste sometimes misses. |
| **Run the command straight away** | For terminal lookups. Off waits on your prompt; on runs immediately. |
| **Keep my library** | Next to Uninstall. Ticked, your entries are backed up and left behind. |
| **Uninstall Tuckbox** | Removes the app, launcher, icon and startup entry. |

There's a full copy of all of this inside the app — **Manual** in the
sidebar — so you never have to come back here to look something up.

![The in-app manual](docs/screenshots/manual.png)

---

## When something is not working

**Run this first:**

```bash
tuckbox doctor
```

It prints what's set up and what isn't, in plain words, and gives you the one
command that fixes each thing it finds. Usually that's the end of it.

| Symptom | What's happening |
|---|---|
| The shortcut does nothing | Something else owns that combination. Pick another in Preferences. |
| The picker opens behind other windows | Check the `picker focus` line in doctor. If it says `strict`, your desktop is set to never let a window come forward — doctor prints the command to change it. |
| Automatic pasting does nothing | Check the `paste backend` line. On GNOME and KDE this usually means a log out and back in is still needed. |
| Nothing I change takes effect | An old copy is still running. `tuckbox restart`. |
| `tuckbox ?key` does nothing | Your shell reads its startup file only when it opens. Open a new terminal. |
| The app won't start at all | `tuckbox doctor` will say if GTK 4 is missing. `./setup.py` installs it. |

---

## Where your things are kept

| What | Where |
|---|---|
| Your library | `~/.local/share/tuckbox/snips.db` |
| Your settings | `~/.config/tuckbox/settings.json` |

**To back up:** copy that first file somewhere safe. **To move machines:**
copy it across. That's all there is to it.

---

## Uninstalling

Either way works:

```bash
tuckbox uninstall
```

Or **Preferences → Uninstall Tuckbox** in the app.

It removes the program, the launcher, the desktop icon and the startup entry.
Tick **Keep my library** first if you want your entries backed up and left
behind for a future reinstall.

---

## For developers

Python 3.10+, GTK 4 via PyGObject, SQLite. No runtime dependencies beyond
those and a clipboard tool.

```
tuckbox/
  app.py          Gio.Application, window lifecycle, D-Bus activation
  ui_picker.py    the picker window
  ui_manager.py   the library window
  db.py           SQLite schema, entries, migrations
  search.py       ranked search over key, keywords and type
  clipboard.py    copy and paste backends
  integration.py  desktop entries, autostart, uninstall
  shell.py        bash/zsh/fish `?key` lookups
  sheets.py       spreadsheet import
  manual.py       the in-app manual text
  shortcuts.py    global shortcut registration
  tray.py         StatusNotifierItem over D-Bus
```

Running from a checkout, without installing:

```bash
./bin/tuckbox manage
```

Tests:

```bash
python3 -m unittest discover -s tests
```

280 tests, no network, no display required.

### Design notes

A few decisions that look odd until you know why:

- **No default types.** Categories somebody else picked are usually wrong,
  and a half-used category is worse than none.
- **No default shortcut.** No combination is free on every desktop. Shipping
  one that silently does nothing is worse than asking.
- **Content is never searched.** Searching keys and tags keeps results
  predictable; searching bodies makes every query noisy.
- **The picker is rebuilt on every summon.** Wayland won't re-raise a window
  it has already seen mapped and hidden — it shows a tray notification
  instead. A window mapping for the first time is treated as an app opening
  and gets focus under the default policy.

---

## Licence

MIT — see [LICENSE](LICENSE). Do what you like with it.
