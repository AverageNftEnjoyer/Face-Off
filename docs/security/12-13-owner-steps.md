# Items 12 and 13: owner steps (Porkbun, Vercel, GitHub, Gmail)

Written 2026-10-28 for [12 Account pre-hijacking](12-account-pre-hijacking.md) and
[13 Subdomain takeover](13-subdomain-takeover.md). Everything here is a dashboard change only Jack
can make. Do the steps in order. Each step has the exact value and a check. Menu labels are from
the providers' current docs; if a label differs slightly, look for the nearest match.

2FA on every owner account is already done (item 5). Nothing below repeats it.

The check commands run in Git Bash (`curl`) or in PowerShell / cmd (`nslookup`). A DNS change
shows up within the record's TTL (Porkbun's default is 600 s, so about 10 minutes).

## What the live checks found (2026-10-28)

| What | Found | Verdict |
|---|---|---|
| Registrar | Porkbun. Registered 2026-10-21, **expires 2027-10-21**. Status `client delete prohibited`, `client transfer prohibited` | Locks on. Auto-renew not visible from outside |
| NS | `curitiba`, `maceio`, `fortaleza`, `salvador` `.ns.porkbun.com` | Porkbun DNS |
| `faceoffcs.com` A | `216.198.79.1` (Vercel) | ok |
| `www` CNAME | `2df5840c21255d31.vercel-dns-017.com.` (Vercel, this project) | ok, nothing dangling |
| MX | `10 fwd1.porkbun.com`, `20 fwd2.porkbun.com` | Porkbun email forwarding is switched on |
| SPF (apex TXT) | `v=spf1 include:_spf.porkbun.com ~all` | soft fail: **change** |
| `_dmarc` TXT | does not exist (NXDOMAIN) | **add** |
| CAA | none | **add** |
| DS / DNSKEY | none; RDAP `delegationSigned: false` | DNSSEC off: **turn on, last** |
| Certificates | `faceoffcs.com`: Let's Encrypt YR1; `www`: Let's Encrypt YR2 (both from Vercel, valid to 2027-01-19). CT logs also list a Let's Encrypt `*.faceoffcs.com` certificate (Porkbun's free SSL) | Let's Encrypt is the only CA in use |
| `https://faceoffcs.com/` | `200`, `Server: Vercel`, HSTS 2 years | ok (no bot challenge any more) |
| `https://www.faceoffcs.com/` | `200`, the full page: **a second origin** | fixed in the repo (below) |
| `http://` (both hosts) | `308` to the `https://` URL of the same host | ok |

## What changed in the repo (no action needed, takes effect on the next push)

- **`www` redirects to the apex.** `vercel.json` has a new `redirects` key, nothing else in the
  file changed:

  ```json
  "redirects": [
    {
      "source": "/:path*",
      "has": [{ "type": "host", "value": "www.faceoffcs.com" }],
      "destination": "https://faceoffcs.com/:path*",
      "permanent": true
    }
  ]
  ```

  `permanent: true` is a **308** (keeps the method, so a stray `POST` stays a `POST`). It fires
  only when the request's host is `www.faceoffcs.com`, so requests to `faceoffcs.com` never match
  and it cannot loop. `/api/*` on the apex is untouched (the page calls the API by relative path).
  The destination host is fixed, so it cannot be turned into an open redirect (item 19).
  Vercel never redirects `/.well-known/`, so the `www` certificate still renews. Both deploy paths
  carry it: the Vercel build reads `vercel.json`, and the prebuilt deploy's `vercel build` writes
  it into the routes.

  One visible effect: browser storage belongs to an origin, so a visitor who used `www` sees the
  Agree bar once more on the apex and has to re-follow events and re-enter alert settings or a
  beta key there. Tell any beta tester who opened `www` to paste the key again.

- **Wrong contact address in report 13 fixed.** The public contact in the Terms and Privacy
  Policy is `faceoffanalytics@gmail.com` (`viewer/template.html`, 6 links). Report 13 named
  `faceoffcs@gmail.com` (the address of the 2026-10-22 Terms, changed the next day) in its DMARC
  and CAA values. The ARCHITECTURE.md change-log lines are history and correct as they stand.
