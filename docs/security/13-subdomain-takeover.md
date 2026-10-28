# 13. Subdomain takeover

**Verdict:** Not exposed (but must stay that way). No DNS record for faceoffcs.com points at a service Jack does not control, and no subdomain other than `www` exists or has ever had a certificate. One email problem sits next to this item: the domain has no DMARC record and only a soft-fail SPF, so anyone can send mail that claims to be from `@faceoffcs.com`. That one is partly exposed now.
**Severity if exploited:** High for a real takeover: an attacker would serve their own page on Face-Off's domain, with a valid HTTPS padlock, and could use it for phishing or fake "Live Edge" pages. Low to Medium for the email spoofing today, because the site sends no mail and has no accounts, so a forged email has nothing to reset or steal yet.

## In plain English

Your domain's DNS is a phone book. Each entry says "`www.faceoffcs.com` lives at this Vercel address". A subdomain takeover happens when an entry still points at a service you stopped using: a deleted Vercel project, an old GitHub Pages site, a Heroku app, an S3 bucket. The address is now empty. A stranger signs up at that service, claims the empty slot, and your DNS sends your visitors to their content. The page shows `something.faceoffcs.com` in the address bar, often with a valid certificate. Visitors and Google take it as your site. Attackers use these pages for phishing, for fake login or payment pages, for cookie theft if cookies are shared across subdomains, and for spam that looks like it comes from your domain.

Email spoofing is the companion problem. Without a DMARC record, a mail server cannot tell for sure whether a message "from support@faceoffcs.com" really came from you. Someone could email your future paying users "your Face-Off subscription failed, re-enter your card here", and many inboxes would accept it.

Today Face-Off has two DNS entries for the website (`faceoffcs.com` and `www`), and both point at Jack's own live Vercel project. Nothing is dangling. The risk is in the future: the day a subdomain is added for a beta, a docs site or a status page and later abandoned.

## How the attack works

1. **A dangling record.** A DNS record (usually a CNAME, sometimes an A record or an NS delegation) points at a third-party host: `foo.example.com CNAME example.herokuapp.com`, `docs.example.com CNAME user.github.io`, `x.example.com CNAME bucket.s3.amazonaws.com`. The owner deletes the app, bucket or project but leaves the DNS record behind.
2. **Fingerprint.** The attacker finds the subdomain from certificate-transparency logs (crt.sh), passive DNS or wordlists. Requesting it returns the provider's "not found" page: "There isn't a GitHub Pages site here", "NoSuchBucket", "No such app", or Vercel's `DEPLOYMENT_NOT_FOUND`.
3. **Claim.** The attacker creates a resource with the same name at the provider, or adds the hostname to their own account. If the provider does not ask for proof of domain ownership, the attacker now serves content on the victim's subdomain. Providers that issue certificates automatically give the page a valid TLS certificate as well.
4. **Abuse.** Phishing and credential capture; stealing cookies set with `Domain=.example.com`; bypassing CORS or CSP rules that trust `*.example.com`; OAuth redirect-URI abuse; sending mail that passes SPF/DKIM because the attacker controls a trusted subdomain.

Real cases:
- **SubdoMailing (Guardio Labs, Feb 2024).** More than 8,000 domains and 13,000 subdomains of brands such as MSN, VMware, McAfee, The Economist and Cornell were hijacked through dangling CNAMEs and SPF includes, then used to send millions of spam and phishing emails a day that passed SPF and DKIM: https://guard.io/labs/subdomailing-thousands-of-hijacked-major-brand-subdomains-found-bombarding-users-with-millions-a-day-of-malicious-emails
- **Microsoft (2020 to 2021).** Hundreds of `*.microsoft.com` subdomains pointed at deprovisioned Azure resources and could be taken over: https://www.zdnet.com/article/microsoft-has-a-subdomain-hijacking-problem/
- **Vercel itself.** Before about 2024, takeovers through a dangling CNAME to `cname.vercel-dns.com` were reported (for example a Harvard subdomain in 2020). Vercel now asks for a TXT ownership record when the domain is in use by another account, and the can-i-take-over-xyz thread reports that this blocks the usual route. It is not proven impossible in every configuration: https://github.com/EdOverflow/can-i-take-over-xyz/issues/183

References for the mechanism: OWASP WSTG "Test for Subdomain Takeover" and MDN "Subdomain takeovers" (see Sources).

## Does it apply to Face-Off?

