# Terms of Service and Privacy Policy for model-vs-market comparisons

**Status: APPLIED 2026-10-26 by the owner's decision. Lawyer review dropped by the owner the same
day (no outside users or payments yet); the questions below are kept as research notes.
Not legal advice.** Written by an AI assistant. The owner decided (2026-10-26) to apply the
changes to the live site before counsel's review, with the beta limited to invited testers, and
to have his lawyers review the result later. The live text is `#tosDlg` and `#privDlg` in
`viewer/template.html` (both effective October 26, 2026; `TOS_VERSION` "2026-10-26", so every
visitor accepts the new Terms again). The starting draft is kept below; the live text is the
authority. "Research and open questions" lists what counsel should check.

## What was applied (2026-11-02): the public Market tab

Owner decision (Jack, 2026-11-02): Polymarket prices and the model comparison are shown to every
visitor in a matchup's Market tab (`g-market-tab.md`), served by the live engine at
live.faceoffcs.com (`d-engine.md`). Both documents effective November 2, 2026; `TOS_VERSION`
"2026-11-02".

- **Polymarket's Terms of Use: still not read.** polymarket.com is not reachable from the build
  sandbox and docs.polymarket.com has no legal text. Jack decided to show the data publicly anyway,
  relying on the public, keyless Gamma / CLOB API. This is an **owner decision, not a confirmed
  permission**. The Terms give attribution ("Prices from Polymarket") and say Faceoff is not
  affiliated; they claim no licence or permission. Open question for any later legal review:
  whether Polymarket's terms allow redisplay, and whether showing the prices publicly (not only to
  invited testers) raises the advertising / touting questions below.
- **Terms:** Section 3 (Market Data and Model Comparisons are for adults); Section 5 rewritten (what
  the Market tab shows, to everyone; still never accepting, placing, routing, brokering or settling
  wagers, trades or orders; no trade buttons, affiliate links or pre-filled orders; a source link only
  names the source; adults only, 18 or the local wagering / prediction-market age; information, not
  advice; the market beat the model on past matches, so a gap is not a signal; do your own research;
  restrictions, Polymarket's international platform close-only in the US, UK and others;
  responsible-gambling help kept); Section 5A (Beta Features stay for future gated features; the Market
  tab is not one); Section 6 (refresh, stale marks, fee-adjusted prices may differ); Section 11
  (attribution, not affiliated, not responsible for our comparisons); Section 23 (Market Data and Model
  Comparisons may be limited by location).
- **Privacy:** Section 1 (the browser calls live.faceoffcs.com when a Market tab is open); Section 2
  (the live price server on AWS Lightsail: when the browser calls it, what a request carries, no
  cookie, key, identifier or referrer, the IP in memory for about two minutes for rate limits, no log
  of visitors; Market Data recorded by our systems); Section 4 (the Polymarket event link); Section 6
  (Amazon Web Services as a provider); Section 8 (retention: two minutes in memory, a 14-day system
  log without visitor data); Section 12 (legitimate interest for the rate-limit IP).

## What was applied (2026-10-26)

- **Terms:** Section 2 adds "Market Data", "Model Comparison", "Beta Features" and "Beta Key";
  Section 3 points to the beta age rule; Section 5 rewritten (analytics, and Model Comparisons for
  invited testers only; never accepting, placing, routing, brokering or settling any wager, trade or
  order, never holding money or sending anyone to a place to trade; a comparison is information for
  review, not advice; markets restricted and disputed by location, Polymarket's international
  platform closed to new positions from the US, UK and many other countries per its own
  documentation); new Section 5A Beta Features (invitation only, unfinished, personal keys,
  revocable, age 18 and the local wagering / prediction-market age, whichever is higher, and only
  where lawful); Section 6 adds Market Data accuracy; Section 11 adds Polymarket as the source and
  trademark, no affiliation; Section 23 lets us limit or block beta features by location.
