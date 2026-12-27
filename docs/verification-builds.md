# Jenkins verification builds

The Jenkins plugin can schedule one new build of the job whose failed run is under review.
A new build may check out a different revision. A successful build alone does not establish
that a specific failing test passed. The chatbot confirmation UI and test comparison are separate work.

## Administrator setup

Scheduling is disabled by default. In **Manage Jenkins → System → Chatbot build verification**,
enter one exact job full name per line, such as `backend/main`. Use only trusted, non-parameterized
verification jobs. The list matches names, so review it when jobs are renamed or replaced.
Clear the list to disable new approvals. Running builds continue.

## Controller API

All operations use POST under the failed build's Jenkins URL, for example
`job/backend/job/main/42/chatbot-verification/`. A browser must use its Jenkins session and
a valid Jenkins crumb. Keep these requests on the controller. No chat text, log, model output,
job URL, parameter or credential is an input to the scheduling decision.

| Operation | Behavior |
| --- | --- |
| `propose` | Check job eligibility, read and build permissions. Return a pending proposal with its ID, actor, job, source build number and expiry. |
| `approve` | After explicit user confirmation, submit the proposal ID once. Jenkins rechecks permissions, job configuration, opt-in and expiry. |
| `decline` | Reject a pending proposal without scheduling. |
| `status` | Refresh the queue or run state. Use the same ID if an approval response was lost. |
| `stop` | Stop observing this verification. This leaves the Jenkins queue item or running build alone. |

Send `id` as a form field on every operation after `propose`. Jenkins returns the snapshot
under `data`. Only the original user on the same source build can use the ID.
A proposal expires after two minutes. Once submitted, repeat approvals return the current
state without scheduling again. After acquiring the queue lock, the plugin rechecks
permissions, job identity, eligibility, opt-in, saved configuration and expiry before submission.
A refused or already queued request returns `REJECTED`.

A new queue item supplies `queueId`. Once that item starts, the snapshot includes
`build` and a controller-relative `url`. A completed run adds its Jenkins `result`.
Queue cancellation yields `CANCELLED`. If submission is uncertain, polling checks the
queue and recently departed items, then up to the 50 most recent runs of the same job.
Recovery requires the exact correlation ID recorded on the queue item or run. This ID is
independent of the proposal ID and cannot approve a build. Never resubmit automatically.
If the outcome stays unknown, check Jenkins directly before requesting another build.

Tracking advances when polled and times out after one hour. The controller retains up to
25 proposals per user and 1,000 overall, including completed proposals. Records expire
67 minutes after creation and are pruned on the next proposal request. Requests over
either limit return HTTP 429. A controller restart invalidates in-memory proposals without cancelling
scheduled builds. Controller logs record the actor, target and state changes without build logs.

## Test locally

Run `mvn -Dtest=VerificationServiceTest test` from the repository root. The tests use
a temporary Jenkins controller and a disposable Freestyle job. They need no model or live job.
