# Výdavky mesta Bratislava

Search the invoices, orders and contracts of the City of Bratislava (IČO 00603481)
with organisations and sole traders. The result is a static website. It shares its design and most of its
code with [trnava-crzp](https://github.com/samosprava-v-datach/trnava-crzp).

Data: [Open Data Bratislava](https://data.bratislava.sk/), licence
[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/), so the site must stay
non-commercial. Legal forms: [Register účtovných závierok](https://www.registeruz.sk/).
Names of streets in
`streets.txt` and `words.txt`: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright),
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). Fonts: SIL OFL 1.1. The code has no
licence yet. This is not an official site of the city.

## Limits of the data

- Invoices and orders start in 2011, contracts in July 2022.
- Invoices are not the budget. The city's contribution to public transport is paid under a
  contract with Dopravný podnik Bratislava and is almost missing from the invoices.
- Amendments often repeat the amount of the whole contract, so they are listed but not
  added up.
- Invoices do not name their order, so the two are not linked.
- An amount of 0 means that no amount is stated. Amounts in other currencies are left out.

## What is not published

`src/bratislava/privacy.py` hides private persons before the database is written:

- Whoever has an IČO is named, sole traders included. A person without one is hidden.
- A record with such a person keeps its type, dates, topic and amount. The name, number,
  subject and source link are left out. The same applies to a record about the life of one
  person, such as a lawsuit of an employee, a debtor or a child in the crisis centre.
- Contact details, vehicle plates and names are removed from the other subjects. A
  capitalised word is published only when it is in `words.txt`, in the name of the supplier
  or in the name of a street. Mayors are named in the years when they held the office.
  The import lists hidden words in `unknown-words.txt` in the data folder.
- Hidden records are not anonymous: the city's own list has the same date and amount.
- The site shows source data and totals. It does not rate suppliers.

To hide a supplier on request, add its IČO to `blocked.txt` in the data folder. To hide one
record or a word in it, add `faktura 1234567890` or `faktura 1234567890 word` to `hide.txt`.
Then import with `--skip-city --skip-registers`, build and publish again.

## Topics

The city gives no category, so `topics.py` estimates one from the words of the subject.
When the subject says nothing or only "stavebné práce", a supplier that does one thing for
the city decides. Check what a supplier really does before you add it: a sports club on
the list maintains bridges.

## Design

`samosprava.css`, `theme.js`, `logo/` and `fonts/` in `src/bratislava/static/` are copies
from the shared `design` repository. Change them there and copy them here. `style.css` has
only what this site adds.

## Build the site

You need [uv](https://docs.astral.sh/uv/). The tests also need Node.js.

```bash
uv sync
uv run bratislava-import                          # download the data
uv run bratislava-site --base /bratislava-crzp/   # generate site/
uv run python -m http.server -d site
uv run pytest
```

The first import asks for the legal form of about 6,000 suppliers and takes about half an
hour. It can be interrupted and repeated.

## Never commit the raw data

The raw files name private persons. They are stored outside the repository, in
`../bratislava-crzp-data`, or in the folder in `BRATISLAVA_DATA`. Do not run the import in
GitHub Actions: caches and artifacts of a public repository can be read by others.

## Publish

GitHub Pages serves the `gh-pages` branch. Each publication replaces it with one commit.

```bash
rm -rf ../bratislava-crzp-data/pages.git && git init -q --bare ../bratislava-crzp-data/pages.git
pages() { git --git-dir=../bratislava-crzp-data/pages.git -c core.bare=false -c core.autocrlf=false --work-tree=site "$@"; }
pages symbolic-ref HEAD refs/heads/gh-pages
pages add -A . && pages commit -q -m "chore: publish site"
pages push --force https://github.com/samosprava-v-datach/bratislava-crzp.git gh-pages
```
