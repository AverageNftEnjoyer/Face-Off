# Rotating a secret

What to do when a secret may have leaked (pasted in a chat or an issue, shown in a log or a
screenshot, on a lost machine), and every 6 to 12 months anyway. Each entry says where the secret is
made, every place it is pasted, and how to check the new one works. Never paste a secret into a chat,
an issue or a commit; `checks/secret_scan.py` refuses commits that hold one (docs/security/02).

Order when several leak at once: email and account passwords first (they reset everything else),
then the database owner, then the rest.

## Database logins (Neon)

Three logins (docs/security/06-open-database.md); rotating one never needs the others.

| Login | Where it is used | Make a new password | Then |
|---|---|---|---|
| Reader `faceoff_build_reader` | Vercel `DATABASE_URL`; GitHub `DATABASE_URL_READ` | `python db/roles.py url reader --out .env.reader` | `python db/roles.py check reader --env .env.reader` prints OK; paste into **both** places (Vercel: Production, Sensitive); redeploy on Vercel and check it is Ready; delete `.env.reader` |
| Writer `faceoff_writer` | GitHub `DATABASE_URL` | `python db/roles.py url writer --out .env.writer` | `check writer` prints OK; paste into GitHub `DATABASE_URL`; run the daily refresh by hand and check it is green; delete `.env.writer` |
| Owner `neondb_owner` | local `.env`; GitHub `DATABASE_URL_ADMIN` | Neon console: Roles, `neondb_owner`, Reset password | put the new URL in `.env` (the `DATABASE_URL=` line) and GitHub `DATABASE_URL_ADMIN`; `python db/migrate.py --status` connects |

`db/roles.py url` changes the password at once: the old one stops working immediately, so paste the
new one everywhere in the same sitting. To shut a login off without a new password:
`python db/roles.py off reader|writer`.

## OpenAI API key (`OPENAI_API_KEY`)

Used by GitHub workflows only (daily-refresh, notes-facts, matchup-reads: the notes facts and the AI
reads); never in the page.

1. platform.openai.com, the Face-Off project, API keys: create a new key (restricted to the models in
   `collectors/notes_fetch.py` `PRICES` if the project allows it).
2. GitHub, Settings, Secrets and variables, Actions: update `OPENAI_API_KEY`.
3. Run the `Notes facts` workflow by hand; it is green and its summary shows calls made.
4. Revoke the old key in the OpenAI dashboard.
5. Check the project still has its hard monthly limit (docs/security/08-sms-pumping.md).

## Vercel deploy hook (`VERCEL_DEPLOY_HOOK`)

Anyone with the URL can start a deploy (not change the site, but use build minutes).

1. Vercel, the project, Settings, Git, Deploy Hooks: delete the hook, create a new one for `main`.
2. GitHub secret `VERCEL_DEPLOY_HOOK`: paste the new URL.
3. Run the live refresh by hand; a new deployment appears in Vercel.

## Vercel token (`VERCEL_TOKEN`, if the build-once deploy is set up)

See docs/research/build-once-2026-10-27.md for where it is used. Vercel, Account Settings, Tokens:
create a new token with the narrowest scope and an expiry, update the GitHub secret, run a refresh
that deploys, then delete the old token.

## Beta keys (`FACEOFF_BETA_KEYS`)

The beta key system is temporary (replaced by the user system), so keys have no expiry.

- One tester's key leaked: remove that `label:hash` entry from `FACEOFF_BETA_KEYS` in Vercel
  (Environment Variables), redeploy, then `python api/_beta.py new LABEL` and send the tester the new
  key (and keep their 18+ / Terms confirmation, docs/security/04).
- `python api/_beta.py list` (with the variable in the shell) shows which labels are live.

## GitHub token (`GITHUB_TOKEN`)

Made by GitHub for each run and gone when it ends; read-only unless a workflow's `permissions:` asks
for more. Nothing to rotate. A personal `gh` login on this machine: `gh auth refresh` or `gh auth
logout` / `login`.

## Discord webhooks

Each visitor's own webhook lives encrypted in their browser; the site holds none. A visitor rotates
theirs in Discord (Server Settings, Integrations, Webhooks) and pastes the new URL in the site's
alert settings.

## After any rotation

- `python checks/secret_scan.py` (no secret in the repo).
- Note the date and what was rotated in this file's log below (no values).

## Log

| Date | Secret | Why |
|---|---|---|
| 2026-10-26 | First beta key | It was pasted in a chat (docs/HANDOFF.md) |