- **`docs/security/README.md`**: rows 12 and 13 updated, and the "Before the user system ships"
  table now has every day-one rule of report 12 (verification resets the account, email change,
  entitlements, the auth provider check) and the cookie / subdomain rules of report 13.
- **ARCHITECTURE.md**: change-log line and a short "Domain and DNS" note under Automation (the
  canonical host and the rule for adding or removing a subdomain).

## Checklist

### 1. Porkbun: find out whether email forwarding is used (2 min)

The MX records point at Porkbun forwarding, so steps 3 and 4 depend on this.

1. porkbun.com, log in, **Account > Domain Management**.
2. On the `faceoffcs.com` row, open **Details** and find **Email Forwarding** (or the envelope icon).
3. Note every forward listed (`something@faceoffcs.com -> some inbox`).

- **If any forward is listed, or you want `dmarc@faceoffcs.com` reports (recommended):** keep the MX
  records and follow the "forwarding kept" values below.
- **If none is listed and you never want mail at the domain:** use the "no mail at all" values.

### 2. Porkbun: renewal and locks (3 min)

1. **Domain Management > `faceoffcs.com` > Details > Auto Renew: ON.**
2. **Account > Billing** (or Payment methods): a card that is valid past 2027-10-21 is on file.
3. Optional, recommended: **renew for several years** now (Domain Management, the domain's
   **Renew** action, choose 3 to 5 years). An expired domain is the biggest takeover of all:
   whoever re-registers it gets the site, the mail and every password reset sent to it.
4. Leave **Transfer Lock** on (it is). Porkbun also sets the delete lock; leave it.
5. Check **Account > Settings**: the account email is an inbox with 2FA on.

*Verify:* the Details panel shows Auto Renew on. After a renewal, the new date shows in RDAP:

```
curl -s https://rdap.verisign.com/com/v1/domain/faceoffcs.com | python -c "import sys,json;d=json.load(sys.stdin);print(d['status']);print([e for e in d['events'] if e['eventAction']=='expiration'])"
```

It must still list `client transfer prohibited`.

### 3. Porkbun DNS: stop mail spoofing (5 min)