- **Privacy:** Section 1 notes the one exception to "keys stay in your browser" (a Beta Key is sent
  with beta requests; only a one-way hash of each issued key is kept); Section 2 adds "Beta access"
  (the hash and an owner-chosen label, checked per request, the key not recorded by our code) and
  "Market Data" (fetched by our systems from Polymarket's public data, nothing about visitors);
  Section 3 adds the `faceoff.beta` browser storage and its removal; Section 5 adds checking and
  revoking beta access; Section 8 keeps a key's hash and label until the beta ends or it is
  revoked; Section 12 gives the legal basis (legitimate interest in limiting the beta to invitees).

## Research and open questions (2026-10-26, for counsel)

- **Polymarket in the US.** Polymarket US runs as a CFTC-regulated exchange (amended order November
  2025) and controls state availability by contract category; sports contracts are contested:
  cease-and-desist letters from several states (Missouri, Tennessee, Connecticut and others), mixed
  court rulings (the Third Circuit for the platforms in New Jersey, April 2026; a Nevada ruling for
  the state, on appeal to the Ninth Circuit), the CFTC suing Arizona, Connecticut and Illinois
  (April 2026), and a Senate bill to ban sports event contracts. The markets Faceoff maps are on
  Polymarket's international platform (`gamma-api.polymarket.com`), which its own documentation lists
  as close-only (no new positions) for the US, UK, France, Germany, Australia, Poland and others.
  Question: does showing those prices, or a model-vs-market gap, to an invited tester in such a place
  raise any issue (gambling advertising, touting, facilitation)?
- **Polymarket's own Terms of Use** could not be read (the page renders by script), and no published
  rule on displaying or redistributing its public market data was found; the Polymarket US
  participant agreement treats its exchange data as proprietary. Question: may Faceoff show
  Polymarket prices to invited testers, and with what attribution? Section 11 attributes the source
  and disclaims affiliation.
- **Tipster / touting laws:** no specific US state statute on publishing picks was found in this
  research; the state patchwork after Murphy v. NCAA is the open risk. The beta is free and
  invitation-only, and the Terms say it is not advice.
- **Browser storage:** EU and UK rules require consent before storing information on a device unless
  it is strictly necessary for a service the user explicitly requested; an access key the user enters
  for the beta they asked for is the standard example of that exemption. Counsel to confirm for EU
  and UK testers.
- **Age:** Section 5A sets 18 and the local wagering / prediction-market age, whichever is higher, by
  statement only (no verification). Question: is a statement enough for an invitation-only beta?
- Sources read: Stateline (2026-03-06), NCSL, CBS Sports and lines.com state guides, Finance Magnates,
  Polymarket's documentation (geographic restrictions, rate limits), Axios (2025-07-21), the Polymarket
  US rulebook and participant agreement, ePrivacy guidance (Article 29 Working Party Opinion 04/2012).

## Why the Terms must change

Section 5 today says the Service "provides statistics, ratings and model estimates about
Counter-Strike 2 matches, and nothing more. It does not offer or facilitate wagering of any
kind." A view that shows the model's probability beside a prediction market's price, and
flags where they differ by more than the model's measured uncertainty, is a comparison with
a wagering or trading market. Whether that is "facilitating wagering" is the question for
counsel; the current wording cannot stay as it is either way, or the feature would contradict
the Terms. Restricting the view to beta testers limits who sees it; it does not change what
it is.

## Starting draft (superseded by the live text)

### Section 2, Definitions (additions)

> "Market Data" means prices, quotes, order book figures, volumes and similar information
> about a third-party prediction market or exchange (for example Polymarket), shown on the
> Service as received from that third party.
>
> "Model Comparison" means any Content that shows a Faceoff model estimate beside Market
> Data, or a figure derived from both, such as a difference, a gap measured against the
> model's uncertainty, or an alert that such a gap exists.
>
> "Beta Features" means features we make available only to people we have invited and
> given a beta key. A beta key is personal to the person we gave it to.

### Section 5, rewritten: Analytics only; your use of the information

> The Service is an analytics site. It provides statistics, ratings, model estimates and,
> for invited beta testers only, Model Comparisons about Counter-Strike 2 matches. It does
> not accept, place, route, broker or settle any wager, trade or order; it has no account
> with, and is not affiliated with, endorsed by or paid by, any prediction market,
> exchange, sportsbook or other gambling or trading operator; and it does not hold, receive
> or move anyone's money.
>
> A Model Comparison, including any alert, is information for review. It is not advice, a
> recommendation, a tip, a signal to trade or wager, or a statement that any outcome,
> price or profit is likely. A gap between a model estimate and a market price can come
> from an error in our model or data, from stale, thin or mis-matched Market Data, or from
> information the market has and we do not. Our models have no track record you may rely
> on: any statistics we show about their past performance describe the past only.
>
> What you do with the information on the Service is your own decision and your own
> responsibility. To the fullest extent permitted by law, Faceoff is not liable for any
> loss, damage, cost or other consequence that results from how you use or rely on the
> Content, including any decision to wager, trade or take part in any contest, whether or
> not that decision was based on the Content. Wagering and trading on prediction markets
> are restricted or prohibited in many places, and may be limited by age; you are
> responsible for knowing and complying with the laws and the market's own terms that
> apply to you, and you must not use the Service where doing so would break them.
>
> If gambling is causing harm to you or someone you know, free and confidential help is
> available at 1-800-GAMBLER (U.S.) and ncpgambling.org.

### New Section 5A: Beta Features

> Beta Features are unfinished, may be wrong, may change or stop at any time without
> notice, and are offered only to people we invite. A beta key is personal: do not share
> it, publish it or let anyone else use it. We may withdraw any beta key at any time, for
> any reason. Everything in these Terms that applies to Content applies to Beta Features,
> including Sections 5, 6, 17, 18 and 19.

### Section 6, Data, sources and accuracy (addition)

> Market Data comes from third parties as they publish it and may be delayed, incomplete,
> thin (few or small orders), mis-matched to the wrong match or market, or wrong. We label
> Market Data we consider stale or thin, but we do not guarantee that a price shown was
> available, or available in any size, at any time.

### Section 11, Third-party data, licenses and trademarks (addition)

> Names of prediction markets and exchanges, such as Polymarket, are trademarks of their
> owners and are used only to identify the source of Market Data. Their use does not imply
> any affiliation with or endorsement by them, or theirs of us.

### Section 23, Users outside the United States (addition)

> Model Comparisons are offered only where the law allows them. We may limit or block them
> by location.

## Questions for counsel (to answer before the gate)

1. Does showing a model-vs-market gap, or an alert that one exists, to invited users count
   as "facilitating wagering", gambling advice, touting or a tipping service in the
   jurisdictions the site reaches, US states included?
2. Does it matter whether the market is a CFTC-regulated venue, an offshore one, or one
   that blocks US users? Which markets may the site show at all?
3. Is an age floor needed for Beta Features (18 or 21), and does it need verification or
   only a statement?
4. Is geo-restriction needed (Section 23 draft), and is an IP-based block enough?
5. Do the market's API terms allow displaying its prices on a third-party site, and with
   what attribution?
6. Does the existing arbitration and liability language (Sections 17 to 21) cover Model
   Comparisons as written, or does it need its own wording?
7. Is "beta, invited, personal key" enough to limit the audience, or does the law look at
   what is shown regardless of who sees it?

## Privacy Policy changes this will need (not part of this draft)

When the beta view ships (Sub-prompt G), the Privacy Policy must say: a beta key is stored
in the visitor's browser (name the storage key) and sent with requests to the beta
endpoints; the server keeps only a hash of each issued key, labelled by the owner; Market
Data is fetched by our server from the market's public API and no visitor data is sent to
the market. Update Sections 2 to 7 and the dates in the same change as the code.
