# AgentBlackBox Studio

Studio is a local workstation for inspecting traces and reliability artifacts. It uses the existing engine to generate the synthetic checkout investigation. The browser reads user-selected files directly, and Studio starts no HTTP server.

## Launch

Install the GitHub prerelease wheel in a fresh environment on Windows PowerShell with Python 3.10 or later:

```powershell
py -3 -m venv .venv
Invoke-WebRequest "https://github.com/thinkinginbinary-cmd/AgentBlackBox/releases/download/v0.6.0rc1/agentblackbox-0.6.0rc1-py3-none-any.whl" -OutFile agentblackbox-0.6.0rc1-py3-none-any.whl
.\.venv\Scripts\python.exe -m pip install --no-index .\agentblackbox-0.6.0rc1-py3-none-any.whl
.\.venv\Scripts\python.exe -m agentblackbox studio
```

The [release assets](https://github.com/thinkinginbinary-cmd/AgentBlackBox/releases/tag/v0.6.0rc1) include `SHA256SUMS`. Use `Get-FileHash -Algorithm SHA256 .\agentblackbox-0.6.0rc1-py3-none-any.whl` to verify the downloaded wheel before installation.

On macOS or Linux, use `python3 -m venv .venv` and `.venv/bin/python` for the install and launch commands. After installation, the console command is `agentblackbox studio`. Ordinary inspection runs offline. Use `--empty` for a blank workspace or `--no-open --output studio.html` to create a standalone page and open it manually. The destination must be unused. Without `--output`, Studio prints the location of its generated temporary HTML file.

## Investigate

1. **Trace explorer** opens AgentBlackBox JSONL traces. Select an event in the ruler or table to inspect its metadata and value shapes. Filter by name, sequence or outcome. Press `/` to focus search, and use the arrow keys while an event or marker is focused.
2. **Time machine** aligns up to three recordings by boundary sequence. Choose a source separately for each lane. The demo's injected lane shows fixture outcomes and the corrected lane shows the absence of a recording. A successful replay report certifies the regression outcome under its fixture, and supplies no event transcript. Current trace schemas contain no boundary durations.
3. **Failure microscope** shows the synthetic timeout, engine classification, both regression reports and the retained mutation. Export regression downloads the actual synthetic fixture.
4. **Regression evidence** accepts schema-1 fixture JSON and JSON reports from `agentblackbox replay`. Select the reports and a named case to compare pass state, reason and boundary counts. Reports carry the verdict and counts. The fixture panel shows the expected output shape. Use the existing CLI to redact and export an imported fixture.
5. **Benchmarks** accepts JSON from `agentblackbox benchmark`. Import multiple files to compare latency on a shared linear scale. Check the hardware, runtime and experiment fields before interpreting differences.

Drag the vertical dividers or focus a divider and use Left and Right to resize. Both side panels can collapse. Narrow windows stack the panels and hide the resize handles. Pane widths and theme reset when you reload. The moon control switches between ivory and graphite. Clear workspace drops the in-memory artifact summaries.

## Privacy and limits

Studio renders imported labels as text and discards trace payload values from its event model. Expandable details show structure only. Boundary names, filenames, report labels and environment metadata are visible, so review them before sharing screenshots. Demo HTML embeds only synthetic data. Imported files stay in the browser, and the page uses neither browser storage nor telemetry.

The page has a restrictive content security policy with hash-pinned scripts and styles, no network connections and no live tool or Python execution controls. Studio performs bounded structural inspection. An HMAC footer is recognized and shown as unverified. For authenticity, use `agentblackbox inspect TRACE --integrity-key-file KEY` with the trusted key. The browser parser is for inspection and does not replace Python's strict wire validation.

Studio accepts up to 16 artifacts, 16 MiB per file and 10,000 trace boundaries. The demo export is synthetic. For external fixtures, use the CLI's explicit redaction and export controls. The existing CLI and standalone HTML debugger remain available.

## Browser verification

The optional interaction test requires Playwright and Chromium for development only. From the repository root on Linux:

```sh
python -m pip install playwright
python -m playwright install chromium
PYTHONPATH=. python tests/browser_studio.py
```

Pass `--chromium /path/to/chromium` to use a system binary. Managed environments that block browser navigation to local files can add `--intercept` to load the same generated page via a test-only in-browser route. No application server is started.

![Studio trace explorer and failure microscope in ivory](studio-images/trace-light.png)

![Studio time machine and regression outcomes in graphite](studio-images/time-machine-dark.png)
