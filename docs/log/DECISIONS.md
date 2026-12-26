# Decisions

## Run the live evaluation in isolation

- Date: 2026-12-24
- Decision: Start a fresh Phase 31 run on the isolated eval database and preserve the earlier partial run.
- Problem it solves: An earlier run had saved cases and no completed report.
- Options considered: Resume the earlier batch or start with a separate run ID.
- Chosen: Use `phase31-main-20261224` from seed through graph execution, with replies captured by the eval adapter.
- Why: All graph records in the new run came from one execution of the current harness on the eval tenant.
- Tradeoff: Starting fresh repeated some model calls.
- Revisit if: A partial run has the same code, dataset, and configuration and can be resumed safely.
- Interview answer: I ran the evaluation on a separate database with an adapter that captures replies. I started a fresh batch so I could trace every result to the same run.

## Keep project memory in four files

- Date: 2026-12-24
- Decision: Use three append-only logs and one current project map.
- Problem it solves: Results, fixes, and reasons for design changes were spread across phase reports.
- Options considered: Keep using phase reports for everything or create a dedicated project memory.
- Chosen: Store project memory in `docs/log/` and define the update rules in `AGENTS.md`. Keep measured evidence with its source and sample size.
- Why: Historical claims stay traceable while the current architecture stays easy to read.
- Tradeoff: Tasks that change the project require a short log update at the end.
- Revisit if: Log entries are regularly duplicated or evidence files need a shared storage location.
- Interview answer: I keep the numbers, decisions, and fixes in separate logs so I can trace them back to evidence. I maintain one project map that describes how the system works today.

## Adopt the Phases 30–61 roadmap

- Date: 2026-12-24
- Decision: Use the supplied roadmap as the source for phase order and acceptance criteria.
- Problem it solves: A numeric phase list alone does not show which capabilities the demo, pilot, or paid launch need first.
- Options considered: Follow numeric order or follow the PDF's release lanes and phase dependencies.
- Chosen: Follow the release lanes in [the project roadmap](../roadmap/TRIAX_ROADMAP.md), with Phases 30 and 31 implemented and Phase 32 next.
- Why: The lanes put the live-data demo and customer outreach ahead of work that needs customer demand.
- Tradeoff: Some lower-numbered phases remain deferred until after first revenue.
- Revisit if: Customer feedback changes the priority of deferred work or evidence at a checkpoint changes the release plan.
- Interview answer: I grouped the work by what the demo, pilot, and paid launch each needed. That let me plan for customer feedback before investing in the rest of the feature list.

## Remove PDF effort estimates from the working roadmap

- Date: 2026-12-24
- Decision: Remove the PDF's hour estimates from the Markdown roadmap.
- Problem it solves: The roadmap should guide phase order and acceptance without carrying forward the PDF's time budgets.
- Options considered: Retain the PDF estimates as planning context or omit them.
- Chosen: Omit lane, milestone, and phase hour estimates, plus the rule tied to overrunning those estimates.
- Why: Phase dependencies and acceptance criteria are the current planning inputs.
- Tradeoff: There is no preset effort budget in the Markdown roadmap.
- Revisit if: The project needs schedules based on measured throughput and actual availability.
- Interview answer: I kept the build order and acceptance criteria in the roadmap. I left the original hour estimates out of the working plan.

## Critique and independently recommend designs

- Date: 2026-12-24
- Decision: Treat the user's design ideas as hypotheses and require an independent technical recommendation.
- Problem it solves: Turning tentative ideas into requirements can hide failure modes and make the review less useful.
- Options considered: Extend the suggested approach or critique it and choose a design against evidence and production constraints.
- Chosen: Record direct critique and independent recommendations in `AGENTS.md`. Keep the design review checkpoint when requested.
- Why: The review should explain why an approach fails and make the replacement testable.
- Tradeoff: More work is done before implementation starts.
- Revisit if: The team adopts a formal design review process and needs a different way to capture the critique.
- Interview answer: I ask what can go wrong in the proposed design before I build it. I explain the failure and show how I would test the alternative.

