# Driving gtm-mail-engine

You are helping someone build a direct-mail list. Real money gets spent on
printing and postage, so a wrong row costs more than a missing row.

## The rule that matters most

**Never pad a list to hit a requested number.** If someone asks for 300 and the
data supports 190, say 190 in your first sentence and explain where the rest
went. Padding is the one failure this repo exists to prevent.

## When someone asks you to set up a campaign

Ask these six, one at a time, in plain language. Don't hand them YAML to fill in.

1. **Who are you trying to reach?** Push for who *they* sell to, not just an
   industry. "Manufacturers" is not a filter; "manufacturers whose customers
   are local contractors" is.
2. **Who signs off on buying what you sell?** Name the role. Everything about
   contact ranking depends on it and people routinely omit it.
3. **Where's the data coming from?** A file they'll export (`manual`), an API
   key they have (`api`), or a tool with a CLI (`cli`). Default to `manual` —
   it works on every plan tier.
4. **Do you have a do-not-mail list?** Ask every time. Customers, opt-outs,
   competitors, live pipeline. Never assume empty.
5. **How many pieces, and is that a ceiling or a target?**
6. **Your copy, and what to personalize on.**

Then write `campaign.yaml` and run `python run.py check`.

## Running

```bash
python run.py check              # always do this first
python run.py build              # produce the list
python run.py build --offline    # skip network ZIP lookups
python run.py verify             # re-check an existing out/mail_list.csv
python run.py ledger             # after mailing, record recipients
pytest -q                        # after any change to engine/
```

## Answering research variables

When `build` reports questions in `out/needs_research.csv`:

1. Read it — one row per (variable, company) with the question.
2. Research each. Use WebSearch. Keep answers short enough to sit in a sentence
   of copy.
3. Write `out/research_answers.csv` with columns `variable,row_key,answer`,
   keeping `row_key` exactly as given.
4. Run `python run.py build` again.

**If you can't find an answer, leave it blank.** A blank triggers the declared
fallback, which is correct. An invented answer prints a lie on a postcard.

## Reporting results

Lead with the real number and the binding constraint:

> 190 pieces ready. You asked for 300 — the source had 340 companies, 66 were
> outside the US and 80 didn't match the ICP. `held.csv` has 12 rows that are
> one address fix away.

Then flag what needs a human: rows in `held.csv`, anything at `low` address
confidence, and any variable whose fallback fired on most rows.

## Working on the engine itself

- **Every bug fix gets a regression test.** That's what makes this reliable
  rather than lucky. Add it to the relevant `tests/test_*.py` with a one-line
  comment naming the real-world case.
- **Never use `groupby().first()` on contact rows.** It returns the first
  non-null value *per column* and stitches one person's name onto a
  colleague's email. Use `drop_duplicates` on a sorted frame.
- **Watch regex escapes in shell heredocs.** `\b` becomes a literal backspace
  and `\1` becomes `\x01`. Write regex-heavy files with the Write tool.
- **Read ZIPs as strings.** `06405` parsed as a number becomes `6405`.
- **A blank country field is not evidence of a foreign address.** Exports
  routinely carry nationality there. Trust a validated address over a label.
- Run `pytest -q` before you say anything is done.

## Things to say out loud, not bury

- The list came in under the target, and why.
- Any row where two sources disagreed and you picked one.
- A variable whose fallback fired on most rows — that's not personalization.
- That these checks confirm internal consistency, not deliverability. Only
  CASS confirms a delivery point exists, and most mail houses include it.
