"""The manual shown inside the app.

The text lives here rather than in ui_manager so that it reads as prose
while you write it, and so a change to the wording never risks the
widget code around it. Each section is a heading and a list of blocks:

    ("p",     "a paragraph")
    ("list",  ["a point", "another point"])
    ("rows",  [("the thing", "what it does")])
    ("tip",   "something worth setting apart")
    ("image", ("file.png", "the caption under it"))

Images name a file in assets/manual/. A missing one is skipped rather
than raising, so a trimmed-down install still shows the text.

Anything rendered through Pango needs escaping, which render() handles;
write plain text here, no markup.
"""

from __future__ import annotations

SECTIONS: list[tuple[str, list[tuple[str, object]]]] = [
    (
        "What Tuckbox is for",
        [
            ("p",
             "Everyone retypes the same things. An email signature, a "
             "postal address, a bank account number, a command you can "
             "never quite remember, an emoji that is three menus deep. "
             "Tuckbox is somewhere to keep those, and a way to get at "
             "them without going looking."),
            ("p",
             "You press one key combination, anywhere, in any app. A "
             "small search box appears. You type part of what you want, "
             "press Enter, and it is on your clipboard ready to paste — "
             "or, if you turn that on, pasted for you straight away."),
            ("p",
             "There are two windows. This one is the library, where you "
             "add and organise things. The other is the picker, the "
             "small search box that the shortcut opens. You will spend "
             "almost all your time in the picker and hardly any here."),
            ("image", ("library.png",
                       "The library window: your types on the left, your "
                       "entries in the middle, the editor on the right.")),
        ],
    ),
    (
        "Getting started in three steps",
        [
            ("rows", [
                ("1. Choose your shortcut",
                 "Open Preferences in the sidebar, click the key field "
                 "under Global shortcut, press the combination you want, "
                 "then click Apply. Nothing is set until you do this, so "
                 "the picker has no key yet."),
                ("2. Add something",
                 "Click New entry, give it a search key, type the content, "
                 "and save. The search key is what you will type to find "
                 "it later, so make it something you would actually "
                 "think of."),
                ("3. Press your shortcut",
                 "Anywhere at all. Type a few letters, press Enter, then "
                 "paste with Ctrl+V."),
            ]),
            ("tip",
             "If you would rather not start from nothing, run  tuckbox "
             "seed  in a terminal and a handful of examples appear, so "
             "you can see the shape of it before writing your own."),
        ],
    ),
    (
        "The picker",
        [
            ("p",
             "The small window your shortcut opens. It is deliberately "
             "plain: a search box, some filters, and your results."),
            ("rows", [
                ("The search box",
                 "Type anything. Results narrow as you type. A whole "
                 "phrase works as well as a single word — spaces are "
                 "part of what you are searching for, not a separator."),
                ("Search key / Keywords / Type",
                 "Three buttons that decide where the search looks. Turn "
                 "off the ones you do not want. At least one stays on, "
                 "because searching nowhere finds nothing. Your choice is "
                 "remembered."),
                ("The row of type chips",
                 "One chip for each type you actually have entries in, "
                 "plus All. Click one to show only that type. Click it "
                 "again to go back to All."),
                ("The result rows",
                 "Each row shows the search key, and underneath it the "
                 "description, a preview of the content, and the "
                 "keywords, separated by dots."),
            ]),
            ("image", ("picker-search.png",
                       "The picker, part-way through a search. Type chips "
                       "across the top, where-to-look buttons below them, "
                       "results underneath.")),
            ("p", "Keys, while the picker is open:"),
            ("rows", [
                ("Enter", "Copy the highlighted entry and close."),
                ("Shift + Enter",
                 "The alternate action. For a command entry set to run, "
                 "this inserts it instead of running it, and the other "
                 "way round. For a file, this copies the file itself "
                 "rather than its path."),
                ("Up / Down", "Move between results."),
                ("Right-click",
                 "Show everything about an entry — the full content, when "
                 "it was added, its type and keywords."),
                ("Escape", "Close without copying anything."),
            ]),
            ("p",
             "The picker never changes your library. It only reads from "
             "it, so there is nothing you can break in there by mistake."),
        ],
    ),
    (
        "The library window",
        [
            ("p",
             "This window, in three columns: the sidebar on the left, "
             "your entries in the middle, and the editor on the right."),
            ("rows", [
                ("All entries",
                 "Everything you have, with a count beside it."),
                ("The type rows",
                 "One per type, each with its icon and how many entries "
                 "it holds. Click one to see only those."),
                ("The ＋ button at the top",
                 "Create a new type. Types are yours to invent — Tuckbox "
                 "ships with none at all."),
                ("Delete types… at the bottom",
                 "Switches the sidebar into picking mode so you can tick "
                 "several types and remove them together. While you are "
                 "picking types, the entry list is locked, so the two "
                 "cannot be confused. Click a ticked row again to "
                 "untick it."),
                ("Packs",
                 "Appears only if you have installed a pack — a bundle of "
                 "ready-made entries shared as a single file."),
                ("Preferences",
                 "Every setting, described further down this page."),
                ("Manual",
                 "This page."),
            ]),
        ],
    ),
    (
        "The middle column: your entries",
        [
            ("rows", [
                ("Sort by",
                 "Search key, type, or when it was added. Remembered "
                 "between sessions."),
                ("The filter box",
                 "Narrows the list as you type. This is for finding "
                 "things to edit — the picker is for finding things to "
                 "use."),
                ("New entry",
                 "Clears the editor and starts a blank one."),
                ("Delete entries",
                 "Puts a tick box on every row. Tick what you want gone, "
                 "then confirm. The confirmation lists exactly what will "
                 "be removed, by name, before anything happens. Click a "
                 "ticked row again to untick it."),
                ("From sheet",
                 "Reads entries out of an .xlsx or .csv file. Described "
                 "in its own section below."),
                ("Export",
                 "Saves your entries as a pack file you can keep or "
                 "share."),
                ("Import",
                 "Installs a pack somebody shared with you. It appears "
                 "as its own section in the sidebar."),
            ]),
        ],
    ),
    (
        "The editor: what each field is",
        [
            ("rows", [
                ("Search key",
                 "What you type in the picker to find this. The one field "
                 "that matters most. Two entries cannot share a key."),
                ("Type",
                 "Which group it belongs to — your own categories, "
                 "whatever you chose to make. Leave it unset and the "
                 "dropdown points you at ＋ to create one."),
                ("Keywords",
                 "Other words that should find this entry. Comma "
                 "separated. Useful when you would look for a thing "
                 "under more than one name."),
                ("Description",
                 "A note to yourself about what this is and why you "
                 "saved it. Shown under the search key in the picker. It "
                 "grows as you type."),
                ("Content",
                 "The thing itself — the text that gets copied. Two "
                 "buttons above it, Text and File, decide which kind "
                 "this is. Switching between them clears the other side, "
                 "and says so before it does."),
                ("Text / File",
                 "Text for anything typed. File for a picture, a PDF, a "
                 "signature image — anything up to 20 MB. A file entry "
                 "puts the file on your clipboard, so it pastes into a "
                 "chat or an email as an attachment."),
                ("Save / Revert",
                 "Save writes your changes. Revert throws them away and "
                 "puts the fields back to what was last saved."),
            ]),
            ("image", ("editor.png",
                       "The editor, with a command entry open.")),
            ("tip",
             "If you start editing something and then click away — to "
             "another entry, another type, or Preferences — Tuckbox stops "
             "and asks whether to save first. It will not lose your work "
             "quietly."),
        ],
    ),
    (
        "Types, and why there are none to begin with",
        [
            ("p",
             "A type is just a label you group entries under, with an "
             "icon so you can tell them apart at a glance. Addresses. "
             "Git commands. SQL snippets. Whatever matches how you "
             "actually think about your own material."),
            ("p",
             "Tuckbox ships with no types at all, on purpose. A set of "
             "categories somebody else chose is usually wrong for you, "
             "and half-used categories are worse than none. So the "
             "first type you make is one you wanted."),
            ("rows", [
                ("Making one",
                 "The ＋ at the top of the sidebar. Give it a name and an "
                 "icon. The icon can be an emoji, one or two letters, or "
                 "an image file you upload."),
                ("Deleting one",
                 "Delete types… at the bottom of the sidebar. You are "
                 "asked what should happen to any entries inside it — "
                 "keep them, or remove them too."),
                ("Renaming",
                 "Not directly. Make the new type, change the entries "
                 "over, then delete the old one."),
            ]),
        ],
    ),
    (
        "Importing from a spreadsheet",
        [
            ("p",
             "If you already keep this material in a spreadsheet, you do "
             "not need to retype it. The From sheet button reads .xlsx "
             "and .csv files."),
            ("p",
             "Put a header row at the top and name the columns. Tuckbox "
             "looks for these, and is relaxed about capitals and "
             "wording:"),
            ("rows", [
                ("key", "The search key. The only column that is "
                        "required."),
                ("kind", "The type. Any type named here that does not "
                         "exist yet is created for you."),
                ("note", "The description. Also accepted as description, "
                         "purpose, about, why or comment."),
                ("body", "The content."),
                ("tags", "Keywords, comma separated."),
            ]),
            ("p",
             "The first time you press the button it shows you what it "
             "found — how many rows, how many new types, anything it "
             "could not read — without changing anything. Press it again "
             "to go ahead. Nothing is imported until that second press."),
        ],
    ),
    (
        "Looking things up in a terminal",
        [
            ("p",
             "Separate from the picker, and useful if you live in a "
             "shell. Type a question mark and your search key:"),
            ("p", "    tuckbox ?git undo"),
            ("p",
             "and the matching command appears on your next prompt, "
             "written out and ready to read. Nothing runs until you "
             "press Enter yourself. Everything after the question mark "
             "is the search key, spaces and all."),
            ("p",
             "This needs a line in your shell's startup file, which "
             "./setup.py offers to add for you. It works in bash, zsh "
             "and fish. Run  tuckbox doctor  to see whether it is loaded "
             "in the shell you are in."),
            ("tip",
             "The setting Run the command straight away changes this: "
             "with it on, the command runs the moment you press Enter on "
             "the tuckbox line, instead of waiting on your prompt."),
        ],
    ),
    (
        "Pasting for you, instead of copying",
        [
            ("p",
             "Choosing an entry always copies it. Turn on Paste "
             "automatically after choosing and Tuckbox goes one step "
             "further and presses Ctrl+V for you, so the text lands "
             "where you were typing."),
            ("p",
             "It never needs to know which window that is. The picker "
             "hides, your desktop hands focus back to whatever had it "
             "before, and a moment later the keystroke goes in at system "
             "level — landing wherever focus now is. That is what Paste "
             "delay is for: handing focus back is not instant."),
            ("p",
             "This needs a helper tool, and which one depends on your "
             "desktop. ./setup.py works out which, offers to install it, "
             "and explains any permission it needs before changing "
             "anything. On GNOME and KDE the tool is ydotool, which "
             "needs access to a device file and a log out and back in "
             "afterwards."),
            ("p",
             "If a paste fails you get a notification saying why. The "
             "entry is on your clipboard either way, so Ctrl+V still "
             "works. Run  tuckbox doctor  to see what is missing."),
        ],
    ),
    (
        "Every setting in Preferences",
        [
            ("image", ("preferences.png",
                       "Preferences. Everything saves as you change it — "
                       "there is no save button and nothing to confirm.")),
            ("rows", [
                ("Key that opens the picker",
                 "The shortcut. None is set until you choose one. Click "
                 "the field, press the keys, click Apply. Combinations "
                 "are not free on every desktop — if nothing happens "
                 "when you press it, something else already owns it, so "
                 "pick another."),
                ("Start Tuckbox when I log in",
                 "Runs the background process at login, so your shortcut "
                 "works straight after a reboot without you opening "
                 "anything."),
                ("Show a tray icon while running",
                 "Puts an icon near your clock. Click it for the picker, "
                 "right-click for a menu."),
                ("Closing a window keeps Tuckbox running",
                 "On, the close button hides the window and the shortcut "
                 "keeps working. Off, closing quits the app outright and "
                 "the shortcut stops until you start it again."),
                ("Show created dates in lists",
                 "Adds the date each entry was added."),
                ("Paste automatically after choosing",
                 "Press Ctrl+V for you after copying. Off by default, "
                 "because copying always works and pasting depends on a "
                 "helper tool being set up."),
                ("Send Ctrl+Shift+V instead of Ctrl+V",
                 "Terminals use the shifted form for paste. Turn this on "
                 "if you mostly paste into a terminal."),
                ("Close the picker after choosing",
                 "On, it gets out of your way. Off, it stays open so you "
                 "can copy several things in a row."),
                ("Results shown in the picker",
                 "How many rows at most. Between 5 and 200."),
                ("Paste delay (ms)",
                 "How long to wait for focus to return to your previous "
                 "window before sending the keystroke. Raise it if an "
                 "automatic paste sometimes misses."),
                ("Run the command straight away",
                 "For terminal lookups. Off, the command waits on your "
                 "prompt to be read. On, it runs immediately."),
                ("Keep my library",
                 "A tick box next to Uninstall. Ticked, your entries are "
                 "backed up and left behind so a reinstall finds them."),
                ("Uninstall Tuckbox",
                 "Removes the app, its launcher, its icon and its "
                 "startup entry. The window stays open to tell you what "
                 "was removed, and what it could not remove."),
            ]),
        ],
    ),
    (
        "Where your things are kept",
        [
            ("p",
             "Everything is on your own machine, in a single file. "
             "Nothing is sent anywhere, and Tuckbox has no account, no "
             "sync and no network connection of any kind."),
            ("rows", [
                ("Your library",
                 "~/.local/share/tuckbox/snips.db"),
                ("Your settings",
                 "~/.config/tuckbox/settings.json"),
            ]),
            ("p",
             "To back it up, copy that first file somewhere safe. To "
             "move to another machine, copy it across."),
        ],
    ),
    (
        "When something is not working",
        [
            ("p",
             "Run  tuckbox doctor  in a terminal. It prints what is set "
             "up and what is not, in plain words, and tells you the one "
             "command to fix each thing it finds. It is the first thing "
             "to try and usually the last."),
            ("rows", [
                ("The shortcut does nothing",
                 "Something else owns that combination. Choose a "
                 "different one in Preferences."),
                ("The picker opens behind other windows",
                 "Check the picker focus line in doctor. If it says "
                 "strict, your desktop is set to never let a window come "
                 "forward, and doctor prints the command to change it."),
                ("Automatic pasting does nothing",
                 "Check the paste backend line in doctor. On GNOME and "
                 "KDE this usually means a log out and back in is still "
                 "needed."),
                ("Nothing I change takes effect",
                 "An old copy may still be running. Run  tuckbox "
                 "restart."),
                ("tuckbox ?key does nothing",
                 "The line in your shell startup file is only read by "
                 "new shells. Open a new terminal."),
            ]),
        ],
    ),
]