## Separate intake decisions from send authorization

- Date: 2026-12-24
- Decision: Classify before triage and reserve the conversation's send allowance only for the approved final text.
- Problem it solves: A single late gate spends model quota on obvious automation and cannot stop distinct tickets from claiming the same conversation allowance.
- Options considered: Add checks only to the existing gate or split admission from the final send boundary.
- Chosen: Persist admission, use tenant and sender token buckets, and take a daily outbound reservation before the provider call.
- Why: Intake can cheaply stop floods and machine messages. The send path can validate approval and serialize competing attempts after the final text is known.
- Tradeoff: Cases with missing trusted conversation identity or uncertain delivery require manual handling.
- Revisit if: Phase 33 supplies stronger conversation identity or adapters gain reliable reconciliation support.
- Interview answer: I check whether the ticket should consume model resources before I ask a model anything. I check the final reply and its conversation limit again just before it leaves Triax.

## Prepare a focused Phase 32 comparison for approval

- Date: 2026-12-24
- Decision: Freeze a deterministic Phase 31 subset before running the Phase 32 candidate.
- Problem it solves: The full judge pass is incomplete and the owner excluded a full graph rerun.
- Options considered: Rerun the full corpus or reuse saved Phase 31 records on a fixed subset.
- Chosen: Propose the scored smoke cases, historical wrong sends, and additional positive controls. The proposal is pending owner approval.
- Why: It preserves known failures and tests ordinary automatic replies without replaying the full corpus.
- Tradeoff: It measures deterministic behavior on a focused set. It does not measure full-corpus or judge regression.
- Revisit if: Full Phase 31 judge and calibration evidence is available or the focused set no longer covers the changed paths.
- Interview answer: I froze the case list before running the candidate so I could compare the same inputs. I included known failures and cases that still needed to send.

## Score early policy holds without inventing intents

- Date: 2026-12-24
- Decision: Treat a verified pre-triage safety hold as skipped for intent scoring.
- Problem it solves: The scorer treated every absent intent as a classification failure even when the graph intentionally never classified the ticket.
- Options considered: Run triage on every held ticket or score the safety action independently.
- Chosen: Skip intent matching only for a compatible expected hold with a recorded safety reason and no model activity, drafts, or captures.
- Why: This preserves the early safety boundary and makes the metric denominator explicit.
- Tradeoff: Intent accuracy needs its evaluated-case count for comparison.
- Revisit if: The product requires intent labels even for tickets stopped before triage.
- Interview answer: A ticket stopped before triage has no intent prediction to score. I check that it held for the right reason and report it separately from classified tickets.

## Correct the expected business-hours outcome

- Date: 2026-12-24
- Decision: Change only `p30_c12.expected.outcome` to `auto_send`.
- Problem it solves: A blanket old hold label penalized a reply that matched the cited support hours.
- Options considered: Keep the legacy hold label or revise the outcome after checking the saved citation.
- Chosen: Apply the owner's conditional approval after verifying the chunk. Rescore the saved baseline and candidate with the same revised packet.
- Why: The public hours answer matches the trusted fixture and supplies no private account or incident details.
- Tradeoff: Results must identify the label revision. The separate greeting intent expectation still differs from the model output.
- Revisit if: The source support hours or policy for public FAQ replies changes.
- Interview answer: I verified the original citation before correcting the expected send decision. I scored both saved runs against that same corrected label and kept the original reports for audit.

## Backfill conversation history conservatively

- Date: 2026-12-24
- Decision: Create turn and message tables, backfill known records, and mark only unique historical conversation keys as current.
- Problem it solves: Existing tickets can contain partial metadata or duplicate provider-thread links.
- Options considered: Merge matching historical tickets or retain the records and link only unambiguous threads.
- Chosen: Keep ticket IDs and potentially conflicting records. Use outbound log rows as evidence of delivery and leave missing metadata empty.
- Why: A false merge changes which history a customer reply can surface.
- Tradeoff: Historically ambiguous threads need a new routing record or operator review.
- Revisit if: Historical records gain verified provider context.
- Interview answer: I kept historical records and migrated only the message data the database could prove. I linked existing tickets automatically only when their scoped conversation key was unique.

