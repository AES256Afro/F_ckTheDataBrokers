# Project Use, Privacy and Disclaimers

**In force from:** 26 November 2026, the date of the first commit in this repository, with no end date.<br>
**Last updated:** 1 December 2026

f*ck_data_brokers is free, open-source software. Anyone may use it, copy it, change it and share it under the [MIT License](LICENSE). This policy says what the project is, what it is not, and who is responsible for what.

**By downloading, running, copying, changing or contributing to this software, or using anything in this repository, you accept this policy. If you do not accept it, do not use the software.**

In short:

- The project is free and comes with no warranty or promise of any kind.
- It is not legal advice.
- You run it on your own computer. You decide what is sent, to whom and when. You are the sender of every letter, and you alone are responsible for it.
- The maintainers never see your details, your letters, your passwords or the replies you get.
- The maintainers and contributors are not responsible for anything that happens because anyone uses the project.

## 1. Words used in this policy

- "The project" means everything listed in section 2.
- "The maintainers" means the owner of this repository and anyone who maintains it, now or in the future.
- "Contributors" means anyone who has added, or will add, code, data, text or anything else to the project.
- "You" means anyone who uses the project or any copy of it.
- "The License" means the MIT License in the file [LICENSE](LICENSE).

## 2. What this policy covers

This policy covers the whole project:

- the program, `fuck_data_brokers.py` and the code it runs in `src/fuck_data_brokers`, in every way it can run: the menu, every command, `auto`, and the MCP server that AI assistants use;
- every letter, page and file the program writes, such as `send.html`, `forms.html`, the `outbox` folder and `state.json`;
- the broker and company lists (`brokers.json`, `more_brokers.json`, `platforms.json`) and the reply rules (`learned.json`);
- the README, this policy, the tests, the issue forms and the automated jobs in `.github`;
- the issues, pull requests and comments in this repository;
- every copy, fork and changed version of any of these.

It applies to every version published in this repository since the first commit on 26 November 2026, to every version published later, and to all use of any of them, past, present and future, to the fullest extent the law allows. It has no end date. It stays in force until a newer version of this policy in this repository replaces it.

Every version of the project has been published under the License since that first commit, so the License's warranty disclaimer and limitation of liability have applied to every version from the start. This policy explains that protection and adds to it.

## 3. Open source

