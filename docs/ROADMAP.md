# Web interface roadmap

The web interface (`src/fdb_web`) puts the tool behind a browser page so it can run on a home server for a whole
household. It calls the tool's own functions and leaves `src/fuck_data_brokers` untouched, so upstream changes merge
cleanly. Each milestone below lists what it adds and the gap in the command-line tool it covers.

| | Milestone | Status |
|---|---|---|
| M1 | Base interface: people, details, brokers, letters, forms, replies, requests, chase, more | done |
| M2 | Deadlines, progress and activity | done |
| M3 | Fewer clicks: bulk actions, .eml upload, shareable rules | done |
| M4 | Paper trail: evidence page, CSV export, backup and restore | done |
| M5 | Hands-off: remembered app password, notifications, weekly digest | done |
| M6 | Container image and BoxPilot catalog entry | done |
| M7 | Agent on a local LLM, with an approval queue | done |
| M8 | Reply triage by the LLM, taught only with approval | done |
| M9 | Exposure checks: breached email, people-search listings | done |
| M10 | Website watch, scam check, DNS advice | done |
| M11 | Gmail and Proton Mail: provider guides, Bridge's certificate, more mailboxes, connection test, daily read | done |
| M12 | Broker import: CSV and .xlsx, registry links and a template, checks on every row, approval before sending | done |

## M1 Base interface

One site password, one folder per person (`<data>/people/p-xxxxxxxx`, used as `FDB_HOME`), every page of the
command line as a page. The app password for a mailbox is passed straight to the tool for one run and never stored.

## M2 Deadlines, progress and activity

The command line shows counts. The overview now shows how far along the person is (brokers asked, answered, done,
refused), requests due in the next 14 days, requests past their deadline, and the last entries of every request's
record in one feed.

## M3 Fewer clicks

- Letters: tick several and mark them sent or leave them out in one go.
- Brokers: tick several and write to them or skip them in one go.
- Replies: load a saved `.eml` or `.txt` file instead of pasting.
- Replies: the rules you taught, as text to share with the project so every copy learns them.

## M4 Paper trail

- A print view of one request: the letter, dates, law, record and replies, for a complaint to a regulator.
- CSV export of every request, with an option to leave the company names out (a list of companies says a lot about
  the person who wrote to them).
- Backup of one person's whole record as JSON, and restore from it.

## M5 Hands-off

- Opt-in: keep the app password in memory until the server restarts, so the weekly routine can read the mailbox and,
  if chosen, send. Never written to disk.
- Notifications to ntfy, Gotify or a JSON webhook after each scheduled run. They carry counts only: no company names,
  no addresses.
- A weekly digest in the same channel.

## M6 Container image and BoxPilot

`Dockerfile` (python slim, user 10001, data at `/data`), an image workflow on tags `web-v*`, and a BoxPilot catalog
entry so the app installs from its card. The image is `ghcr.io/aes256afro/f_ckthedatabrokers` (0.1.0 for amd64 and
arm64); the catalog entry `fck-the-data-brokers` ships in BoxPilot 1.258.0, on port 8792, with its password generated
at install and Ollama on the host as the agent's model server.

## M7 Agent

A chat page that works through the same actions as the buttons, on an OpenAI-compatible endpoint (Ollama by default).

- Tools that only read (overview, requests, brokers, waiting letters, forms) run when the model asks.
- Tools that change the record (write letters, record a reply, skip a broker, write reminders) wait in a queue until
  the person approves each one.
- The agent cannot send mail, mark anything sent, read the mailbox or change the person's details: it is never given
  a password and has no tool for those.
- The conversation is kept per person. Notes it saves go to the person's evidence list.

## M8 Reply triage

For a reply read as "unclear", the LLM proposes a meaning and a phrase copied from the reply. The phrase is checked to
be in the reply, then shown with a button to teach it. Nothing is taught without that click.

## M9 Exposure checks

- Breached email: XposedOrNot (free, no key) or Have I Been Pwned (with a key). Opt-in, because the address is sent
  to that service.
- People-search listings: searches a SearXNG instance for the person's name and town on people-search sites, matches
  each hit to a broker on the list and offers the next step (write to it, its form, or where the request stands).
  New listings since the last scan are marked.

## M10 Website watch, scam check, DNS advice

- Website watch, up to 3 sites per person: reachable, response time, certificate expiry, security headers, content
  change.
- Scam check: paste a link or a message. Fixed checks (look-alike domains, punycode, raw IP hosts, shorteners, new
  domains by RDAP, pressure words, payment and password requests), plus an explanation from the LLM when one is set
  up. The suspicious link itself is never fetched. The result can be saved as evidence.
- DNS advice: how to put a filtering resolver (Pi-hole, Quad9) in front of the household.

## M11 Gmail and Proton Mail

- Your details, Mailboxes: a provider list (Gmail, Proton Mail through Bridge, another provider) with numbered steps and
  links, and the servers and ports filled in. A field left empty on saving takes the provider's value.
- Proton Mail Bridge: reading on any port with STARTTLS, and a saved certificate trusted on its own for sending and
  reading, fetched from the server or pasted from Bridge's export.
- Up to three more mailboxes per person, only read, each with its own password. Replies page asks for one password per
  mailbox; one that fails is reported and the others are still read.
- Save and test: signs in to the sending and reading servers, checks the folders exist, sends nothing.
- Daily read (`FDB_MAIL_HOURS`) of every mailbox whose password is kept in memory, for people who allowed reading.
- The tool's own code is unchanged: the reader's connect function and the sender's certificate check are given these
  settings from `src/fdb_web/mailboxes.py`.

## M12 Broker import

- Brokers, Import a list: CSV or .xlsx, up to 1,000 rows. The registries' headings are recognized (California,
  Oregon, Texas), and a list of one's own uses a downloadable template.
- Links to each registry's page and file, with the steps for the ones that offer no download (Vermont, Oregon).
- Rows left out with a reason: free mailboxes, dead or mail-less domains (MX lookup), duplicates, inactive
  registrations. Warnings for an address on another domain than the website.
- Imported companies are unchecked: letters are written and held until the person approves the company. Undo an
  import; remove a company added or imported and not yet written to.
- The tool's own code is unchanged: imports use its `unseen` hold, which it already applies to companies an assistant adds.

## Network calls the web interface adds

All are opt-in or set by the site owner:

| Call | When |
|---|---|
| LLM endpoint (`FDB_LLM_URL`) | Agent and reply triage |
| ntfy, Gotify or webhook (`FDB_NOTIFY_URL`) | After scheduled runs |
| XposedOrNot or HIBP | Breach check, when the person runs it |
| SearXNG (`FDB_SEARCH_URL`) | Listing scan |
| The watched sites | Website watch |
| rdap.org | Scam check, domain age |
| The person's own mail servers | Sending, reading, the connection test, fetching a certificate |
| The system's DNS resolver | Broker import, one MX lookup per domain in the file |

Fetches to addresses on the local network or the server itself are refused for watched sites and for anything a page
supplies. The LLM, SearXNG and notification endpoints are set by the site owner and may be local.