All checks were run on 2026-10-27/28 as DNS lookups (Google `8.8.8.8` via `nslookup`, and Google/Cloudflare DNS-over-HTTPS), certificate-transparency queries, an RDAP lookup and six HEAD/GET requests. Nothing was changed.

### DNS records that exist

| Name | Record | Value | Owned and live? |
|---|---|---|---|
| `faceoffcs.com` | NS | `curitiba/maceio/fortaleza/salvador.ns.porkbun.com` | Porkbun, the registrar |
| `faceoffcs.com` | A | `216.198.79.1` (TTL 600) | Vercel anycast IP; serves the Face-Off project (below) |
| `faceoffcs.com` | AAAA | none | fine: Vercel does not support IPv6 for external DNS |
| `www.faceoffcs.com` | CNAME | `2df5840c21255d31.vercel-dns-017.com.` -> `216.198.79.1`, `64.29.17.1` | project-specific Vercel target; serves the Face-Off page |
| `faceoffcs.com` | MX | `10 fwd1.porkbun.com`, `20 fwd2.porkbun.com` | Porkbun email forwarding |
| `faceoffcs.com` | TXT | `v=spf1 include:_spf.porkbun.com ~all` | Porkbun's default SPF |
| `faceoffcs.com` | CAA | **none** | any CA may issue |
| `_dmarc.faceoffcs.com` | TXT | **NXDOMAIN (none)** | no DMARC |
| `default._domainkey` / `_mta-sts` | TXT | NXDOMAIN | no DKIM selector or MTA-STS (expected: no mail is sent) |
| `faceoffcs.com` | DS / DNSKEY | **none**; RDAP `secureDNS.delegationSigned: false` | DNSSEC off |

Every other name tried returns **NXDOMAIN** (does not exist) for both A and CNAME: `api, beta, staging, dev, docs, mail, status, app, admin, blog, cdn, shop, m, preview, test, edge, chat, auth, api2, email, webmail, ftp, smtp, autodiscover, vpn, portal, dashboard`, and `_vercel`. A random name (`zq7x-nonexistent-91.faceoffcs.com`) is also NXDOMAIN, so **there is no wildcard record**. A wildcard CNAME to a hosting provider is the most dangerous takeover set-up, because it makes every possible subdomain claimable.

### Certificate transparency

`crt.sh` (`https://crt.sh/?q=%25.faceoffcs.com&output=json`) returned an empty list twice. crt.sh is often behind or failing, so I cross-checked with SSLMate Cert Spotter (`https://api.certspotter.com/v1/issuances?domain=faceoffcs.com&include_subdomains=true&expand=dns_names&expand=issuer`). It lists exactly three certificates, all from Let's Encrypt and all issued on 2026-10-21, the day the domain was registered:

| Names | Issuer | Valid | Probably issued by |
|---|---|---|---|
| `faceoffcs.com` | LE YR1 (RSA) | 2026-10-21 to 2027-01-19 | Vercel (HTTP-01, one cert per host) |
| `www.faceoffcs.com` | LE YR2 (RSA) | 2026-10-21 to 2027-01-19 | Vercel |
| `*.faceoffcs.com`, `faceoffcs.com` | LE YE2 (ECDSA) | 2026-10-21 to 2027-01-19 | most likely Porkbun's automatic free SSL for domains on its nameservers (a wildcard needs DNS-01, and only the DNS host can answer that). Not verified: confirm in Porkbun's "SSL" panel. |

No certificate ever named any other subdomain. So there is no forgotten `beta.` or `staging.` from the past, which is the usual source of dangling records.

### The live hosts respond as Jack's project

```
HEAD https://www.faceoffcs.com/          -> HTTP/1.1 200 OK, Server: Vercel, Strict-Transport-Security: max-age=63072000, X-Vercel-Cache: HIT
GET  https://www.faceoffcs.com/ (browser UA) -> 200, Content-Length: 4271805  (the full Face-Off page)
HEAD http://faceoffcs.com/               -> 308 Location: https://faceoffcs.com/
HEAD https://faceoffcs.com/              -> 403, X-Vercel-Mitigated: challenge  (Vercel firewall / bot challenge for a non-browser client;
                                            it still shows the domain is attached to a live, protected project)
HEAD https://cs2faceoffanalytics.vercel.app/ -> 308 Location: https://faceoffcs.com/   (old project URL, docs/HANDOFF.md:150)
HEAD https://216.198.79.1/               -> 308 Location: https://vercel.com/   (bare IP: Vercel's shared edge, nothing of ours)
```

