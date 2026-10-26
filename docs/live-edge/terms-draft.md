# DRAFT: Terms of Service changes for model-vs-market comparisons

**Status: draft for the owner and legal counsel. Not applied, not published, not legal
advice.** Written by an AI assistant from the current Terms (`#tosDlg` in
`viewer/template.html`, effective October 22, 2026) and the Live Edge plan. It describes the
feature as planned. Nothing here may go live before counsel has reviewed it, the owner has
approved it, and the Terms gate of the plan is passed. Applying it means: replace the text in
`#tosDlg`, set the Effective and Last updated dates, and bump `TOS_VERSION` so every visitor
accepts again (CLAUDE.md, "Keep the Privacy Policy and Terms current").

## Why the Terms must change

Section 5 today says the Service "provides statistics, ratings and model estimates about
Counter-Strike 2 matches, and nothing more. It does not offer or facilitate wagering of any
kind." A view that shows the model's probability beside a prediction market's price, and
flags where they differ by more than the model's measured uncertainty, is a comparison with
a wagering or trading market. Whether that is "facilitating wagering" is the question for
counsel; the current wording cannot stay as it is either way, or the feature would contradict
the Terms. Restricting the view to beta testers limits who sees it; it does not change what
it is.

## Proposed text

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
