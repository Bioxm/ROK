# Optional independent tests for Alpha 8.4.1 RT1

ARCH-TEST-001 / TEST-INFRA-SPEC-01. No push, pull request, schedule, required
check, client, deployment or promotion. The default remains RT1
`e42958369937842c7b45b528eb553a6a12694e2d`. Preserve the RT1 archive. The workflow checks out the selected
commit separately and the runner copies only 41 verified text files,
normalizing CRLF. Never point the tests at a live installation for input.

## INF-LNX-001 correction retest

Choose **INF-LNX-001** under Pinned candidate, or append `--target INF-LNX-001`
locally with the correction source at `2eeca9ed731dd80b458afd86a0c75a60c5c50a70`.
Only the two profile file hashes differ. Expect 67 public passes and two
private skips, or 69 passes with the private images. Check the two workflow
assertions and the profile tests. The counts below apply to original RT1.

## Workspace 08

1. Open Actions → Optional RT1 offline tests → Run workflow on main.
2. Pick one OS for troubleshooting or both for comparison. Jobs use a fresh
   Python 3.14.11 venv, only binary wheels, explicit versions, pip check,
   PySide6 offscreen and a pinned English model. Windows wheels are hash
   locked. Linux wheel versions are pinned without wheel hashes.
3. Expect 65 passed and exactly two intentional private skips per public run.
   Check the candidate SHA, Tesseract version, lock and English SHA in
   summary.json. Each job requests seven days of artifact retention.
   Download before expiry and record the run URL in MASTER_TESTING_QUEUE.
   Setup failures before the runner starts may have only Actions logs.
4. Keep Windows, Linux and private results separate. A skipped check is
   not a pass. Send defects to 06 and use 07 for independent release audit.
   Physical display, installer UX and online behavior are outside this test.

## Local execution

Use the repository root containing this testing folder and a separate
extracted copy of the RT1 ZIP or its source checkout. On Windows use
`py -3.14 -I testing/run.py C:\path\to\RT1`. On Linux use
`python3.14 -I testing/run.py /path/to/RT1`. Add `--wheels PATH` for an
offline wheelhouse. Use `--output PATH` outside version control. The
default evidence directory contains one timestamped folder per run.
Local evidence is retained until the operator archives or removes it.
Check SHA256SUMS against the two reports. A nonzero exit requires review.

Install Python 3.14.11 x64 with venv and Tesseract. Hosted targets use
Ubuntu 24.04 with tesseract-ocr 5.3.4 and English data, or Windows Server
2025 with Chocolatey tesseract 5.3.4.20240503. Local Windows also accepts
the RT1 reference build 5.5.3.20260724. Set TESSERACT_PATH to the executable
and TESSDATA_PREFIX to its model directory if needed. Only the verified
eng.traineddata digest in run.py is accepted. Engine versions are logged
and must be compared separately. No automatic fallback to a different model.

## Private mode is local only

Use a user-only, non-synced folder outside both checkouts and a protected
temporary directory. Never upload screenshots, private manifests, raw logs,
credentials or account data. No repository secret is needed. On a trusted
machine append `--private PATH`. CI rejects this mode. Put five authorized
PNG files directly in PATH and provide fixtures.json with this structure:

```json
{
  "connection": {"file": "warning.png", "sha256": "<trusted SHA256>"},
  "balances": [
    {"file": "one.png", "sha256": "<trusted SHA256>", "values": [1,2,3,4]}
  ]
}
```

Use exactly four balance entries with independent expected values for food,
wood, stone and gold. The example is abbreviated. Compare each original
hash with the approved private evidence before use. Use the original RT1
connection image. The harness validates each temporary copy before testing.
Expect 67 passed and zero skips. Local-only private execution is the
supported design. Public jobs receive no fixture store or credentials.
Only sanitized test names and outcomes are included in reports.

The test command uses RT1's unittest modules. An unexpected count, import
failure, wrong input, OCR mismatch, failure or unexpected skip fails the run.
Review the stage field first. No retries. A new candidate requires explicit
review of its commit, manifest, test count and expected skips.
