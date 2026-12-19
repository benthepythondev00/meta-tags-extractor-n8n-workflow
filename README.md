# Meta Tags Extractor SEO Watch: n8n Workflow and GitHub Action

An importable **n8n workflow** and composite **GitHub Action** for the [Meta Tags Extractor - SEO & Open Graph Data](https://apify.com/benthepythondev/meta-tags-extractor) Apify Actor. On a schedule it reads your URL list, returns each page's title, meta description, robots directive, canonical URL, Open Graph, Twitter Card and hreflang tags, flags missing or out-of-range metadata, compares the page with the previous snapshot, sends a digest to Slack and appends rows to Google Sheets. It needs one Apify API token and no LLM key, login or database.

## What is in this repository

- `workflows/meta-tags-watch.json`: importable n8n workflow with sticky notes, a Set node for the watch settings, an HTTP Request to the Actor run-sync endpoint, a Code node with a per-URL snapshot in n8n workflow static data, a Slack digest node and a Google Sheets append branch.
- `action.yml` and `scripts/run_meta_tags_watch.py`: composite GitHub Action and standard-library Python CLI that run the same Actor, apply the same SEO checks and snapshot diff, and write a JSON array of changed rows plus a plain-text digest.
- `examples/raw-run.json` and `examples/input-real-run.json`: the three raw rows returned by the live Actor on 19 December 2026 for `https://apify.com`, `https://example.com` and `https://www.python.org`, and the input used.
- `examples/real-run.json` and `examples/digest.txt`: the normalized rows, local SEO issues and digest built from that live run.
- `data/actor.json`: snapshot of the public Apify Store metadata, active pricing events and input schema, checked by `scripts/generate_snapshot.py --check`.
- `tests/`: offline tests for the workflow JSON, the Code node logic, the runner CLI, the mock Apify endpoint, the real-run fixtures and the published bundle.
- `docs/listing-research.md` and `docs/launch-plan.md`: listing research and launch notes.

## Quick start in n8n

1. Create an n8n **HTTP Request** credential of type **Header Auth**. Set the header name to `Authorization` and the value to `Bearer YOUR_APIFY_TOKEN` (the full header is `Authorization: Bearer YOUR_APIFY_TOKEN`). Never paste a token into the workflow JSON.
2. In n8n, create a new workflow, choose **Import from File** and select `workflows/meta-tags-watch.json`.
3. Open **Set watch settings** and edit the values. The defaults audit `https://apify.com`, `https://example.com` and `https://www.python.org`, cap the run at 25 URLs, include only new or changed pages and leave a Slack webhook placeholder.
4. Select your Header Auth credential on **Run Meta Tags Extractor**.
5. Replace the Slack webhook URL in **Set watch settings** and the Google Sheet ID on **Append to Google Sheets**. Create a tab named `SEO Metadata Watch`, or change the tab name on the node. Disable either destination if you only need one.
6. Click **Execute workflow** once to seed the snapshot, then activate **Daily schedule**.

If the Actor returns no rows, or every page matches the stored snapshot, the Code node returns no items and the Slack and Sheets nodes are skipped.

## Watch settings

| Setting | Default | What it does |
|---|---|---|
| `urls` | `https://apify.com, https://example.com, https://www.python.org` | Page URLs to audit, separated by commas or newlines. Bare domains get `https://` added and duplicates are dropped. |
| `maxUrls` | `25` | Maximum number of URLs sent to the Actor, 1 to 200. The Actor has no result cap input, so this local cap controls run cost. |
| `includeUnchanged` | `false` | Set to `true` to include every audited page in the digest and Sheets rows on each run instead of only new or changed pages. |
| `slackWebhookUrl` | placeholder | Slack incoming webhook used by **Send Slack digest**. |

The HTTP Request node sends `{"urls": [...]}` to `https://api.apify.com/v2/acts/benthepythondev~meta-tags-extractor/run-sync-get-dataset-items`. The Actor input schema has one property, `urls`, an array of page URLs with default `["https://apify.com"]`. The workflow deduplicates and caps the list before the call, so dropped URLs are never billed.

## Output fields

Each audited page becomes one row. Examples come from the live run on 19 December 2026 in `examples/real-run.json`.

| Field | Example |
|---|---|
| `url` | `https://apify.com` |
| `input_url` | `https://apify.com` |
| `final_url` | `https://apify.com` |
| `domain` | `apify.com` |
| `status_code` | `200` |
| `title` | `Apify: Marketplace of ready-to-run tools for AI` |
| `title_length` | `47` |
| `description` | `Thousands of tools to automate your business. Get real-time web data, track competitors, generate leads, and integrate your apps and AI agents.` |
| `description_length` | `143` |
| `robots` | `index,follow` |
| `noindex` | `false` |
| `canonical_url` | `https://apify.com` |
| `canonical_matches_url` | `true` |
| `og_title` | `Apify: Marketplace of ready-to-run tools for AI` |
| `og_description` | Open Graph description when present |
| `og_image` | `https://apify.com/og-image?title=Thousands+of+tools%0Afor+your+AI` |
| `og_type` | `website` when present |
| `og_url` | Open Graph canonical URL when present |
| `og_site_name` | `Apify` when present |
| `twitter_card` | `summary_large_image` |
| `twitter_title` | Twitter Card title when present |
| `twitter_description` | Twitter Card description when present |
| `twitter_image` | Twitter Card image when present |
| `alternates_count` | `1` |
| `hreflang_count` | `0` for apify.com; count of alternates with an `hreflang` value |
| `alternates_text` | `https://apify.com/llms.txt`; entries with hreflang use `en: https://example.com/en` form |
| `meta_tag_count` | `27` |
| `issues` | `[]` for apify.com, a list of issue codes otherwise |
| `issue_count` | `0` |
| `issues_text` | Comma-separated issue codes for Sheets |
| `error` | empty on success, the fetch error when the page failed |
| `fetch_ok` | `true` or `false` |
| `source` | `meta-tags-extractor` |
| `scraped_at` | `2026-12-19T09:26:09Z` |
| `change_type` | `new`, `title_changed`, `description_changed`, `canonical_changed`, `robots_changed`, `social_changed`, `alternates_changed`, `updated`, `fetch_failed`, `recovered` or `unchanged` |
| `changed_fields` | Comma-separated tracked fields that changed, empty for new and unchanged pages |
| `previous_values` | JSON string of the previous values for changed fields |
| `first_seen` | First run timestamp that saw the URL |
| `last_seen` | Latest run timestamp that checked the URL |

## SEO checks

The Code node and Python runner run the same local checks on every successfully fetched page. The title and description lengths are common SEO guidelines, not Google ranking factors or hard limits.

| Issue code | Rule |
|---|---|
| `fetch_failed` | The Actor returned an error or no HTTP status, or the status is outside 200 to 399. |
| `missing_title` | The `<title>` is empty. |
| `title_too_short` | The title has fewer than 30 characters. |
| `title_too_long` | The title has more than 60 characters. |
| `missing_description` | The meta description is empty. |
| `description_too_short` | The description has more than 0 and fewer than 70 characters. |
| `description_too_long` | The description has more than 160 characters. |
| `missing_canonical` | No canonical link was found. |
| `canonical_mismatch` | The canonical URL differs from the final page URL after lowercasing the scheme and host and trimming trailing slashes. |
| `noindex` | The robots meta content contains `noindex` or `none`. |
| `missing_og_title` | No `og:title` was found. |
| `missing_og_image` | No `og:image` was found. |
| `missing_twitter_card` | No `twitter:card` was found. |

For example, `https://example.com` from the live run has `title_too_short`, `missing_description`, `missing_canonical`, `missing_og_title`, `missing_og_image` and `missing_twitter_card`. `https://www.python.org` has `title_too_short`, `description_too_short`, `missing_canonical` and `missing_twitter_card`.

## How change detection works

The Code node keeps a snapshot of every URL in n8n workflow static data under `metaTagsWatchSeen`. The GitHub Action runner stores the same map in `state_path` under the same key. Only successful metadata is stored for a URL.

- **new:** the URL is not in the snapshot.
- **title_changed:** the title changed while description, canonical, robots and social tags stayed the same.
- **description_changed:** the description changed.
- **canonical_changed:** the canonical URL changed.
- **robots_changed:** the robots directive changed.
- **social_changed:** any Open Graph or Twitter Card tracked field changed, such as `og_image`, `og_title`, `og_description`, `og_url`, `og_type`, `og_site_name`, `twitter_card`, `twitter_image`, `twitter_title` or `twitter_description`.
- **alternates_changed:** the hreflang or alternate links changed.
- **updated:** another tracked field changed while the higher priority fields stayed the same: `final_url`, `status_code` or `meta_tag_count`.
- **fetch_failed:** the page failed to fetch. The snapshot keeps the last good metadata so a transient error does not turn into missing-tag alerts. A repeated identical failure is not sent again. If the error text changes, a new row is sent.
- **recovered:** a previously failed URL fetched successfully again.

When one run changes several fields, the row uses the highest priority change type in this order: title, description, canonical, robots, social, alternates, other update. `changed_fields` still lists every changed field and `previous_values` holds the old values. A `fetch_failed` row lists `error` as the changed field when the URL had a prior state.

Unchanged pages are omitted by default so Slack and Sheets stay quiet. Set `includeUnchanged` to `true` in n8n, or pass `--include-unchanged` to the runner, to emit every audited page as `change_type: unchanged` for a full metadata inventory.

## GitHub Action

`action.yml` wraps `scripts/run_meta_tags_watch.py` with the same settings as the workflow. Pin the release tag `v1.0.0`:

```yaml
name: Weekly SEO metadata watch
on:
  schedule:
    - cron: "0 8 * * 1"
  workflow_dispatch:
permissions:
  contents: write
jobs:
  watch:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - id: watch
        uses: benthepythondev00/meta-tags-extractor-n8n-workflow@v1.0.0
        with:
          apify_token: ${{ secrets.APIFY_TOKEN }}
          urls: "https://apify.com, https://example.com, https://www.python.org"
          max_urls: "25"
          include_unchanged: "false"
          state_path: meta-tags-state.json
          output_path: meta-tags-rows.json
          digest_path: meta-tags-digest.txt
      - run: echo "${{ steps.watch.outputs.digest }}"
      - run: |
          git config user.name github-actions
          git config user.email github-actions@users.noreply.github.com
          git add meta-tags-state.json meta-tags-rows.json meta-tags-digest.txt
          git commit -m "chore: update SEO metadata watch snapshot" || true
          git push
```

The `id: watch` on the Action step exposes its outputs to later steps. Keep `state_path` between runs with a commit, cache or artifact. Without a persisted state file every run behaves like the first run and reports every page as new.

The runner also works as a command-line tool:

```bash
export APIFY_TOKEN=your_apify_token
python3 scripts/run_meta_tags_watch.py \
  --urls "https://apify.com, https://example.com, https://www.python.org" \
  --max-urls 25 \
  --state-file meta-tags-state.json \
  --output meta-tags-rows.json \
  --digest-output meta-tags-digest.txt
```

Use `--dry-run` to print the Actor input and settings without making a request, or `--include-unchanged` to write every audited page. The runner writes the digest to stdout and to `--digest-output`.

## Coverage and scope

The Actor accepts a URL array and uses direct HTTP requests with lightweight HTML parsing. It does not run a browser, so pages that inject metadata with JavaScript can return empty or partial fields. Sites behind logins, CAPTCHAs or anti-bot walls may fail; the failure is reported as `fetch_failed` with the Actor error text.

The Actor returns title, description, robots, canonical URL, Open Graph, Twitter Card, alternate links, raw meta tags, `meta_tag_count`, request metadata and an error field. It does not extract JSON-LD or other structured data, headings, word counts, image alt text, internal links, Core Web Vitals, performance scores or contact details. This workflow adds metadata checks and change alerts on the returned fields only.

The Actor does not have a result cap input, so all unique URLs in the call are billed when returned. `maxUrls` in the workflow and runner caps the URL list before sending it. The default 25 URL cap keeps a daily run at about `$1.13` for 30 days on the Free plan.

## Cost

Apify pay-per-event pricing on the Actor page and API was as follows on 19 December 2026:

- Store page: from `$1.20` per 1,000 results. This reflects the higher Apify plan discount tiers.
- Free plan events: `$0.00005` per run start (`apify-actor-start`) and `$0.0015` per returned page (`apify-default-dataset-item`).
- Bronze `$0.00135`, Silver `$0.001275` and Gold `$0.0012` per returned page.
- A 3-page run costs `$0.00455` on the Free plan. The live example run on 19 December 2026 used this input.
- A 25-page daily run costs `$0.03755` per run, about `$1.13` for 30 days on the Free plan.
- A 100-page daily run costs `$0.15005` per run, about `$4.50` for 30 days on the Free plan.

GitHub Actions runs on your own runner and uses your repository's Actions minutes. The bundle has no server, database or paid API of its own.

## Data source, terms and modifications

- The Actor fetches the page URLs you provide over direct HTTP and returns metadata from the server response. It uses no login, cookie or account other than your Apify API token.
- Only audit pages you are allowed to access and monitor, and follow the target site's terms and robots policy. The workflow does not bypass paywalls, logins or anti-bot protection, and it does not remove or alter the source page.
- The workflow normalizes whitespace, adds derived fields (`title_length`, `description_length`, `noindex`, `canonical_matches_url`, `alternates_text`, `issues`, `issue_count`, `issues_text`), applies local checks, keeps a snapshot and computes diffs and previous values. The digest states the processing time and these modifications.
- Apify platform and Actor terms apply to runs: [Apify Store publishing terms](https://docs.apify.com/legal/store-publishing-terms-and-conditions) and [Apify pay-per-event docs](https://docs.apify.com/actors/monetize/pay-per-event). This project is not affiliated with or endorsed by Apify.

## Compared with other meta tags tools

Prices, users and ratings were read from the Apify Store and API on 19 December 2026.

| Option | Price | Users and rating | What it leads with | What it lacks |
|---|---|---|---|---|
| [smart-digital/complete-seo-audit-tool](https://apify.com/smart-digital/complete-seo-audit-tool) | from `$30.00` per 1,000 pages (`$0.04` per page on the Free plan) | 948 total users, 67 monthly; 5.0 of 5 from 4 ratings | Real Chrome crawler, JavaScript rendering, 0 to 100 score, Core Web Vitals, Lighthouse accessibility, schema rich results and an account-only comparison with the previous audit | No n8n workflow, GitHub Action, Slack digest or Google Sheets delivery; browser runs cost `$40` per 1,000 pages on the Free plan and sites behind an anti-bot wall or login are out of scope |
| [autofacts/metadata-scraper](https://apify.com/autofacts/metadata-scraper) | from `$3.00` per 1,000 results (`$0.005` per page on the Free plan) | 275 total users, 37 monthly; 5.0 of 5 from 2 ratings | JSON-LD, Microdata, RDFa, Open Graph and Twitter Cards, 0 to 100 SEO audit, EEAT author signals and a standalone HTTP API | No n8n workflow, GitHub Action or snapshot digest; its limitations section says "No JavaScript rendering" and "Anti-bot protection" can block Yelp, BBC and Medium |
| [santamaria-automations/seo-metadata-extractor](https://apify.com/santamaria-automations/seo-metadata-extractor) | from `$2.10` per 1,000 URLs (`$0.003` per URL plus `$0.001` start on the Free plan) | 36 total users, 5 monthly; no ratings | Basic SEO, Open Graph, Twitter Cards, JSON-LD type flags, hreflang, H1 and H2 structure, SEO score and issues | No n8n workflow, GitHub Action, snapshot diff or Slack and Sheets delivery; Store page shows 71.4% runs succeeded and no ratings |
| [codescraper/website-metadata-extractor](https://apify.com/codescraper/website-metadata-extractor) | from `$0.70` per 1,000 domains (`$1.50` per 1,000 domains standard, `$4.50` with AI on the Free plan) | 128 total users, 5 monthly; 5.0 of 5 from 2 ratings | All meta tags, robots.txt, sitemaps, 15+ social links, headings, word count, JSON-LD, contacts, tech stack and AI industry classification | AI classification needs a Groq API key; no n8n workflow, GitHub Action or snapshot alerts; Store page shows 88.5% runs succeeded |
| [santhej/website-seo-audit](https://apify.com/santhej/website-seo-audit) | from `$4.00` per 1,000 page audits (`$0.005` per page plus `$0.001` start on the Free plan) | 71 total users, 18 monthly; 5.0 of 5 from 2 ratings | Instant list or crawl mode, on-page score, headings, links, word count, load time, optional JavaScript rendering and issue codes | No n8n workflow, GitHub Action, snapshot diff or Slack and Sheets delivery; its FAQ says `largest_contentful_paint_ms` and `cumulative_layout_shift` are always null |
| **This package** with [benthepythondev/meta-tags-extractor](https://apify.com/benthepythondev/meta-tags-extractor) | from `$1.20` per 1,000 results (`$0.00005` start plus `$0.0015` per page on the Free plan) | 3 total users, 0 monthly; no ratings; 100% of 27 public runs succeeded in the 30 days to 19 December 2026 | Importable n8n workflow and GitHub Action, 12 local metadata checks, per-URL snapshot diff with 10 change types, Slack digest, Google Sheets rows and a URL list cap | HTTP only with no JavaScript rendering and no JSON-LD, headings, alt text or performance data; the Actor returns metadata fields only |

## FAQ

**Is there an n8n workflow for the Meta Tags Extractor Actor?**
Yes. `workflows/meta-tags-watch.json` is an importable n8n workflow that calls `benthepythondev/meta-tags-extractor`, normalizes each returned page, flags SEO issues, compares the result with the previous snapshot, and sends changes to Slack and Google Sheets. Import it with **Import from File** in n8n.

**How do I get alerts when a page title, meta description, canonical or Open Graph tag changes?**
Set `urls`, `maxUrls` and your Slack webhook, run the workflow once to seed the snapshot, then activate **Daily schedule**. Later runs report new pages and changes to the title, description, canonical URL, robots directive, Open Graph, Twitter Card and hreflang links in one Slack digest and one Google Sheets row per changed page.

**How much does the workflow cost per run?**
On the Free plan on 19 December 2026 the Actor charged `$0.00005` per run start and `$0.0015` per returned page, so a 25-page run costs `$0.03755` and a daily 25-page watch costs about `$1.13` for 30 days. The Store page listed from `$1.20` per 1,000 results on higher plans. Check the Actor page for current rates.

**Does Meta Tags Extractor render JavaScript?**
No. The Actor uses direct HTTP requests and reads the server-returned HTML. Pages that add title, description, canonical or social tags with client-side JavaScript can return missing or empty fields. The workflow flags those gaps rather than guessing.

**Which SEO issues does the workflow flag?**
It flags `fetch_failed`, `missing_title`, `title_too_short`, `title_too_long`, `missing_description`, `description_too_short`, `description_too_long`, `missing_canonical`, `canonical_mismatch`, `noindex`, `missing_og_title`, `missing_og_image` and `missing_twitter_card`. Title 30 to 60 characters and description 70 to 160 characters are local guidelines, not Google ranking factors.

**Can I run Meta Tags Extractor from GitHub Actions?**
Yes. `action.yml` is a composite GitHub Action that runs the same Actor and logic with Python standard library only. Pin `benthepythondev00/meta-tags-extractor-n8n-workflow@v1.0.0`, pass your `APIFY_TOKEN` secret and keep the state file between runs.

**Does the workflow track hreflang and alternate links?**
Yes. The Actor returns every `<link rel="alternate">` entry with its `href`, `hreflang` and `type`. The workflow writes `alternates_count`, `hreflang_count` and `alternates_text`, and reports `alternates_changed` when the list changes between runs.

**What does the Actor return and what is missing?**
The Actor returns `input`, `url`, `final_url`, `domain`, `status_code`, `title`, `description`, `robots`, `canonical_url`, `open_graph`, `twitter_card`, `alternates`, `meta_tags`, `meta_tag_count` and `error`. It does not return JSON-LD, headings, word count, image alt text, links, Core Web Vitals or performance scores.

## License

MIT. See `LICENSE`.