Neither host returns Vercel's `DEPLOYMENT_NOT_FOUND` or "no project" response, which is what a takeover candidate looks like. Both are claimed by the Face-Off project. Because the apex domain is registered in Jack's Vercel account, another account that tries to add `faceoffcs.com` or any `*.faceoffcs.com` gets "Another Vercel account is using this domain" and must prove ownership with a TXT record (Vercel docs, "Domain ownership errors"). That TXT record can only be added through Porkbun, which an attacker cannot reach.

### Vercel previews and deployment URLs

- `vercel.json:7` `"ignoreCommand": "[ \"$VERCEL_GIT_COMMIT_REF\" != \"main\" ]"`. Vercel skips the build when the command exits 0, which happens for every branch except `main`. Correct.
- `vercel.json:8-13` `git.deploymentEnabled: {"**": false, "main": true}`: Git-triggered deployments are turned off for every branch, including names with a slash. Commit `9dd8d1f` (2026-10-23) fixed the earlier `"*"`, which missed `claude/...` branches. ARCHITECTURE.md records that those earlier previews failed to build without the database, so they should not be serving anything. I could not verify this from outside.
- The deploy-hook rebuilds (`.github/workflows/daily-refresh.yml:284-290`, also `live-refresh.yml:134-140`, `matchup-reads.yml:102-108`, `notes-facts.yml:127-...`) use the `VERCEL_DEPLOY_HOOK` secret. They build `main`, so they become production deployments, not previews.
- A guessed branch URL, `https://cs2faceoffanalytics-git-main-averagenftenjoyer.vercel.app/`, returned `404 X-Vercel-Error: DEPLOYMENT_NOT_FOUND`. That only proves my guess of the URL was wrong: the real team slug is unknown, and `*.vercel.app` names belong to Vercel, so nobody can take them over.
- **Not verifiable from outside:** every production build also gets its own permanent URL (`cs2faceoffanalytics-<hash>-<team>.vercel.app`). Whether old builds are public depends on the project's **Deployment Protection** setting. With "Standard Protection" they require a Vercel login. With "None" or "(Legacy) Pre-Production", every old build stays public forever. This is not a takeover: Vercel owns those names, so no one else can claim them. It is a leak of stale content, such as old Terms or old predictions. Today the page holds no secrets, and the beta data is only served by `/api/edge_api` behind the key (`api/_beta.py`), so the impact is low.
- The repository is private: `GET https://api.github.com/repos/AverageNftEnjoyer/Face-Off` returned 404 without authentication. No GitHub Pages site exists for the account: `https://averagenftenjoyer.github.io/` returned 404. There is no `CNAME` file in the repo.

### What limits the damage even if a subdomain were ever taken over

- The only cookie, `faceoff_tos`, is host-only: `viewer/template.html:6139` sets `path=/; SameSite=Lax` with no `Domain=`, so no subdomain can read or overwrite it.
- The beta key lives in `localStorage` (`faceoff.beta`, ARCHITECTURE.md change log 2026-10-26). Storage is per origin, so a subdomain cannot read it.
- `api/edge_api.py:27,42` sends `Access-Control-Allow-Origin: https://faceoffcs.com` (exact origin, not `*.faceoffcs.com`), so a hijacked subdomain cannot call the beta API with a visitor's browser.
- `api/notes_api.py:171,186` sends `Access-Control-Allow-Origin: *`. That data is public, so this is not a subdomain issue.

### Not safe or not verified

1. **No DMARC, SPF `~all` (soft fail).** Anyone can send mail with `From: anything@faceoffcs.com`. Gmail and Yahoo will often send it to spam, but many receivers deliver soft-fail mail without a DMARC policy. The site sends no email from this domain (the public contact address is `faceoffanalytics@gmail.com`, template Privacy/Terms), so a strict policy breaks nothing. MX points at Porkbun forwarding. I cannot see whether any forwarding address is set up. If none is used, the MX records are just an inbound path for spam.
2. **No CAA record.** Any of the hundreds of public CAs may issue a certificate for faceoffcs.com. CAA is defence in depth against mis-issuance, not a takeover fix on its own.
3. **No DNSSEC.** Porkbun offers it for free. Without it, DNS answers can in theory be spoofed by an on-path or cache-poisoning attacker. That is unlikely for a site this size, and cheap to close.
4. **Registrar.** RDAP shows `client delete prohibited` and `client transfer prohibited`, so the transfer lock is on. Registered 2026-10-21, **expires 2027-10-21**. Auto-renew status, the Porkbun account's 2FA and its recovery email are not visible from outside. Note: an expired domain is the biggest "takeover" of all, because anyone can re-register it and get the whole site and its email.
5. **`www` serves the full page instead of redirecting to the apex.** It is the same project, so there is no takeover risk. But it is a second origin: a separate `localStorage`, so the beta key and Terms acceptance are not shared with the apex. The apex showed a firewall challenge to curl while `www` did not. If that challenge is a deliberate firewall rule, `www` is a way around it. This is outside this item. It is noted here so the headers/firewall item can check it.

