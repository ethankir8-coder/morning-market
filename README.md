# Morning Market Brief — automated daily PDF + email

Generates an analyst-grade 2–3 page market brief every weekday at **06:00 SAST**
and emails it (PDF attached) to your recipients. Runs on GitHub Actions — free,
no server, runs whether or not your laptop is on.

## How it works

`morning_brief.py`:
1. Calls the **Claude API** with the **web search** tool to gather overnight
   global + JSE data, today's calendar, and any material SENS — returned as strict JSON.
2. Renders a 2–3 page A4 PDF with **ReportLab** (navy header bar, dense tables, Helvetica).
3. Deletes the previous `Morning_Market_Brief_*.pdf` and saves today's dated file.
4. Emails it to all recipients via **Gmail SMTP**.

Sector Spotlight rotates automatically: Mon=Financials, Tue=Resources,
Wed=Industrials, Thu=Consumer, Fri=Tech/Global.

## Repo layout

```
morning_brief.py
requirements.txt
.github/workflows/morning_brief.yml   <-- move morning_brief.yml here
```

> Put the workflow at `.github/workflows/morning_brief.yml`. The file is delivered
> flat as `morning_brief.yml`; create the folders and move it there.

## One-time setup (≈5 min)

1. **Create a private GitHub repo** and add the three files above.

2. **Get a Claude API key** at https://console.anthropic.com → API Keys.

3. **Create a Gmail App Password** (required — your normal password won't work):
   - Enable 2-Step Verification on the sending Gmail account.
   - Google Account → Security → App passwords → generate one for "Mail".
   - Copy the 16-character password.

4. **Add GitHub Secrets** (repo → Settings → Secrets and variables → Actions → New repository secret):

   | Secret | Value |
   |---|---|
   | `ANTHROPIC_API_KEY` | your Claude API key |
   | `SMTP_USER` | the sending Gmail address, e.g. `you@gmail.com` |
   | `SMTP_PASSWORD` | the 16-char Gmail app password |

   Optional (set as secrets or as `env:` in the workflow):
   `MAIL_TO` (comma-separated recipients), `MAIL_FROM`, `CLAUDE_MODEL`,
   `SMTP_HOST`, `SMTP_PORT`.

   Default recipients are `ethankirstein@gmail.com, jacmil@tiscali.co.za`.

5. **Test it now:** repo → Actions → "Morning Market Brief" → **Run workflow**.
   Check the run logs and your inbox. Each run also uploads the PDF as a build
   artifact so you can download it from the Actions tab.

## Schedule

`cron: "50 3 * * 1-5"` = 03:50 UTC = **05:50 SAST**, Mon–Fri — triggered ~10 min
early so the ~1-minute generate-and-send lands by **06:00** even if GitHub's
scheduler lags. SA has no daylight saving, so this stays put all year. To send
exactly at 06:00 instead, use `"0 4 * * 1-5"`.

## Run locally (optional)

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...  SMTP_USER=you@gmail.com  SMTP_PASSWORD=...
python morning_brief.py
```

## Customising

- **Recipients:** set `MAIL_TO` (comma-separated).
- **Content/structure:** edit the `SCHEMA_HINT` and `system` prompt in `morning_brief.py`.
- **Design:** edit the ReportLab styles / `build_pdf()` in `morning_brief.py`.
- **Model:** set `CLAUDE_MODEL` (e.g. `claude-opus-4-8` for richer editorial,
  `claude-sonnet-4-6` for the speed/cost balance — the default).

## Notes / honesty

The prompt instructs Claude to mark any unverifiable datum as `n/a` and never
fabricate. Educational only — not financial advice.
