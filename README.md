# Midnight Alpha 8.4.0-R2

Independent restoration for Release Audit. The application works with saved
screenshots and simulated workflow events. No game window or native input is used.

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
The OCR regression generates its own image. No gameplay images ship.