## Fix plan

None of this is code in the repo. These are settings in Porkbun and Vercel, so they are listed as steps for Jack, each with a check to verify it. Nothing in this repo needs to change today.

1. **Lock down email spoofing (Porkbun DNS, 5 minutes).**
   - Add TXT `_dmarc.faceoffcs.com` = `v=DMARC1; p=reject; sp=reject; adkim=s; aspf=s; rua=mailto:dmarc@faceoffcs.com` (a Porkbun forward to `faceoffanalytics@gmail.com`; a direct Gmail `rua` gets no reports, see [12-13-owner-steps.md](12-13-owner-steps.md)). Do this only once you have confirmed the domain sends no mail itself. It sends none today: no mail code exists in the repo.
   - Change the SPF to `v=spf1 -all` if no mail is ever sent from `@faceoffcs.com`. If you want to keep Porkbun forwarding, keep the include but end it with `-all`: `v=spf1 include:_spf.porkbun.com -all`.
   - If no `@faceoffcs.com` forwarding address is in use, replace the two MX records with a "null MX" (`MX 0 .`, RFC 7505), which tells the world the domain takes no mail.
   - Verify: `nslookup -type=TXT _dmarc.faceoffcs.com 8.8.8.8` shows the record; `https://www.learndmarc.com/` or `https://mxtoolbox.com/dmarc.aspx` reports "p=reject".
2. **Add CAA records (Porkbun DNS).** `faceoffcs.com CAA 0 issue "letsencrypt.org"` and `faceoffcs.com CAA 0 issuewild "letsencrypt.org"`. Vercel and Porkbun both use Let's Encrypt, per the certificates found above. Optionally add `0 iodef "mailto:faceoffanalytics@gmail.com"`. The CAA lookup for `www` follows its CNAME to Vercel and then climbs back to the apex record, so `www` keeps working. Verify: `curl -s "https://dns.google/resolve?name=faceoffcs.com&type=CAA"` shows the records. Over the next weeks, check that the Vercel Domains page still shows both certificates valid, and that the renewal (due by about 2026-12-20) succeeds.
3. **Turn on DNSSEC (Porkbun: Domain -> DNSSEC -> enable).** Porkbun signs the zone and submits the DS record itself. Verify: `curl -s "https://dns.google/resolve?name=faceoffcs.com&type=DS"` returns a DS record, and `https://dnsviz.net/d/faceoffcs.com/dnssec/` is all green.
4. **Registrar hygiene (Porkbun account).** Turn on auto-renew, and keep a valid card on file. Consider renewing for several years, since the domain now expires 2027-10-21. Keep the transfer lock on (it is). Use 2FA on the Porkbun account (an authenticator app or a security key, not SMS). The recovery email should be one with 2FA too. Do the same for the Vercel and GitHub accounts: whoever owns them can repoint everything. Verify: the Porkbun domain page shows "Auto-Renew: On", and RDAP still shows `client transfer prohibited`.
5. **Vercel Deployment Protection (Vercel -> Project -> Settings -> Deployment Protection).** Set **Standard Protection** with Vercel Authentication. It is free on every plan, and it makes old generated deployment URLs and any stray preview require a Vercel login, while `faceoffcs.com` and `www` stay public. Then open Deployments, filter by "Preview", and delete any old `claude/...` preview deployments that show "Ready". Verify: open any old deployment's `*.vercel.app` URL in a private window and see the Vercel login wall.
6. **Make `www` redirect to the apex (Vercel -> Domains -> `www.faceoffcs.com` -> Redirect to `faceoffcs.com`, 308).** This leaves one origin, one storage and one firewall surface. Verify: `curl -sI https://www.faceoffcs.com/` returns `308` with `location: https://faceoffcs.com/`.
7. **The rule that keeps it "not exposed": remove DNS first, the service second.**
   - When a subdomain is ever retired, delete its DNS record in Porkbun *before* deleting the Vercel project, app or bucket it points at.
   - Never add a wildcard CNAME (`*.faceoffcs.com`) to a hosting provider.
   - A cheap guardrail, if Jack wants one: a scheduled step in `validate.yml` that reads the zone's known hostnames (a short list kept in `checks/`), fetches each one and fails if any returns a provider "not found" fingerprint (`DEPLOYMENT_NOT_FOUND`, "There isn't a GitHub Pages site here", `NoSuchBucket`, "No such app"). It would be stdlib only (`urllib`), with no live values pinned. This is optional: today the zone has two names, so a manual check of the Porkbun DNS page after any change does the same job.

