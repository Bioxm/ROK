# Midnight Alpha 8.4.1

Offline Universal Client Interface candidate (UCI-841-SPEC-01).
Derived from accepted R2.1 commit d4e82918a6880af08b7b2e44fe2280438f449c89.
Saved PNG, JPEG and WebP frames up to 16,000,000 pixels are decoded once.
Replay uses a serial reader, immutable RGB data and a monotonic deadline.
Timeouts and cancellation discard late results. Synchronous decoding or OCR
can finish its current call before stopping. Native PC and LDPlayer descriptors
only report unavailability. No new dependencies or settings schema changes.
The existing R2 data directory is shared. Use a disposable Windows profile
for destructive permission tests. The optional local OCR manifest is private.

 The application works with saved
screenshots and simulated workflow events. No game window or native input is used.

R2.1 corrects unsaved workflow closing, settings write warnings and offline
balance recognition. The reader handles captures with or without a Windows
title bar and rejects readings without agreement across image treatments.
Keep the game closed during testing. The reader supports the tested HUD layout
and rejects unreadable captures.

To verify authentic screenshots locally, set ROK_OCR_FIXTURES to the path of
a UTF-8 JSON file containing an array of objects with a "file" path and a
"values" array of four integer balances in Food, Wood, Stone, Gold order.
Paths may be absolute or relative to the manifest. Run run_checks.py with
the installed Python environment. Screenshots and manifests containing private
data are kept outside this distribution.

Use Windows and Python 3.14. Run Install.bat to create or repair the isolated
environment, then Launch.bat. Rerun Install.bat after a failed dependency
installation. The installer checks Python package dependencies and imports.
English Tesseract is needed for screenshot replay. Optional TESSERACT_PATH can
identify its executable.

Use Workflow name and Save As to keep independent copies. Open saved workflow
switches profiles. Check workflow saves before running and asks before replacing
changed profiles. Cancelling that prompt also cancels the check. External imports
stay untouched. Each local profile stores its own global allocation in a version
3 JSON file under profiles. The last saved or selected profile reopens at launch.

Import the original %LOCALAPPDATA%/RoKGathering/Restoration840R1/workflow.json
to include its settings.ini global slots if present. Copies without those slots
need manual confirmation of the allocation. R2 keeps the four numeric Integrity
limits across launches and starts the simulated event at Normal. Rejected checks
clear the previous task log. R2 uses its own settings and history directory.

Workflow imports existing version 1-3 task profiles into the editor. An empty
task allocation inherits the Global allocation shown in the editor. Verify
those slots before saving an older profile. Import does not edit the source
file. The default inherited allocation is one Food L7 march. R2 profiles,
settings and history are stored separately under RoKGathering/Restoration840R2
in LOCALAPPDATA. History retains 50 entries and can be disabled.

Integrity exposes simulated capacity, session duration, attempt limits and
fault scenarios. Acknowledge a held result before starting a fresh check.
Stop and Esc cancel the current rehearsal. The dashboard samples Windows CPU,
system RAM, app working set and the drive that holds the application.

Run python run_checks.py with Python 3.14 and installed requirements.
Generated OCR tests run without private files. To include the original UCI-T08
case, set ROK_CONNECTION_FIXTURE to the full path of the unmodified network
unstable PNG before running checks. ROK_OCR_FIXTURES selects the optional
balance fixture manifest. No gameplay images ship.
