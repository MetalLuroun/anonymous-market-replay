# Anonymous market replay

Original Python research prototype: build a reproducible panel of historical adjusted closing prices and sample anonymous stocks in a common historical trading window. The replay exposes normalized prices only through the current day, with a reveal function after completion. It does not implement any commercial game and contains no game data, images, recordings or assets.

Python 3.9+, standard library only. Use `python3 -B replay.py --help` for options. The optional `build_history.py` script expects pinned source datasets and creates local `data/` outputs. No market data is included; verify source permissions before downloading, using or sharing any datasets. Source references are in the build script; the original MIT notice accompanies any output generated from the index-history source. Input history and provenance can alternatively be supplied locally using the expected schema. Run `python3 -B -m unittest test_replay.py` for a synthetic offline smoke test.

This is a research tool, not investment advice. Anonymity is limited to replay snapshots: someone with access to the source panel, process memory or seed might identify a stock. No network authorization or anti-cheating security is implemented.
