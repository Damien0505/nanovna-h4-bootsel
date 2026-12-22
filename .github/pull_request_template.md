## What and why

<!-- Why the change is needed. The commit log here is part of the project
     record, so the reasoning matters more than the diff. -->

## Tested

- [ ] `python bootsel/sim/test_boot.py`
- [ ] `python bootsel/tools/verify.py`
- [ ] `python bootsel/sim/diag.py check`
- [ ] `cd bootsel/loader && make` — still fits 14,336 bytes
- [ ] `python bootsel/sim/shots.py` and I looked at the PNGs (if the panel changed)

**On hardware?** Please be exact — "not tested on hardware" is a fine answer,
and claiming otherwise is the one thing this project cannot tolerate.

- [ ] Tested on hardware (say which board, and how many times)
- [ ] Emulator only

## Anything a reviewer should be suspicious of