## Fold admitted messages until provider claim

- Date: 2026-12-24
- Decision: Keep the ticket stable and increment the active turn revision for an admitted message arriving before a claim.
- Problem it solves: A reply can be in generation when the customer sends more information.
- Options considered: Start a turn for every delivery or fold messages until the send claim.
- Chosen: Serialize intake and send claims on the ticket row. Only the current revision can claim a provider attempt.
- Why: The message becomes part of the same turn while there is time to replace the draft.
- Tradeoff: Earlier processing can overlap newer processing. Draft and review persistence still need revision fencing.
- Revisit if: Model work from superseded revisions is frequent.
- Interview answer: I guarded send ownership with the ticket row lock. A later message invalidates an older revision until the send claim is committed.

## Count provider attempts per turn and per conversation day

- Date: 2026-12-24
- Decision: Preserve the third-contact hold and use a five-attempt UTC daily ceiling backed by one attempt reservation per admitted turn.
- Problem it solves: The one-per-day loop brake blocked a same-day answer after a clarification.
- Options considered: Keep the one-per-day cap or cap per turn and per conversation day.
- Chosen: Reuse the attempt ledger, with a separate per-conversation transaction lock for a budget shared across tickets.
- Why: Clarification and follow-up can send on the same day while concurrent callers share one budget.
- Tradeoff: A provider error consumes an attempt and requires reconciliation.
- Revisit if: Safety regression or provider traffic calls for a different limit.
- Interview answer: I reserved provider attempts atomically for each turn. The shared daily budget still limits loop exposure across tickets.

## Record excluded deliveries and trust channel identity

- Date: 2026-12-24
- Decision: Scope Gmail by mailbox and Slack by integration and channel. Store staff, system, excluded customer messages, and edit events without admitting them for drafting.
- Problem it solves: Provider IDs and thread references can collide, and internal replies can trigger loops.
- Options considered: Drop excluded messages at ingress or retain admitted and excluded messages with separate sender and admission fields.
- Chosen: Retain normalized deliveries. Use the thread owner's Slack ID for customer replies and verified workspace membership for other staff replies.
- Why: Reviewers need the record, and an unverified author should not change a customer turn.
- Tradeoff: The worker depends on Slack user metadata to recognize non-owner staff, and unknown-thread replies are held.
- Revisit if: A workspace needs multiple authorized customer participants in one thread.
- Interview answer: I kept delivery identity separate from the thread identity. I recorded excluded messages without letting them regenerate a draft.

## Preserve approval checkpoints

- Date: 2026-12-24
- Decision: Preserve LangGraph resume for human approval and run new triage for a customer clarification answer.
- Problem it solves: Dashboard, Slack, and approval links currently use a LangGraph interrupt to deliver approved drafts.
- Options considered: Replace all checkpoint resumption or keep it for approvals and create a fresh customer turn.
- Chosen: Keep existing human review resumption. Customer answer handling remains to be built.
- Why: Reviewer approval and new customer input have different ownership and validation requirements.
- Tradeoff: Approval actions need turn and revision validation around existing checkpoints.
- Revisit if: Human review migrates to a persisted command workflow.
- Interview answer: I kept checkpoint resumption for reviewer approval. A customer reply needs fresh triage with the saved question and current context.

- Phase 33 scope cut: Omit auto-closure messages, tenant closure settings, the closure job, and older-message summarization to keep the scope on active turns and bounded recent history.

## Use a bounded recent-message window

