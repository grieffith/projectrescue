# Testing

## Local results

Tested on 2026-12-30 with Python 3.12.16 on Linux. The filesystem tests used temporary directories, synthetic project files, and targeted error injection; no real creative project files were modified.

| Result | Count |
|---|---:|
| Passed | 23 |
| Failed | 0 |
| Skipped | 1 |
| Total | 24 |

The skipped test creates a Tk window and exercises table filters. Tkinter imported successfully, but the test environment had no graphical display. The Windows launcher and actual editor compatibility were not tested locally.

Coverage includes extension recognition, backup labels, ordering, Unicode paths, recursive scan limits, cancellation, missing locations, symlink exclusion, duplicate content, changed sources, empty files, full-disk simulation, non-overwriting copies, mixed batch results, a simulated disk without hard-link support and periodic snapshots.

## Repeat the suite

```sh
python -m unittest discover -s tests -v
```

The included GitHub Actions workflow runs the same tests on Windows and Linux using Python 3.10 and 3.12 after a push or pull request. GUI testing depends on an available display; the automated smoke test does not replace manual visual inspection.

## Windows release checklist

Use disposable test projects on a local drive:

- [ ] Launch the BAT file from a path containing spaces.
- [ ] Add a directory containing recognized projects and an autosave folder.
- [ ] Check search, filters, column sorting, multi-select and horizontal scrolling.
- [ ] Rescue a copy to a separate folder; compare its SHA-256 digest with the original.
- [ ] Open the recovered copy in the corresponding editor and confirm linked assets.
- [ ] Start a 1-minute backup session, save a change, and verify a new snapshot.
- [ ] Confirm an unchanged file creates no new snapshot.
- [ ] Cancel a scan/copy and stop a periodic session. Confirm the original remains available.

Test results apply to the tested scenarios; they do not prove that the software has no bugs.
