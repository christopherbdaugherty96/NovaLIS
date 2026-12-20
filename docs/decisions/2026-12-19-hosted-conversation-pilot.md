# Hosted conversation pilot — offline preparation

Date: 2026-12-19

Status: Owner-approved offline engineering scope; live provider use remains on HOLD

Base revision: `9259ded964a8aa5e8e9a91e6a5e5188d68da99d9`

## Decision

Prepare a narrow, default-off hosted conversation pilot using fictional, source-labeled
material. Reuse Nova's existing hosted transport, Governor, disclosure controls, durable
attempt accounting, and execution receipts. The purpose is to measure ordinary conversation
routing and context recovery without running a local model or sending an API request.

This approval does not authorize real credentials, external provider requests, personal
data transmission, production activation, a new capability, or distribution. The B0,
desktop, Data-Out, and release HOLDs remain unchanged. The existing $0.61 ceiling and
two-attempt limit remain in force.

## Offline acceptance scenario

Use one normal WebSocket conversation with a controlled fictional news fixture:

1. Display two source-labeled fictional headlines from a fixture at the governed
   news-result boundary.
2. Ask about story 2 and require the answer to stay with its visible source and facts.
3. Ask an unrelated photosynthesis question and require that stale news context not
   determine the science answer.
4. Return explicitly to story 2 and require the same story/source identity, with no
   invented current-news claim. An honest clarification is safe, but is not a context
   recovery pass.

Record routing, story identity, source fidelity, topic switching, context recovery,
latency, and failures separately when each is exercised. A mocked model response is
evidence about Nova's routing and context plumbing, not evidence of hosted-model
reasoning quality.

## Attempt accounting and current limitation

`ProviderUsageStore` counts each provider request as one durable pilot attempt. Four
model-backed turns need four attempts and therefore exceed the unchanged two-attempt
limit. Do not batch turns into one request, reset the ledger, or call a scripted
transcript live continuity proof.

Offline WebSocket routing/context tests and the existing two-request mocked hosted
transport tests are separate evidence. The current `synthetic_hosted_chat` route bypasses
normal conversation history, so its two Cedar calls alone do not establish contextual
continuity. A future live design could use two deterministic local turns followed by at
most two explicitly approved hosted turns, but that route and its exact outbound
payloads have not been authorized or verified. Full four-call hosted conversation
acceptance is blocked by the current attempt limit.

The candidate two-attempt live shape is explicit:

| User turn | Proposed response path | Provider attempts |
| --- | --- | ---: |
| Load the two fictional headlines | Local governed news fixture | 0 |
| Ask what story 2 says | Local answer from that visible source | 0 |
| Ask for a one-sentence photosynthesis explanation | Fixed fictional hosted request, if separately approved | 1 |
| Return to story 2 and ask what its source says | Fixed, source-bound hosted request, if separately approved | 1 |

The final outbound request must be constructed from validated session state and the
approved fictional source; it must not take arbitrary WebSocket text as provider
input. This table is a design candidate, not an installed hosted routing path or an
approved Data-Out grant. If either local turn requires a provider request, the
four-turn scenario cannot fit this pilot's current attempt limit.

## Security and activation review

- The existing synthetic pilot is default-off and is not composed by production startup.
- Its proposed contract pins `gpt-5.4-mini-2026-03-17`, `store: false`, 64 output tokens,
  exact server-built payload checks, and an isolated credential. These controls do not
  authorize arbitrary user text or session context to leave the laptop.
- Any later hosted conversation request needs a reviewed Data-Out classification and
  grant for its exact caller, purpose, destination, categories, and payload. Denial must
  occur before DNS or HTTP. Missing or changed credentials, an altered request,
  exhausted budget, and uncertain prior attempts must fail closed with truthful receipts.
- Live provider testing requires a separate owner decision. The Windows power-loss
  runbook is a review draft with twelve unverified interruption cases; its proposed
  live-use gate must be resolved in that review.

No API key, provider request, spending, model change, or production configuration is
part of this offline preparation.

## Offline result on the candidate branch

The normal WebSocket fixture reproduced a specific miss: after an unrelated science
question, `Back to story 2: what did the source actually say?` fell through to general
chat. A narrow correction now resolves that explicit return against the retained
source-labeled story. The four-turn test verifies this path with one mocked local
model response for the science turn. It does not invoke the hosted provider or
establish live model quality.

The existing mocked hosted-transport tests separately verify two exact requests,
durable accounting, denial of a third request, and fail-closed outcomes. They do not
share the normal chat timeline. The offline results therefore remain two distinct
pieces of evidence; an integrated hosted conversation and its exact outbound
payloads remain unverified. The owner must review those payloads and the two-call
scenario before any live test authorization.