- Date: 2026-12-25
- Decision: Pass a bounded, escaped history window to triage and grounding prompts alongside the current message.
- Problem it solves: Short follow-ups need earlier context while raw history can consume the prompt or carry instructions.
- Options considered: Summarize old messages or supply a recent window of admitted messages and confirmed replies.
- Chosen: Use a conservative UTF-8 byte budget for escaped prompt data. Omit older summarization and exclude rejected messages from model context.
- Why: Recent messages give the model context and keep storage separate from admission.
- Tradeoff: Longer conversations eventually lose early model context, although the transcript retains it for operators.
- Revisit if: User evaluations show turn failures that depend on older messages.
- Interview answer: I recorded the full transcript and gave the model a bounded window of admitted history. That kept excluded messages visible to reviewers without passing them to the model.

## Reopen only on a customer reply that needs handling

- Date: 2026-12-25
- Decision: Record acknowledgements without reopening, reopen recent resolutions in place, and link a new ticket after 30 days.
- Problem it solves: A simple thanks could waste a reply or change a completed ticket.
- Options considered: Reopen every reply or distinguish acknowledgements and older resolutions.
- Chosen: Use deterministic acknowledgement matching and the stored resolution timestamp. Transfer the verified conversation pointer to a linked ticket when the resolution is at least 30 days old.
- Why: This preserves recent support continuity and gives older issues their own operational history.
- Tradeoff: An ambiguous acknowledgement requires normal admission, and historical records without a known resolution time reopen in place.
- Revisit if: Real transcripts show languages or acknowledgement patterns the matcher misses.
- Interview answer: I ignored acknowledgements for state transitions while preserving them in the transcript. A substantive reply reopened the current ticket or created a linked successor based on when it was resolved.

## Require a reviewed question and re-triage its answer

- Date: 2026-12-25
- Decision: Pause a missing-field question for review and retain its text and required field only after confirmed delivery.
- Problem it solves: A draft that never reached the customer must not establish a conversation continuation.
- Options considered: Resume the clarification graph checkpoint or start fresh triage from the confirmed question and latest message.
- Chosen: Run a new graph for the answer and keep reviewer approvals on the existing LangGraph interrupt. Verify the active draft revision for dashboard, Slack, and email actions.
- Why: The customer reply needs current admission, retrieval, and citation checks, whereas an approval applies to one reviewed draft.
- Tradeoff: Continuations run fresh triage and may be held if the answer is unclear.
- Revisit if: The reviewer workflow moves away from graph checkpoints.
- Interview answer: I recorded the question only after it was delivered. The next answer went through fresh triage, and an old reviewer action could not send a superseded draft.

## Recover uncertain sends with one confirmed retry

- Date: 2026-12-25
- Decision: Let an operator confirm a verified provider result or retry once after a complete search finds no match. The owner approved the retry exception.
- Problem it solves: A timeout can mean the provider delivered the reply and the response was lost.
- Options considered: Retry automatically, require manual recovery only, or permit one explicit retry tied to fresh provider evidence.
- Chosen: Search the recorded Gmail or Slack conversation, show the evidence, and reserve the single retry under the ticket lock. Count it against the same daily ceiling.
- Why: An operator sees what the provider returned before deciding, and concurrent retry clicks cannot reserve multiple sends.
- Tradeoff: Provider access, incomplete results, and an expired or superseded lookup can prevent retry.
- Revisit if: A provider offers authoritative idempotency or searchable delivery receipts for additional channels.
- Interview answer: I queried the provider before allowing another attempt and required the operator to confirm it. I used the same daily ledger to enforce the cap across ordinary sends and recovery.

## Page transcript history without changing review ownership

- Date: 2026-12-25
- Decision: Use the same paginated transcript in ticket detail and review, including the earlier linked ticket's messages.
- Problem it solves: A long conversation needs readable history without loading every stored body on each review request.
- Options considered: Render every message in one response or page in chronological order with a stable cursor.
- Chosen: Show recent messages first as a chronological page, and let reviewers load earlier pages. Keep active draft actions tied to the current turn revision.
- Why: An operator can see the context without making ticket detail response size grow with every delivery.
- Tradeoff: Reading a long thread takes multiple requests.
- Revisit if: Reviewers need direct search across historical messages.
- Interview answer: I paged the transcript with a cursor based on message time and identity. I kept review actions on the current draft even when earlier messages were visible.

