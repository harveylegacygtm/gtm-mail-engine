# gtm-mail-engine

Turn a list of businesses into verified direct-mail pieces — with the right
decision maker, a validated address, and personalization that actually renders.

Built to be driven by [Claude Code](https://claude.com/claude-code), but it is
plain Python and runs on its own.

```
python run.py check     # validate your campaign, touch nothing
python run.py build     # produce the list
python run.py verify    # re-check a list you already built
python run.py ledger    # record a run so the next one doesn't repeat it
```

---

## What problem this solves

Mail lists fail in ways that don't look like failures. The address passes a
glance but the ZIP belongs to another state. The merge field is empty so the
postcard reads "congrats on ." A regex ate the first letter of the city and
you mailed "aymart, PA". The same person gets two pieces because they're
listed at two sister brands.

None of these announce themselves. All of them print.

This engine encodes **18 specific defect classes**, each one observed producing
plausible-looking wrong output on a real list, each frozen as a test. Run
`pytest` and you can see exactly what it protects you from.

---

## Install

```bash
git clone https://github.com/harveylegacygtm/gtm-mail-engine.git
cd gtm-mail-engine
pip install -r requirements.txt
pytest -q          # 92 tests, ~1 second — confirms your install is sound
```

Python 3.10+.

---

## Quick start

### 1. Put your list somewhere

Export from Apollo, ZoomInfo, Clay, your CRM — anything. Drop it in `inbox/`.
Headers don't matter; the engine maps them for you.

```bash
cp ~/Downloads/apollo-export.csv inbox/
```

### 2. Describe the campaign

Copy the example and edit it, or just ask Claude:

```bash
cp campaign.example.yaml campaign.yaml
```

> **Claude, set up a campaign for me.** It'll ask you the six questions and
> write `campaign.yaml` from your answers.

### 3. Check before you build

```bash
python run.py check
```

Catches every config problem before a single row is processed or an API credit
is spent — a variable with no fallback, copy referencing a token nothing
defines, a source file that isn't there.

### 4. Build

```bash
python run.py build
```

Writes to `out/`:

| File | What's in it |
|---|---|
| `mail_list.csv` | **Your mail run.** Merge-ready. |
| `held.csv` | Rows with a fixable problem, and what it is |
| `excluded.csv` | Rows that didn't match the ICP or geography, with reasons |
| `suppressed.csv` | Rows caught by your do-not-mail list, and which rule caught them |
| `run_report.md` | The honest summary — real counts, coverage, what needs a human |

### 5. After you mail

```bash
python run.py ledger
```

Records the recipients so the next campaign doesn't mail them again.

---

## The six questions

The engine asks these at startup. They're the ones that change the output.

**1. Who are you trying to reach?**
Describe them by *who they sell to*, not just their industry. "Manufacturers"
is too loose. "Manufacturers whose customers are local contractors" is a filter.

**2. Who signs off on buying what you sell?**
Name the role. This drives the entire contact-ranking ladder, and it's the
single most common thing people leave out. Sell lead generation and you want a
sales leader; sell recruiting software and you want HR.

**3. Where's the data coming from?**
Manual file, API, or CLI — see below.

**4. Do you have a do-not-mail list?**
Customers, opt-outs, competitors, live pipeline. Asked every run, never assumed
empty.

**5. How many pieces, and is that a ceiling or a target?**
If the data supports fewer than you asked for, the engine tells you. It does
not pad the list.

**6. Your copy, and what to personalize on.**

---

## Where your data comes from

Three modes. All three feed the identical pipeline.

### Manual — the default

You export the list yourself. Works on every plan tier, needs no credentials.

```yaml
source:
  mode: manual
  file: ./inbox/apollo-export.csv
```

### API

```yaml
source:
  mode: api
  provider: apollo            # apollo | google_places
  auth: env:APOLLO_API_KEY    # read from the environment, never stored here
  filters:
    person_titles: [VP of Sales, Owner]
    organization_num_employees_ranges: ["10,200"]
    person_locations: [Texas]
```

Apollo's search API needs a paid plan. If yours doesn't include it, export a
CSV and use manual mode — the result is the same.

`google_places` is strong for **local** businesses with a storefront
(contractors, clinics, dealers) and returns addresses Google already validates.
It returns businesses, not named people.

### CLI

Shell out to a tool you already use. It must write a CSV to `{out}`.

```yaml
source:
  mode: cli
  command: "clay export --table hvac-tx --format csv --out {out}"
```

---

## Column mapping

Every export names things differently. The engine detects by alias and prints
what it found on every run:

```
  field          <- source column
  -------------------------------------------
  name           <- Full Name
  title          <- Job Title
  company        <- Account Name
  street         <- Mailing Address
  zip            <- Postal Code
```

If it gets one wrong, override it:

```yaml
columns:
  title: "Custom2"
  zip: "Postal Code"
```

A **required** field that can't be mapped stops the run, rather than silently
producing an empty column.

---

## Personalization that can't leave holes

Two rules, both specific to physical mail.

**Every optional variable needs a fallback.** An unresolved variable prints an
empty gap on a piece you already paid for. So:

- `required: true`, unresolved → the row is **held**, never mailed with a hole
- `required: false`, unresolved → the **fallback** is substituted
- optional with no fallback → **config error**, before any work happens

```yaml
variables:
  - name: first_name
    method: derived
    required: true

  - name: recent_growth
    question: "Any expansion, hire or award in the last 90 days?"
    method: web_search
    fallback: "your growth this year"
    required: false
```

**Your copy is rendered against every row before anything ships.** The check
fails on unfilled tokens, empty slots, doubled words (`"in in New York"`),
over-length lines, and any variable whose fallback fires on most rows — because
that isn't personalization.

### Research variables

`web_search` and `llm` methods can't be resolved by plain Python. The engine
writes the questions to `out/needs_research.csv`, and you ask Claude:

> **Claude, answer the questions in out/needs_research.csv and save the
> results to out/research_answers.csv.**

Then run `build` again. Answers are cached by company, so a re-run never
repeats research you've already done.

---

## Do-not-mail

```yaml
suppression:
  files: [./suppress/customers.csv]     # any headers; auto-mapped
  domains: [acme.com]                   # blocks everyone at that company
  companies: ["Acme Manufacturing"]     # when you have no domain
  emails: [someone@example.com]
  use_ledger: true                      # skip anyone mailed on a past run
  cooldown_days: 180                    # ...unless it was longer ago than this
```

Matching runs on email, domain, normalized company name (Inc/LLC/punctuation
stripped) and street+ZIP. **Suppression happens before enrichment**, so you
never spend a search or an API credit on someone you were always dropping.

Every suppressed row records the rule that caught it. Fuzzy company matching
will occasionally over-match — that has to be visible, not silent.

---

## What it guarantees, and what it doesn't

| | |
|---|---|
| **Deterministic** | dedup, address mechanics, ZIP↔state, name cleaning, count reconciliation, merge rendering. Same input, same output. |
| **High confidence** | ICP grading and contact ranking. Rule-driven, evidence on every row, overridable. Imperfect on genuinely ambiguous titles. |
| **Source-dependent** | sourcing, and any researched variable. As good as your provider. Coverage reported honestly, never padded. |
| **Out of scope** | CASS/NCOA, and anything auth-walled. Formatted for a paid service to finish; never faked. |

**These checks confirm internal consistency, not deliverability.** A ZIP that
agrees with its state and a street with a house number is *well-formed* — only
CASS can confirm the delivery point exists. Most mail houses run CASS as part
of the job; ask yours before paying separately.

**Spot-check 20 rows before every print run.** A list can pass every automated
check and still be wrong in ways only a person notices.

---

## What the tests protect you from

`pytest -q` runs 92 tests. The interesting ones:

| Test | The defect |
|---|---|
| `Waymart` stays `Waymart` | a directional regex eating the city's first letter |
| `Gardena, California 90248` parses | spelled-out state names not case-folded |
| ZIP 20155 → VA | a wrong prefix table rejecting valid addresses |
| `06405` keeps its zero | ZIP parsed as a number → `6405.0` |
| `Atlanta, CA 30301` is rejected | real city, real state, real ZIP, wrong combination |
| `Vice President` ≠ `President` | substring match tying CEOs with VPs of Sales |
| the winning row stays intact | column-wise aggregation stapling one person's name to another's details |
| PO Box in street excludes, in suite strips | an over-broad rule dropping good addresses |
| vanity profile slugs survive | `/in/fluentfinancial` is legitimately that person |
| `in in` fails the render check | a template bug replicated across every row |
| counts reconcile | input = shipped + held + excluded + suppressed |

---

## Layout

```
campaign.yaml          the only file you edit per campaign
inbox/                 your source exports        (gitignored)
suppress/              your do-not-mail lists     (gitignored)
out/                   results                    (gitignored)
ledger/mailed.csv      everyone mailed so far     (gitignored)

engine/
  config.py            load + validate, fail early
  columns.py           header auto-mapping
  addresses.py         the validation ruleset
  zipcity.py           ZIP -> official USPS city
  names.py             printable names from messy source fields
  titles.py            decision-maker ranking
  icp.py               A/B/C grading with evidence
  suppression.py       do-not-mail + ledger
  variables.py         personalization, with fallbacks
  render.py            merge check
  verify.py            the final check suite
  pipeline.py          the run
  sources/             csv_import, apollo, google_places, cli_export
```

Your data never enters the repo — `inbox/`, `suppress/`, `out/`, `ledger/` and
`campaign.yaml` are all gitignored.

---

## License

MIT.
