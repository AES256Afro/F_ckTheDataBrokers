# Web interface

`src/fdb_web` runs the tool behind a browser page on a home server, for one person or a household. It calls the
tool's own functions and adds no dependencies: Python's standard library only. The command-line tool in
`src/fuck_data_brokers` is unchanged, so `git merge upstream/main` keeps working. What each milestone added is in
[ROADMAP.md](ROADMAP.md).

To see it before installing: [databrokers.getnerp.com](https://databrokers.getnerp.com/) is this page on made-up data,
with a stand-in for the server in the browser. It sends, stores and looks up nothing.

## Run it

From a checkout, with Python 3.8 or later:

```sh
FDB_WEB_PASSWORD='a long site password' PYTHONPATH=src python -m fdb_web
```

Then open http://127.0.0.1:8080. Without `FDB_WEB_PASSWORD` a password is made on first start and written to
`web-password` in the data folder (readable by the server's account only); the log says where.

With Docker:

```sh
docker run -d --name fdb-web -p 8792:8080 -v fdb-data:/data \
  -e FDB_WEB_PASSWORD='a long site password' \
  -e FDB_LLM_URL=http://host.docker.internal:11434 --add-host host.docker.internal:host-gateway \
  ghcr.io/aes256afro/f_ckthedatabrokers:0.3.0
```

On BoxPilot it installs from its catalog card, with the password generated and Ollama connected.

## Settings

| Variable | Default | What it does |
|---|---|---|
| `FDB_WEB_PASSWORD` | made on first start | The site password, at least 8 characters |
| `FDB_WEB_DATA` | `~/.fuck_data_brokers_web` | Data folder: one folder per person, settings, the generated password |
| `FDB_WEB_BIND` | `127.0.0.1` | Address to listen on. The image sets `0.0.0.0` |
| `FDB_WEB_PORT` | `8080` | Port |
| `FDB_WEB_SECURE_COOKIE` | off | `1` marks the session cookie Secure. It is also set when a proxy sends `X-Forwarded-Proto: https` |
| `FDB_AUTO_DAYS` | `7` | Days between scheduled runs. `0` turns the scheduler off |
| `FDB_MAIL_HOURS` | `24` | Hours between mailbox reads, between weekly runs, for people who allowed reading and kept a password. `0` turns them off |
| `FDB_WATCH_HOURS` | `6` | Hours between website checks. `0` turns them off |
| `FDB_LLM_URL` | none | Language model address: Ollama (`http://host:11434`) or any OpenAI-compatible server (`.../v1`) |
| `FDB_LLM_MODEL` | `qwen3:30b-a3b` | Model name. It must support tool calls |
| `FDB_LLM_CTX` | `16384` | Context window asked of Ollama, in tokens |
| `FDB_LLM_KEY` | none | Bearer key, if the model server wants one |
| `FDB_NOTIFY_KIND` | `ntfy` | `ntfy`, `gotify` or `webhook` |
| `FDB_NOTIFY_URL` | none | ntfy topic address, Gotify server address, or webhook address |
| `FDB_NOTIFY_TOKEN` | none | Access token for the notification service |
| `FDB_SEARCH_URL` | none | SearXNG address for the listing scan. JSON output must be enabled in its `settings.yml` |
| `FDB_HIBP_KEY` | none | Have I Been Pwned key. Without one, the breach check uses XposedOrNot |

Everything after `FDB_WATCH_HOURS` can also be set on the Settings page. An environment variable wins over the page.
The tool's own variables (`FDB_SMTP_HOST` and the rest) are set per person on the Your details page instead.

## Mailboxes

Each person has a main mailbox, the address letters go out from and replies come back to, and up to three more that are
only read. Brokers often write to the address they already hold, and some send confirmation links there, so when letters
go from a new address it is worth reading the old one too. Your details, Mailboxes has a guide for each provider and a
button that signs in to the servers and stops there, sending nothing and changing nothing.

- **Gmail.** Turn on 2-Step Verification, make an app password at https://myaccount.google.com/apppasswords, and use it
  here. IMAP is always on for personal accounts. The servers are filled in, and `[Gmail]/Spam` is read with the inbox.
- **Proton Mail.** Proton has no IMAP or SMTP of its own: Proton Mail Bridge (paid plans only) provides them, and it
  answers only on the computer it runs on. On a home server, run it in Docker beside this site, for example with the
  community image [shenxn/protonmail-bridge](https://github.com/shenxn/protonmail-bridge-docker) (not made by Proton):

  ```sh
  docker run --rm -it -v protonmail:/root shenxn/protonmail-bridge init    # then: login, info, exit
  docker run -d --name protonmail-bridge --restart unless-stopped -v protonmail:/root \
    --network <this site's Docker network> shenxn/protonmail-bridge
  ```

  On BoxPilot the site's network is `bp-fck-the-data-brokers_default`. The Proton choice fills in `protonmail-bridge`,
  sending port 25 and reading port 143. The password is the one `info` shows, never the Proton password. Bridge makes
  its own certificate: Fetch it from the server shows its fingerprint, and Save trusts exactly that certificate for both
  servers. Bridge's exported `cert.pem` can be pasted instead.
- **Another provider.** Its sending and reading servers, ports and an app password. Outlook.com, Hotmail and Live take
  only Microsoft's own sign-in and cannot be connected.

With a password kept in memory and reading allowed under Overview, Routine, the server reads the mailboxes every
`FDB_MAIL_HOURS` and before each weekly run, and sends a notification when replies came in.

## Importing brokers

Brokers, Import a list takes a CSV or Excel (.xlsx) file of up to 1,000 companies: a state registry's download, or a
list of your own. The panel links each registry and says how to get its file:

| Registry | Where | The file |
|---|---|---|
| California | [registry page](https://cppa.ca.gov/data_broker_registry/) | [registry.csv](https://cppa.ca.gov/data_broker_registry/registry.csv), the "Download Registration Information" button. Already read live by "Refresh from the registries". |
| Texas | [registry page](https://texas-sos.appianportalsgov.com/data-broker-registry) | "Export to Excel" above the table; the .xlsx imports as it is. |
| Vermont | [search](https://bizfilings.vermont.gov/databrokersearch/Search), [online services](https://bizfilings.vermont.gov/login) | The search shows results on screen behind a robot check. The Secretary of State describes a weekly bulk download: sign in, "Bulk Database Download", "Data Broker". Not checked here, because it needs an account. |
| Oregon | [registry page](https://dfr.oregon.gov/business/licensing/data-broker-registry), [license lookup](https://ordcbs.mylicense.com/Verification/Search.aspx?facility=Y) | No download: the lookup (Profession "DFR-Data Broker", behind a robot check) shows results on screen. |

A list of your own needs headings in its first row: `name`, `email` (the privacy address), `website`, `rights_url` (the
privacy request page) and `evidence`. Only `name` is required, with an email, website or page. The panel has a template
to download. The registries' own headings are recognized, and a title row above the headings is skipped.

Each row is checked before it is added:

- Left out: no name; a free mailbox (Gmail, Outlook, Proton, Yahoo and the like); an address known to be dead; a domain
  that does not exist or publishes a null MX (it takes no mail); a company already on the list by name or address; a
  second row for the same company or address; a status of expired, inactive, withdrawn or revoked.
- Added with a warning: an address on another domain than the company's website, no website to compare, a domain that
  could not be looked up, a domain another company on the list uses, no email address at all.

The mail check asks the resolver in `/etc/resolv.conf` for each domain's MX records, a dozen at a time, within 90
seconds for the whole file; without a resolver file it looks up the domain's address. The lookups run before the
person's record is opened, so a long list holds up nobody else.

Everything imported is added unchecked, the tool's own `unseen` mark for companies nobody has looked at. Its letters are
written like any other, and are never sent from here, by the send button or the routine, until the person approves the
company (Brokers, Show: Unchecked, Approve). Each import can be undone, and a company that was added or imported and
not yet written to can be removed.

## How it keeps things safe

- One site password. Five wrong tries pause sign-in for a minute. Sessions live in memory and last 12 hours.
- The session cookie is HttpOnly and SameSite=Strict. A change is accepted only from the site's own page: it needs a
  header no form or link can send, and a browser's Origin and Sec-Fetch-Site must say same site.
- The page is built with `textContent` only, under a Content-Security-Policy that allows the site's own script and
  nothing else, so text from brokers and replies cannot run as code.
- Each person's record is a separate folder, used as the tool's `FDB_HOME` while their work runs. One person's work
  runs at a time, because the tool reads its settings from the environment.
- Each mailbox's app password is handed to the tool for one run. A person may choose to keep it in memory until the
  server restarts, so the daily read and the weekly run can use it; it is never written to disk, a log or the
  environment.
- A mail server's certificate is checked against the public authorities, unless the person saved a certificate for
  it. Then that exact certificate is required and nothing else is accepted; its name is not compared, because Bridge
  makes its certificate for 127.0.0.1 and is reached under a container name. Fetching a certificate to look at signs
  in to nothing.
- An imported company is unchecked until the person approves it: a wrong or planted address in a list would otherwise
  receive the person's name, email addresses and city. Free mailboxes and domains that take no mail are left out.
- Website watch connects only to public addresses. The name is looked up once, every address it gives must be public,
  the connection goes to the checked address, and each redirect is checked the same way.

## The agent

A chat on the Agent page, run on the language model set above. It works through the same actions as the buttons:

- Tools that look (where things stand, requests, brokers, waiting letters and forms, the scam check, stored exposure
  results) run when the model asks.
- Tools that change the record (write letters, skip brokers, record a reply, write reminders, note a company's number,
  prepare forms) wait under "Waiting for your approval". Nothing happens until the person clicks Approve.
- There is no tool to send mail, mark mail sent, read the mailbox, see a password or change the person's details.
- Text from brokers reaches the model as data. Since every change needs a click, an instruction hidden in a reply can
  at most put a proposal in the queue.

On a CPU-only server, `qwen3:30b-a3b` answers a question with two tool calls in two to three minutes, the first time
including the model load. `hermes3:8b` is several times faster and calls tools well enough for lookups.

## Tests

```sh
PYTHONPATH=src python -m unittest
```

`tests/test_web.py` starts a real server on a free port with a temporary data folder. Network access is blocked
inside the tests; the mail server, language model, notification service, breach service and search server are fakes.