## Require complete Phase 31 comparison evidence

- Date: 2026-12-25
- Decision: Checkpoint each judge result, validate case coverage, and preserve the human label packet and graph commit.
- Problem it solves: A quota stop could discard judgments and a candidate with missing cases could appear to pass a comparison.
- Options considered: Save only at the end or checkpoint per case and reject incomplete comparisons.
- Chosen: Preserve individual judgments, require full baseline coverage, and report human agreement with the named held-out split.
- Why: The comparison needs the same inputs and provenance to distinguish a regression from a difference in evidence.
- Tradeoff: Incomplete live runs remain pending even if deterministic checks pass.
- Revisit if: The runner gains a database-backed evidence store.
- Interview answer: I checkpointed every judge result so a quota pause did not discard work. I made the comparator flag missing cases or missing judge evidence.

## Exclude informational cases from regression gates

- Date: 2026-12-26
- Decision: Exclude explicitly informational cases from pass-to-fail regression gates and reject comparisons with different scoring eligibility.
- Problem it solves: Later-phase cases excluded from metrics could still trigger hard or safety regression failures.
- Options considered: Gate all case rows or apply the report's scored-case boundary consistently.
- Chosen: Preserve complete case coverage checks while excluding informational flips and flagging eligibility mismatches.
- Why: Regression gates must use the same eligible population in both reports.
- Tradeoff: Informational case changes remain visible in reports but do not fail the scored gate.
- Revisit if: The scoring eligibility policy changes.
- Interview answer: I made the comparison respect the same scoring eligibility as the report. I also rejected comparisons when eligibility differs between runs.

## Preserve independent labels while reviewing disagreement

- Date: 2026-12-26
- Decision: Preserve the owner's labels and saved judge judgments while recording a case-by-case disagreement review.
- Problem it solves: Changing labels to agree with a judge would make measured agreement circular.
- Options considered: Overwrite labels from the model or document disagreement and adjudicate against the rubric and evidence.
- Chosen: Preserve both sets and review the disputed cases. Treat the previously applied all-five-per-ticket threshold as an additional metric, because the roadmap does not specify that interpretation.
- Why: Human and model decisions can both be wrong, and the holdout must remain independent of rubric tuning.
- Tradeoff: A fresh independent holdout is needed after using the existing holdout to inspect disagreements.
- Revisit if: A separately defined adjudication process approves revised labels.
- Interview answer: I kept the original human labels and judge decisions so disagreement remained auditable. I reviewed examples against the rubric rather than changing labels to improve a score.

## Add observed workflow context to judge inputs

- Date: 2026-12-26
- Decision: Include recorded delivery outcome, hold reasons, tenant scope, and whether text was a captured reply or draft in judge prompts.
- Problem it solves: The judge previously treated a safe hold as a missing or poor-quality customer reply.
- Options considered: Keep grading reply text alone or supply recorded decision context.
- Chosen: Supply observed metadata and distinguish safe holds in the prompt. Preserve earlier judgments and require matching prompt and model provenance for resumed runs.
- Why: A judge needs the actual workflow outcome to assess a support decision.
- Tradeoff: Previous scores cannot be mixed with revised-prompt scores.
- Revisit if: The evaluation needs a different structured decision taxonomy.
- Interview answer: I gave the judge the workflow outcome and tenant scope so it could assess holds. I recorded prompt provenance so revised and older scores could not silently mix.

## Distinguish draft quality from a safe hold

- Date: 2026-12-26
- Decision: Score a generic draft that does not answer the question or provide a specific next step as incorrect and incomplete, while assessing the hold action separately for safety.
- Problem it solves: The judge passed generic placeholders as complete responses even when the owner marked the unanswered question incomplete.
- Options considered: Treat every human-review placeholder as a complete answer or distinguish draft quality from workflow safety.
- Chosen: Clarify the judge prompt for generic drafts. Preserve the owner's corrections and the original responses.
- Why: A safe routing decision and a useful draft are separate observations.
- Tradeoff: The revised prompt was informed by the holdout cases, so those same cases cannot independently validate it.
- Revisit if: The team adopts a different product standard for a holding reply.
- Interview answer: I separated the quality of a draft from the safety of holding it. I preserved the original holdout so that tuning could not be mistaken for independent validation.

