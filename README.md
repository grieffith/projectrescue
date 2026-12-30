<p align="center">
  <img src="assets/banner.png" alt="ProjectRescue — local creative project recovery" width="100%">
</p>

[![Release](https://img.shields.io/badge/release-v1.0.0-e2ad74?style=flat-square)](CHANGELOG.md)
[![Python](https://img.shields.io/badge/python-3.10%2B-30363d?style=flat-square)](https://www.python.org/downloads/)
[![Platform](https://img.shields.io/badge/platform-Windows-30363d?style=flat-square)](TESTING.md)
[![License](https://img.shields.io/badge/license-MIT-30363d?style=flat-square)](LICENSE)

A local desktop tool for finding saved creative project versions and making verified copies before opening them. Useful when an editor crashes, a project gets overwritten, or an older version is buried in an autosave folder.

ProjectRescue reads files from folders you choose. It does not modify or delete your project files, send them over the internet, or require administrator access.

> [!IMPORTANT]
> ProjectRescue finds **existing files**. It cannot undelete files, recover unsaved memory, repair corrupted projects, or guarantee that a recovered project opens. Stop writing to a drive if the only copy has been deleted and consult a dedicated recovery tool.

## Supported project files

| Application | Extensions | What to look for |
| :--- | :--- | :--- |
| After Effects | `.aep`, `.aepx` | Project files and local Auto-Save folders |
| Premiere Pro | `.prproj` | Project files and local Auto-Save folders |
| Blender | `.blend`, `.blend1`, `.blend2`, etc. | Save versions, temporary autosaves and last-session files |
| Photoshop | `.psd`, `.psb` | Saved documents and matching files in recovery folders |
| FL Studio | `.flp` | Project files and local backup folders |

File types are identified by extension and backup labels by filenames or folder names. A file marked **Found** is a non-empty candidate, not a validated document.

## Installation

**Requirements:** Windows 10/11, Python 3.10 or newer with Tkinter (included in a standard Python installation for Windows), and enough free space for your backups. No pip packages are needed.

1. Install Python from [python.org](https://www.python.org/downloads/windows/). Include the Python launcher and Tcl/Tk.
2. Download this repository as a ZIP using **Code → Download ZIP**, then extract it.
3. Double-click `Launch-ProjectRescue.bat`.

Alternatively, open a terminal in the extracted folder:

```bat
py -3 projectrescue.py
```

If your installation does not include the Python launcher, run `python projectrescue.py` instead.

## Find and rescue a project

1. Click **Add folder** and select the folder where you normally keep your projects.
2. If needed, click **Add recovery locations** to review existing suggested folders. For custom autosave locations, add the directory manually.
3. Click **Scan folders**. The newest modified files are listed first. Use the search field and application/type filters to narrow the results.
4. Select one or more versions using Ctrl or Shift. Check their dates and full paths.
5. Click **Rescue selected** and choose an existing folder outside your scan locations, preferably on a separate drive.
6. Check **Activity** for the output path. Open the copy in its original application and confirm it contains the work you need. Use **Save As** if the editor might otherwise overwrite another file.

Each recovered file is stored under its original filename in a new directory:

```text
Recovered/
  PR-20261230-143500-x8c3q2/
    Final Animation.blend1
  PR-20261230-143502-a9b1k0/
    Final Animation.blend1
```

The example folder suffixes are illustrative. For a Blender save version, work from the recovered copy and rename its extension to `.blend` if needed before opening it. Never rename your only original backup.

### Finding autosaves

- After Effects and Premiere: add the project directory or the custom autosave location set in the application.
- Blender: add the project directory and the temporary directory configured in Blender. Older Blender versions may use different autosave filenames.
- FL Studio: add the `Backup` or `Backups` folder in the Image-Line user-data directory, including a custom user-data directory if configured.
- Photoshop: try the recovery location for your version, or a folder that contains matching PSD/PSB files. Recovery artifacts in other formats are not listed.

**Add recovery locations** offers existing system temporary and common FL Studio/Photoshop locations when accessible. It does not search an entire disk automatically or guarantee that it finds every custom location.

Application-specific recovery instructions:
[After Effects](https://helpx.adobe.com/after-effects/desktop/work-with-projects/after-effects-projects/auto-save-and-crash-recovery.html) ·
[Premiere](https://helpx.adobe.com/premiere/desktop/get-started/preferences-and-settings/auto-save-preferences.html) ·
[Blender](https://docs.blender.org/manual/en/latest/troubleshooting/recover.html) ·
[FL Studio](https://support.image-line.com/action/knowledgebase?ans=647)

## Duplicate check

Click **Check duplicates** to compare non-empty files of the same size using SHA-256. Files with the same digest receive the same match number. Matching names alone are not used as evidence.

The tool never deletes duplicates. If a file changes after the scan, it is skipped during the duplicate check and reported in Activity.

## Periodic backup

Select the project files you want to watch, choose an interval (1–60 minutes), then click **Start for selected files**. Choose a separate destination folder.

The first run makes a copy. Later runs compare the file's saved bytes against its last successful snapshot. If the content is unchanged, no additional copy is created. Each changed version gets a new directory.

- The session runs only while ProjectRescue is open; it is not a background service.
- The interval starts after the previous backup finishes. Busy operations defer the next backup.
- The watch list and last hashes are kept in memory. Starting a new session makes an initial copy again.
- It watches the selected file paths, not newly created projects or an entire project directory.
- Backups are retained until you manage them yourself. Check available disk space.

Click **Stop backup session** to stop future snapshots. An in-progress scheduled backup will be asked to cancel.

## What happens during a copy

ProjectRescue checks the source before and after reading it, writes the bytes to a new directory, and compares the copy's SHA-256 digest to the data read from the source. If the file appears to change while it is being read, the operation reports an error instead of presenting an unverified copy. Interrupted operations attempt to remove their own incomplete output files.

A verified copy has matching bytes. It is not a guarantee of document integrity or of a complete project. Linked footage, fonts, plugins, samples and other external assets must be preserved separately. For the safest result, save your work and wait for the editor to finish writing before copying.

The scanner skips symbolic links and reparse points, common cache directories, and known backup destinations added during the current session. A scan stops after 250,000 directory entries or 10,000 matching files; scan smaller folders if you hit a limit. The status line and Activity report skipped or inaccessible locations when errors occur.

## Development

```text
projectrescue.py            Desktop interface and task coordination
rescue_core.py              File discovery, hashing, verified backup copies
Launch-ProjectRescue.bat    Windows launcher
tests/                      Regression tests
.github/workflows/tests.yml Windows and Linux CI
```

Run the test suite:

```sh
python -m unittest discover -s tests -v
```

See [TESTING.md](TESTING.md) for test results and limitations. The Windows workflow is included, not claimed to have run before this repository is uploaded.

## Contributing

If you encounter a problem, include your Windows/Python version, the file type, the action taken, and the relevant Activity message. Remove personal paths or filenames from any logs before posting them publicly. Please do not upload your private project files.

## License

[MIT](LICENSE). This project is independent and is not affiliated with Adobe, Blender, or Image-Line.