## Future risk

- **Beta / Live Edge on its own subdomain (`beta.`, `edge.`).** Create it as a domain on the *same* Vercel team, so it inherits ownership verification. When the beta ends, delete the DNS record first. Never set cookies with `Domain=.faceoffcs.com`.
- **Accounts and payments.** Session cookies must stay host-only (`__Host-` prefix: `Secure; Path=/`, no `Domain`), so a hijacked subdomain cannot read or plant them. OAuth/Stripe redirect URIs and CORS lists should name exact origins, never `*.faceoffcs.com`. Before any auth email (login links, password reset, receipts) goes out, DMARC must already be at `p=reject`. Use a sending provider (Resend, Postmark, SES) with DKIM on a dedicated subdomain such as `mail.faceoffcs.com`, and add its SPF include and DKIM CNAMEs. Those DKIM CNAMEs point at the provider, so delete them if you ever leave that provider. That is exactly the SubdoMailing pattern.
- **Docs, status, blog or chat on third-party hosts (GitHub Pages, Notion, Statuspage, Intercom, Zendesk...).** Each is a CNAME to someone else's platform, and the classic takeover vector. Keep a list of these CNAMEs in ARCHITECTURE.md (under Automation/hosting). Cancelling any such service must include deleting its DNS record on the same day.
- **Moving DNS to Vercel or Cloudflare later.** Delegate the whole zone, never just a sub-zone with an NS record you might forget. When you switch DNS provider, delete the old zone at Porkbun.
- **HSTS.** The site sends `max-age=63072000` without `includeSubDomains`. Once you are sure every future subdomain will be HTTPS, adding `includeSubDomains` (via `vercel.json` headers) stops downgrade attacks on subdomains. It does not prevent takeovers.

## Sources

- OWASP WSTG, Test for Subdomain Takeover: https://owasp.org/www-project-web-security-testing-guide/latest/4-Web_Application_Security_Testing/02-Configuration_and_Deployment_Management_Testing/10-Test_for_Subdomain_Takeover
- MDN, Subdomain takeovers: https://developer.mozilla.org/en-US/docs/Web/Security/Subdomain_takeovers
- can-i-take-over-xyz (provider fingerprints), Vercel thread: https://github.com/EdOverflow/can-i-take-over-xyz/issues/183
- Guardio Labs, SubdoMailing: https://guard.io/labs/subdomailing-thousands-of-hijacked-major-brand-subdomains-found-bombarding-users-with-millions-a-day-of-malicious-emails
- ZDNet, Microsoft subdomain hijacking: https://www.zdnet.com/article/microsoft-has-a-subdomain-hijacking-problem/
- Vercel, Troubleshooting domains (ownership errors, CAA, A records): https://vercel.com/docs/domains/troubleshooting
- Vercel, Deployment Protection: https://vercel.com/docs/deployment-protection
- Vercel, project configuration (`git.deploymentEnabled`, `ignoreCommand`): https://vercel.com/docs/project-configuration
- RFC 8659 (CAA): https://www.rfc-editor.org/rfc/rfc8659.html ; RFC 7489 (DMARC): https://www.rfc-editor.org/rfc/rfc7489.html ; RFC 7505 (null MX): https://www.rfc-editor.org/rfc/rfc7505.html
- Cert Spotter API: https://sslmate.com/ct_search_api/ ; crt.sh: https://crt.sh/
- Porkbun DNSSEC: https://kb.porkbun.com/article/93-how-to-install-dnssec
