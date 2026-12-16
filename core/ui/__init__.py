"""Interactive mode: Flexie reads the controls of the window in front and acts on them by number.

* uia.py    Windows UI Automation (through comtypes): a numbered table of the foreground window's controls, and
            press / type / focus / toggle / expand / scroll on a control, re-checked right before acting.
* risk.py   which presses must be confirmed (send, delete, pay, sign in ...), adapted from Freefall (MIT).
* watch.py  your own mouse or keyboard pauses Flexie; Esc twice stops it (listen-only low-level hooks).
* mode.py   switching the mode on and off, and the agent tools it adds.

Idea and parts of the rules adapted from Freefall (https://github.com/walidboulanouar/freefall, MIT licence,
Copyright (c) 2026 Freefall contributors).
"""