Where: **Domain Management > `faceoffcs.com` > DNS** (the "DNS" link on the row, "Manage DNS
Records"). Each record: pick the **Type**, put the name in **Host** (blank means the apex), the
value in **Answer**, TTL 600, then **Add**. To change a record, use its pencil icon.

The domain sends no mail today: there is no mail code in the repo, and Gmail is the contact inbox.
So a strict policy breaks nothing.

**a. DMARC (add):**

| Type | Host | Answer |
|---|---|---|
| TXT | `_dmarc` | `v=DMARC1; p=reject; sp=reject; adkim=s; aspf=s; rua=mailto:dmarc@faceoffcs.com` |

Then add a Porkbun **email forward** `dmarc@faceoffcs.com -> faceoffanalytics@gmail.com` (the
public contact address in the Terms and Privacy Policy).

Why not `rua=mailto:faceoffanalytics@gmail.com` directly: a report address on another domain
needs that domain's permission record (RFC 7489, section 7.1), and `gmail.com` publishes none
(`faceoffcs.com._report._dmarc.gmail.com` does not exist; checked 2026-10-28). Google, Microsoft
and Yahoo then send no reports at all. The policy still works either way: if you would rather not
forward, use the direct Gmail address and expect no reports.

**b. SPF (edit the existing apex TXT, do not add a second one):**

| Forwarding kept | No mail at all |
|---|---|
| `v=spf1 include:_spf.porkbun.com -all` | `v=spf1 -all` |

Only `~all` changes to `-all`. Two `v=spf1` records would break SPF, so edit the one that exists.

**c. MX:**

- **Forwarding kept:** leave `fwd1` / `fwd2` as they are.
- **No mail at all:** delete both MX records and add a "null MX" (RFC 7505): Type `MX`, Host blank,
  Priority `0`, Answer `.`. If Porkbun refuses a bare `.`, deleting both MX records is enough.

*Verify (after about 10 minutes):*

```
nslookup -type=TXT _dmarc.faceoffcs.com 8.8.8.8
nslookup -type=TXT faceoffcs.com 8.8.8.8
nslookup -type=MX faceoffcs.com 8.8.8.8
```

The first shows the `v=DMARC1; p=reject...` text, the second exactly one `v=spf1 ... -all`. Then
https://mxtoolbox.com/dmarc.aspx with `faceoffcs.com` reports "p=reject". If forwarding is kept,
send a test mail from another account to `dmarc@faceoffcs.com` and check that it reaches Gmail.

### 4. Porkbun DNS: CAA, only Let's Encrypt may issue (3 min)

Vercel issues the site's certificates with Let's Encrypt (live certificates: YR1 and YR2), and
Vercel's docs say to authorise exactly `letsencrypt.org`. Porkbun's free wildcard certificate is
Let's Encrypt too.

| Type | Host | Answer |
|---|---|---|
| CAA | (blank) | `0 issue "letsencrypt.org"` |
| CAA | (blank) | `0 issuewild "letsencrypt.org"` |
| CAA | (blank) | `0 iodef "mailto:faceoffanalytics@gmail.com"` |

If Porkbun's form splits the CAA value into fields, use flag `0`, tag `issue` / `issuewild` /
`iodef`, value `letsencrypt.org` (or the mailto). Never put a CAA record on `www`: it is a CNAME,
and a CAA lookup for `www` follows the CNAME to Vercel and then falls back to the apex record.

*Verify:*

```
curl -s "https://dns.google/resolve?name=faceoffcs.com&type=CAA"
```

shows the three records. Then https://letsdebug.net with `faceoffcs.com` and with
`www.faceoffcs.com` (method HTTP-01) reports no problem. In Vercel **Project > Settings > Domains**
both domains stay "Valid Configuration". The certificates expire 2027-01-19 and Vercel renews them
before that: glance at the Domains page in late December to see the new dates. If Porkbun's own wildcard
certificate ever fails to renew, nothing breaks: the site uses Vercel's certificates.

### 5. Porkbun: DNSSEC (2 min, do it last, after 3 and 4 check out)

Safe with this set-up: Porkbun signs its own zone, and the records that point at Vercel are an
`A` record and a CNAME into Vercel's own zone. Vercel's HTTP-01 certificate checks keep working
on a correctly signed zone. The one risk is a broken signature (Let's Encrypt and validating
resolvers then fail), so check straight away.

1. **Domain Management > `faceoffcs.com` > Details > Porkbun DNSSEC**: switch the toggle on.
   (Porkbun KB 216, "How to enable Porkbun's Cloudflare DNSSEC". If it errors, delete any
   existing record under **Registry DNSSEC** and try again.)

*Verify (within an hour):*

```
curl -s "https://dns.google/resolve?name=faceoffcs.com&type=DS"
curl -s "https://dns.google/resolve?name=faceoffcs.com&type=A"
```

The first returns a DS record. The second shows `"AD":true` and the A record `216.198.79.1`.
https://dnsviz.net/d/faceoffcs.com/dnssec/ shows no red errors, and the site opens.
If anything is red, switch the toggle off at once; validating resolvers may take up to a day
(the `.com` DS TTL) to recover.

### 6. Vercel: domains, protection, old deployments (5 min)

1. **Project > Settings > Domains.** Leave `faceoffcs.com` and `www.faceoffcs.com` both connected
   to **Production**. The `www` redirect is in `vercel.json` now.
   - **Never set `faceoffcs.com` to redirect to `www`** here: with the repo redirect that would
     loop.
   - Setting `www` to "Redirect to faceoffcs.com (308)" here as well is allowed (the dashboard
     redirect fires first, same result). It is not needed.
   - Remove any domain on the list you do not recognise. Keep `cs2faceoffanalytics.vercel.app`
     (it redirects to the apex).
2. **Project > Settings > Deployment Protection**: **Vercel Authentication** on, scope
   **Standard Protection** (free on Hobby), **Save**. Then every old deployment URL
   (`cs2faceoffanalytics-<hash>-....vercel.app`) and any preview needs a Vercel login, while
   `faceoffcs.com` stays public. Nothing in the repo calls a generated `*.vercel.app` URL, so
   nothing breaks.
3. **Project > Deployments**: filter **Environment: Preview**. Delete every preview deployment
   (`...` menu > **Delete**); previews are switched off in `vercel.json`, so none should be new.
   Old production deployments can stay (they are now behind the login wall, and they are the
   instant-rollback targets).

*Verify:* open one old deployment's own URL (Deployments > any older entry > Visit) in a private
window: it shows the Vercel login page. `https://faceoffcs.com/` still opens without one.

### 7. After the push: confirm the www redirect (1 min)

```
curl -sI https://www.faceoffcs.com/some/path
curl -sI "https://www.faceoffcs.com/?x=1"
curl -sI https://faceoffcs.com/
```

1. `HTTP/2 308` with `location: https://faceoffcs.com/some/path`.
2. `308` to `https://faceoffcs.com/?x=1` (Vercel keeps the query string).
3. `200` with no `location` (no loop).

In a browser, `https://www.faceoffcs.com/` lands on `https://faceoffcs.com/`, and the Live Edge
tab still loads with a beta key.

### 8. Item 12: accounts Jack owns (10 min, no code)

1. **Old contact inbox `faceoffcs@gmail.com`.** It was in the Terms for one day (2026-10-22).
   If it is yours: 2FA on and recovery details current. If you never made it, consider creating
   it yourself and locking it with 2FA, so nobody can pose as Face-Off with it.
2. **Claim before an attacker does.** Before Face-Off uses any new service (Stripe, an email
   sender such as Resend or Postmark, a paid data feed, an LLM console, Cloudflare), sign up
   yourself first, with 2FA from the first minute. If sign-up says "an account with this email
   already exists" and you never made one: reset the password, then check linked logins, API keys,
   team members and sessions and sign everything out; or have support delete it.
3. **Keep a list** (password-manager note) of every Face-Off service: the address used and its
   2FA state. Today: Gmail (both inboxes), Apple ID, GitHub, Vercel, Neon, Porkbun, OpenAI,
   Polymarket, Discord if the alerts server is yours.
4. **On each root account, once:** check the attached login methods (Google, GitHub, Apple, second
   email, phone) and remove any you don't recognise; "sign out of all other sessions".
   GitHub: Settings > Password and authentication, and Settings > Sessions. Vercel: Account
   Settings > Authentication. Neon: Account settings.

### 9. Item 12: commit email (2 min, optional while the repo is private)

142 commits carry your personal `me.com` address as author. While the repo is private only people
and apps with read access see it, so the risk today is small. It becomes public, for good, if the
repo is ever made public. It is also a login identifier on other services. Fix it for future
commits; **do not rewrite history** (it would change every commit id).

1. GitHub **Settings > Emails**: tick **Keep my email addresses private** and **Block command line
   pushes that expose my email**.
2. In a terminal:

   ```
   git config --global user.email "177697678+AverageNftEnjoyer@users.noreply.github.com"
   ```

   (`177697678` is your GitHub account id from the public API; the same address is shown under
   Settings > Emails.) Use `git -C D:\Face-Off config user.email ...` instead to change only this
   repo.
3. Verify after the next commit: `git log -1 --format=%ae` prints the noreply address.

Note: with the block on, GitHub refuses a push whose new commits carry the `me.com` address. So
change the git address (step 2) before you make the commits of the next push. If a push is
refused, re-author the unpushed commit with `git commit --amend --reset-author --no-edit`.

## Done when

- `_dmarc` shows `p=reject`, SPF ends `-all`, three CAA records, a DS record and a clean DNSViz.
- Porkbun shows Auto Renew on; RDAP still lists both locks.
- Vercel: Standard Protection on, no preview deployments, both domains valid.
- After the push, `www` answers `308` to the apex with the path.
- The service list exists, and new commits use the noreply address.