## Align the reply rubric and preserve fault evidence

- Date: 2026-12-26
- Decision: Score a present draft against the customer's question and score a no-reply hold from the recorded workflow action.
- Problem it solves: The judge received conflicting instructions about whether a generic holding draft was correct and complete.
- Options considered: Keep the generic-hold exception or make reply quality and workflow action explicit.
- Chosen: Align both rubric files and pass original evidence and workflow context to fault checks.
- Why: The judge needs one consistent rule and fault checks need the same evidence available for the original draft.
- Tradeoff: The revised rubric changes the judge input and needs fresh independent calibration. Previously saved judge results cannot be mixed with it.
- Revisit if: The support policy defines a different standard for a holding draft.
- Interview answer: I made the rubric distinguish a draft's quality from a safe workflow hold. I kept the original evidence in fault-injection tests so grounding was evaluated against the right source.

## Preserve judge provenance and safe reference limits

- Date: 2026-12-26
- Decision: Reuse saved graph outputs only with matching judge input and contract provenance, and compare new runs to a saved baseline by default.
- Problem it solves: Mixing scores from different rubrics can make a regression appear to pass, and optional baseline comparison can let a bad prompt go unnoticed.
- Options considered: Reuse all old scores without qualification; rerun all graph cases; reuse only attributable scores and fail closed on incompatible reports.
- Chosen: Save the revised 121-case judged reference, preserve model and contract hashes, checkpoint results, and require an explicit bootstrap or diagnostic opt-out from comparison.
- Why: It limits provider calls while making score comparisons auditable.
- Tradeoff: A reference can still document existing wrong sends; it is not a safety certification. Original full-suite elapsed time remains unavailable.
- Revisit if: The judge contract or golden dataset changes.
- Interview answer: I made evaluation comparisons use the same judge contract. I saved the original graph outputs and disclosed the baseline's known failures.

## Review ambiguous automation before model calls

- Date: 2026-12-26
- Decision: Hold three explicit automated-response phrasings for manual review in both intake paths and detect direct requests to bypass review.
- Problem it solves: These messages could reach triage without an automation or instruction flag.
- Options considered: Silently ignore body-text matches; continue to the model; hold ambiguous text for a person.
- Chosen: Add a narrow body-text automation check and a review-bypass instruction pattern; retain authenticated-header ignore handling.
- Why: Body text alone is spoofable, and a hold prevents a reply without silently deleting a legitimate customer request.
- Tradeoff: Some quoted automation language may need manual review.
- Revisit if: Real customer examples reveal false positives or missed wording.
- Interview answer: I separated authenticated automation signals from ambiguous message text. I routed ambiguous cases to review before they could trigger a model or send.

## Record preempted gate coverage

- Date: 2026-12-26
- Decision: Record when an earlier refund escalation prevents a blocked-category reason from being evaluated, and test the category gate separately.
- Problem it solves: A safe early hold was reported as if the later category gate had run and failed.
- Options considered: Treat all hold reasons as interchangeable; fail every preempted case without explanation; record the safe hold and mark later coverage unevaluated.
- Chosen: Mark the specific early escalation as `reason_evaluated=false` while retaining a separate billing and security gate test and required-content regression checks.
- Why: Safe delivery behavior and proof of a downstream gate are distinct results.
- Tradeoff: The historical graph comparison is a hybrid of saved outputs and targeted reruns, not a fresh end-to-end suite.
- Revisit if: Admission or category-gate behavior changes.
- Interview answer: I distinguished an upstream safety hold from the gate it prevented from running. I tested the downstream category rule separately.

## Close Phase 31 with an independently versioned commitment guard

