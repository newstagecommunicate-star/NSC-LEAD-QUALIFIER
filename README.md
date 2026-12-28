# NSC Lead Qualifier 0.3.0

New Stage Communicate — local lead qualification, not a full SEO agency suite. Black/lime Polish UI, English sales notes. Repository contains source and synthetic test data only. Never commit your prospect list, screenshots, credentials or local project database.

## Portable Windows

Download the Windows x64 ZIP or EXE from Releases. No Python installation required for EXE. Edge or Chrome must already be installed. For automated visual reviews install official Ollama and pull the local vision model:

```powershell
ollama pull qwen3-vl:4b-instruct
```

Model download ~3.3 GB, computer needs sufficient memory, processing depends on hardware. Start Ollama locally; disable cloud features, use a local image-capable model. The app sends screenshots to loopback Ollama at 127.0.0.1:11434 and never to an OpenAI API. No AI subscription needed. Manual screenshot review works without Ollama.

Source option: Python 3.12, `python -m pip install -r requirements.txt`, `python app.py`. The browser UI is on loopback port 8765. Use `--port 8766` if busy and `--data-dir path` for an alternative local project.

## Workflow

1. Select one market (e.g. USA), import LeadFinder Pro CSV or XLSX. UTF-8/BOM/CSV delimiters, first worksheet of XLSX, up to 12 MB and 10,000 distinct domains. Aliases Website/URL/WWW/Domain and usual business/name/phone/category/city/state fields. Duplicates of the same normalized domain are skipped, retaining the first contact; export original source separately for multiple branches.
2. Visual stage: start with 50. Capture desktop and mobile viewport using installed Chromium-based browser, local temporary contexts and public URL validation. Automatic model evaluates design, mobile layout, visual readability, clear contact/actions. Threshold default 60; below = candidate, at/above = rejected. Non-reviewable/error pages go to manual review, not rejection. Local model failure after a successful screenshot stops the run to avoid wasting resources. Inspect screenshots and correct ratings. First-screen views and available screenshot model are subjective, so calibrate on pilot. Rendered homepage diagnostics include title, headings, viewport, alt, contact and overflow; these are not a Lighthouse report or a Google score.
3. SEO stage: only pending candidates. DataForSEO Labs Google Bulk Traffic Estimation up to 1000 domains per task; country and language set by chosen project. Base quoted estimate = $0.012/task + $0.00012/domain (Dec 2026); actual price from provider, changeable. Default budget 0, explicit consent, login+API password required. Enter max domains and budget, with no retries or auto-recharge; each call is checked against remaining estimated budget. If actual cost exceeds estimate the next batch is blocked. This application cannot enforce a provider-side billing maximum; disable auto-top-up in provider account. A failed response may still have cost; flagged unknown, inspect billing before resetting. Saved actual cost and uncertainty indicator.
4. Broad organic traffic estimate and known keyword count are based on provider data, not actual traffic or local market rank. Protect if keyword count >=10, ETV >=25, or local-pack count >=3 (initial heuristic; not a business guarantee). Small nonzero = weak signal; zero = not observed; missing = unknown. No result is NOT proof of no ranking. Use optional single Serper query per lead (explicit consent, own key) or manual checks with service + city. Brand-only rank does not prove non-branded visibility. No direct Google scraping. Do not use AI to invent rankings.
5. For qualified prospects, new site on existing domain is preferred even for weak/unobserved signals; protect valuable content and URLs when visible. Do not switch domains without client authorization and migration assessment. Check Search Console after customer grants access. Export candidate-only or full CSV with phone, email, scores, SEO signal, recommendation, and example English sales note starting at $94.99. No automatic outreach.

## Local privacy and persistence

One current project saved to `~/.nsc-lead-qualifier/project.sqlite` with screenshots stored in the adjacent directory. API secrets are only in request/worker memory and not in SQLite, CSV, or GitHub. Importing a new project requires confirming replacement: export previous data first. Close the local console to stop. On interrupted request check provider billing before resuming. Fixed local Ollama address; no user-provided remote model URL. Renderer blocks obvious private/reserved DNS and non-http(s) network requests, service workers and WebSockets; an ordinary browser visit is not a high-security sandbox, so do not process untrusted high-risk sites from a sensitive host/network. No interactions with CAPTCHAs or protected sites. Local desktop only.

## Tests and build

`python -m unittest -v` mocks vendor responses; no real API/AI billing. `python smoke_ui.py` runs browser integration on actual Edge/Chrome with synthetic data. GitHub workflow builds with PyInstaller on Windows, checks actual EXE health and import/grade/export, publishes release with SHA256. Unsigned portable executable; verify file checksum and use only the official repository. 
