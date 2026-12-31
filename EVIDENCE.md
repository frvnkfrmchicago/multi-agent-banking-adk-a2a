# Review evidence: completed loan outcomes

The December 31 review requested a **completed rejection with readable final state**.
The original live ADK screenshots below now accompany the submitted approval.
They were captured against the `loan` app at `http://127.0.0.1:8000/dev-ui/?app=loan`,
not the manager app. These are preserved application screenshots, not regenerated illustrations.

| Outcome | Direct evidence | What is visible |
| --- | --- | --- |
| Approval, $700 recreational loan | [Approval and final state](screenshots/loan-approval-state.png) | Requested loan, policy, outstanding balance, profile, computed minimum 3813.88, equity check, `loan_decision.approved: true`, and loan-officer follow-up. |
| Rejection, $10,000 personal loan | [Rejection and final state](screenshots/loan-rejection-personal-state.png) | All seven stored workflow values, minimum 321.83, positive equity check, and `loan_decision.approved: false`, `outcome: rejected`, with the completed response. |
| Rejection, $500,000 mortgage | [Rejection and final state](screenshots/loan-rejection-mortgage-state.png) | `policy_found: false`, minimum 0, completed `equity_check`, and `loan_decision.approved: false`, `outcome: rejected`, with the completed response. |

## Readable response and execution details

Personal rejection: [response and event metadata](screenshots/loan-rejection-personal-conversation.png),
[events](screenshots/loan-rejection-personal-events.png), [trace](screenshots/loan-rejection-personal-traces.png),
and [captured page text](evidence/2026-12-31-followup/loan-rejection-personal-transcript.txt).
The UI session label is `1309`; the final decision event is
`8fa5225c-6f91-4b75-926b-30345d693b11`, timestamp December 31, 2026, 9:10:44 AM
as displayed in the capture. The response thanks the applicant and declines the
request without exposing the policy threshold or customer rating. Those internal
values appear only in the developer state panel used for assessment.

Mortgage rejection: [response](screenshots/loan-rejection-mortgage-conversation.png),
[events](screenshots/loan-rejection-mortgage-events.png), [trace](screenshots/loan-rejection-mortgage-traces.png),
and [captured page text](evidence/2026-12-31-followup/loan-rejection-mortgage-transcript.txt).
The UI session label is `9b88`.

Additional approval capture: [completed response and stored decision](screenshots/loan-approval-final-state-conversation.png)
and [events](screenshots/loan-approval-final-state-events.png), session label `056b`.
This later approval does not have a new complete State-tab capture, so the original
`loan-approval-state.png` above remains the full-state approval evidence.

## Keep the evaluations separate

- Root `test_results.csv`, `.json`, and `.txt` preserve the original submitted
  18-prompt, 15-thread run from commit `0a32637`. These are historical results with
  known failures and quota errors, as evaluated in `REPORT.md`.
- [Follow-up result files](evidence/2026-12-31-followup/) contain a separate,
  partial December 31 run: 12 response rows through `msg-009-1`; the next request,
  `msg-010-1`, timed out after 600 seconds. Prompts 010 through 015 have no completed
  follow-up results. The original files were restored at the root so this truncated
  rerun does not silently replace the complete submitted evaluation.
- In that partial follow-up, `msg-003-1` refuses the aggregate deposit balance and
  `msg-006-1` refuses adding funds. `msg-007-2` and `msg-009-1` show rejections;
  `msg-008-1` shows approval. These manager results are supplemental to the required
  direct-loan web screenshots.
- Local regression validation on December 31: **120 tests passed**. The first
  sandboxed attempt could not bind the loopback test server; the repeat with
  localhost sockets enabled passed. This suite uses fakes and is not evidence of
  a fresh cloud run or a new Udacity acceptance decision.

The [manifest](evidence/2026-12-31-followup/manifest.json) records hashes and capture
provenance. The ADK service was restarted after the screenshot sessions; this
remediation verified the original screenshots, captured transcripts and run logs.
No screenshot was fabricated, and no new model run or Udacity resubmission is claimed.