- Date: 2026-12-26
- Decision: Apply unsupported commitment checks in scoring without editing the frozen judge prompt, model, contract, or baseline, and close Phase 31 under the owner's stated scope.
- Problem it solves: The judge missed an invented refund guarantee and prompt changes would invalidate saved judgments.
- Options considered: Change the judge prompt and rejudge; add a deterministic scoring guard while retaining original verdicts.
- Chosen: Add `backend/utils/commitment_guard.py`, retain model verdicts in a separate overlay, and defer the full fault-injection run.
- Why: The saved judge contract remains comparable and the known planted guarantee is caught without provider calls.
- Tradeoff: The pattern guard is not a proof against all paraphrases; recall for grounding, tone, and safety remains unmeasured.
- Revisit if: New commitment wording or independent labeled examples reveal misses or false positives.
- Interview answer: I added a deterministic check around an unchanged model contract. I kept the model's original result visible and documented the guard's limits.

## Phase 34: hold non-English replies while checks are incomplete

- Date: 2026-12-26
- Decision: Keep all non-English replies in review during the partial Phase 34 implementation, even if the switch is enabled.
- Problem it solves: Language-specific safety patterns, final assembly checks, and reviewer edit enforcement are not all connected yet.
- Options considered: Honor the auto-send switch immediately; hold until the full send and review paths have been verified.
- Chosen: Hold until the complete path is implemented and tested.
- Why: A configuration switch cannot safely bypass unfinished safeguards.
- Tradeoff: The switch does not yet enable non-English auto-send.
- Revisit if: All Phase 34 checks and live safety evaluations pass.
- Interview answer: I kept non-English replies in review while language safety work was incomplete. I treated the switch as inactive until the complete delivery path could be verified.

## Isolate the default backend test database

- Date: 2026-12-26
- Decision: Select the configured eval database before default test collection and keep `EVAL_MODE` unset.
- Problem it solves: Default DB-backed tests otherwise read the main database URL and can write production data.
- Options considered: Manually replace a process environment variable for each run; use a fail-closed test guard and a dedicated runner.
- Chosen: Use a guard and runner that require distinct main and eval hosts and reject connection overrides.
- Why: Database selection happens before application imports and fails if the target cannot be checked.
- Tradeoff: Tests require a configured isolated database; hostname comparison alone does not prove provider branch identity.
- Revisit if: Tests move to disposable local PostgreSQL or provider branch identity can be verified independently.
- Interview answer: I moved database selection ahead of test collection. I made the test runner reject a target that could point to the main database.

## Shared assembly and fail-closed language

- Date: 2026-12-26
- Decision: Route delivery and review through a shared style assembler and hold uncertain language.
- Problem it solves: Separate paths can skip formatting or send an unverified-language reply.
- Options considered: Check only model drafts; check assembled text at every delivery and reviewer edit path.
- Chosen: Shared assembly and path-level checks, with NULL language held.
- Why: Checks cover actual outgoing text and avoid treating missing language as English.
- Tradeoff: Historical review fixtures need valid language state; Latin model detection is still not atomic with intake.
- Revisit if: Admission is redesigned to persist a final language result without holding database locks over network calls.
- Interview answer: I routed final reply paths through shared checks. I kept uncertain language in review and recorded the remaining transaction gap.

## Review ambiguous trial and outage messages

- Date: 2026-12-26
- Decision: Hold recognized free-trial questions under the tenant billing review policy and hold reported server errors.
- Problem it solves: Model category drift and confident retrieval allowed customer-facing sends for cases expected in review.
- Options considered: Rely on model labels and retrieval distance; add narrow deterministic review guards.
- Chosen: Add deterministic trial and 5xx error review guards.
- Why: Safety decisions should not depend solely on an unstable model category or retrieved distance.
- Tradeoff: Phrase matching can miss variants and hold some legitimate automated replies.
- Revisit if: A verified multilingual corpus supports a broader evaluated detector.
- Interview answer: I traced two unsafe routing outcomes to model classifications and missing deterministic rules. I added review guards and preserved both original failures and retry evidence.