The project is open source. The License is approved by the Open Source Initiative, and its SPDX identifier is `MIT` ([Open Source Initiative](https://opensource.org/license/mit), [SPDX](https://spdx.org/licenses/MIT.html)).

The [Open Source Definition](https://opensource.org/osd) says an open-source license must not discriminate against any person or group (clause 5) and must not stop anyone from using the program in any field of endeavor (clause 6). For that reason, this policy adds no conditions to the License and takes away none of the rights it gives. The rules in this policy are responsibilities that rest on you and on the law. Where this policy and the License differ about copyright permissions, the License applies.

The License requires its copyright notice and permission notice to be included in all copies or substantial portions of the software. Keep the file `LICENSE` with any copy you share.

## 4. GitHub

The project is hosted on GitHub. Your use of GitHub, including reading, starring and forking this repository and opening issues and pull requests, is between you and GitHub, under GitHub's own terms:

- [GitHub Terms of Service](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service). Section D.1 says: "You are responsible for Your Content and any harm resulting from it." Section C requires you to follow GitHub's Acceptable Use Policies. Section D.5 lets other GitHub users view and fork a public repository through GitHub. Section D.6 says that content you add to a repository that carries a license notice is licensed under that same license ("inbound=outbound").
- [GitHub Acceptable Use Policies](https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies). Among other things, they forbid harassment (section 2), impersonation and posting another person's personal information without consent (section 3), spam (section 4) and misuse of personal information (section 8).
- [GitHub General Privacy Statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement). GitHub, not the maintainers, decides what GitHub collects when you visit this repository.
- [GitHub Terms for Additional Products and Features](https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features). The project's automated jobs run on GitHub Actions, under the Actions section of these terms.
- [GitHub DMCA Takedown Policy](https://docs.github.com/en/site-policy/content-removal-policies/dmca-takedown-policy), for copyright complaints.

These links were checked on 1 December 2026. GitHub may change its terms, and its current versions apply. The maintainers do not control GitHub and are not responsible for it.

## 5. No warranty

The project, including the software, the lists, the letters, the law quotes, the pages and everything else in this repository, is provided "as is" and "as available", without warranty of any kind, express or implied, including any warranty of merchantability, fitness for a particular purpose, accuracy, completeness, timeliness, title or non-infringement.

The maintainers and contributors do not promise that the software works, that it is free of errors or security problems, that any list or address is correct or up to date, that any law is quoted correctly or still in force, or that any company will delete, stop selling or stop sharing anything.

## 6. Not legal advice

The letters, law quotes, deadlines, complaint routes and readings of replies are general information, written by volunteers from public sources. They are not legal advice. Using the project does not create a lawyer-client relationship with anyone.

Laws differ from place to place and change over time. When the software sorts a reply into a kind of answer, that is a program's guess, not a legal opinion. If your situation matters to you, ask a lawyer or the privacy regulator where you live.

## 7. You are the sender

The software runs on your computer, under your control. Every letter is written in your name. You send it yourself from your own mailbox, or you tell the software, or an AI assistant you chose, to send it for you.

You alone are responsible for:

- the details you enter, and for making sure they are true;
- every message sent, form filled in and request made with the project, by you or by anything acting for you;
- what happens because of them;
- following the laws that apply to you and to the people and companies you contact;
- following the terms and sending limits of your email provider, and the terms of every website you visit.

## 8. Rules for using the project

Use the project only for your own personal information, or for a person who has asked you to act for them, where the law allows it.

Do not use the project, or anything in this repository, to:

- pretend to be someone else, or send details that are not true;
- harass, threaten, flood or spam any person or company, or overload their systems;
- get around a CAPTCHA, an identity check or any other access control;
- collect, publish or share another person's personal information without their consent;
- break any law, any of GitHub's terms, or anyone else's rights.

If you break these rules, you alone are responsible for what follows. The maintainers may remove anything you post in this repository and, where GitHub allows, block you from it.

## 9. Your data and privacy

**The program.** The maintainers run no server for the program and offer no accounts. Your details and your letters stay in a folder on your own computer (see [Where your data lives](README.md#where-your-data-lives)). When you run it, the program connects to six kinds of place only: California's public data broker registry, when the broker list is fetched: when you ask for it, and on the first run after the lists that come with the program change; the Python Package Index (pypi.org), only when you run `update` from a copy installed with a package manager, to read the number of the newest release, sending none of your details; Have I Been Pwned's password service (api.pwnedpasswords.com), only when you run `password`, sending the first five characters of the password's SHA-1 fingerprint and nothing else, never the password; the mail server of your own mailbox, when you choose to send letters or read replies through it; a company's own form page, when you ask it to check what that form asks for; and, when you choose to run a persona, the public websites that persona lists. A form page is read only over https, only from the company's own website or a privacy form service, and with no cookies and none of your details; like any website you open, it sees your internet address. A persona's websites are opened over https by a browser already on your computer, in a separate profile folder the program keeps for this, after the program has read each site's robots file and left alone any site that refuses automated visits; those websites, and the advertising and tracking services on them, see your internet address and that browser, as they do for any page you open, and what they make of it is outside anyone's control here. You choose the persona and you are responsible for running it. It sends nothing to the maintainers. They never receive your details, your letters, your passwords or the replies you get, and they cannot recover or delete any of it for you.

**Your own choices.** Some things you may choose to do send information elsewhere, and the other party's terms apply to them:

- If you connect an AI assistant, what it sees goes to the company that runs it.
- If you use a button that opens your email or a company's web form, that website receives what you send it.

**The repository's automated jobs.** Jobs in this repository run on GitHub Actions. They read California's public registry, look up the mail records of the companies' email domains through two public DNS services (Cloudflare and Google), read a public directory of companies and open an issue listing ones a person should check, and run the tests. They handle no user's personal information.

**Public threads.** Issues, pull requests and comments in this repository are public. Never put your own or anyone else's personal information in them. The maintainers see only what is posted publicly and what GitHub shows the owner of a repository. They may edit or delete any post that contains personal information.

## 10. AI assistants and automatic runs

If you connect the software to an AI assistant, or run it on a schedule, you are responsible for everything done for you, exactly as if you had done it yourself. The software tells an AI assistant to ask you before sending email, but the maintainers have no control over what any AI assistant does. Check what is sent in your name.

## 11. Company names, lists and public records

A company appears on a list because it is on a public government registry, or because a public source, such as the company's own pages, was read and linked in this repository.

A company's name on a list is not a statement that the company has broken any law or done anything wrong. It means only that the company was found in one of those sources.

Registry data comes from public records published by the State of California, the State of Oregon and the State of Texas. The project claims no copyright in them, and they are not covered by the License.

Company names and trademarks belong to their owners and are used only to say which company a letter is for. The project is not connected with, approved by or speaking for any company, registry, regulator or government it names.

The jokes and strong words about data brokers in this repository are opinion about an industry. They are not statements of fact about any one company.

## 12. Links to other websites

The project links to websites the maintainers do not control, and the software writes pages with such links: regulators, registries, companies' privacy pages and forms, and email services. The maintainers are not responsible for those websites, what they say, whether they work, or what they do with what you send them.

## 13. No promise of results

A company may ignore a request, refuse it, delay it or ask for more. The software reports what a company says. It cannot confirm that anything was deleted.

## 14. Limitation of liability

To the fullest extent the law allows, the maintainers and contributors are not liable to you or anyone else for any claim, loss or damage of any kind, whether direct, indirect, incidental, special, consequential, exemplary or punitive, including loss of data, privacy, money, profit, reputation or goodwill, that arises from or is connected with the project, any list, letter or page the software produces, or anyone's use of them, whatever the cause and whatever the legal theory (contract, tort including negligence, statute or anything else), even if they were told it could happen.

You use the project at your own risk. You paid nothing for it.

Where a law does not allow some of these limits, they apply as far as that law allows.

## 15. You cover the maintainers and contributors

You agree to defend, indemnify and hold harmless the maintainers and contributors from and against every claim, demand, loss, liability, damage, cost and expense, including reasonable legal fees, that arises from or is connected with your use of the project, the messages and requests made with it in your name, anything you post in this repository, your breach of this policy, or your breach of any law, any of GitHub's terms or anyone's rights.

## 16. Copies, forks and services built on it

The License lets anyone copy, change and share the software. The maintainers are not responsible for any copy, changed version, fork, hosted version or service that someone else makes or runs, or for anyone who runs the software for other people. Whoever runs such a copy or service is responsible for it and for the people it serves.

Any paid service mentioned in this repository is a separate service with its own terms. It is not part of the project, and this policy does not cover it.

## 17. No duty to support

The maintainers owe nobody support, answers, fixes or updates. They may change, pause, stop or remove the software, the lists, this repository or any contribution at any time, without notice.

## 18. Contributions

Under section D.6 of the GitHub Terms of Service, anything you add to this repository is licensed under the License. By sending a contribution (code, data, text or anything else), you also confirm that you have the right to send it and that it contains nobody's personal information. The maintainers may accept, change, turn down or later remove any contribution.

## 19. Complaints and corrections

- **A company listed by mistake, or a wrong address or detail:** open an issue with a link to the company's own page. The maintainers decide what to change.
- **Copyright:** follow the [GitHub DMCA Takedown Policy](https://docs.github.com/en/site-policy/content-removal-policies/dmca-takedown-policy).
- **Abuse on GitHub:** report it to GitHub through GitHub's own reporting tools.

## 20. General

If any part of this policy cannot be enforced, the rest still applies, and that part applies as far as the law allows. If the maintainers do not enforce a part of this policy, they have not given it up.

Sections 5, 6, 7, 11, 14, 15, 16 and 20 keep applying after you stop using the project.

The maintainers may change this policy at any time. The version in this repository when you use the project applies, and the repository's history keeps every earlier version.
