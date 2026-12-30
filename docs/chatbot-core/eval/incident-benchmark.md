# Jenkins Incident Benchmark

The benchmark is meant to show whether the assistant can tell apart two failed builds that end with the same error but need different fixes. For now it has one pair of cases and a check that the pair is valid. No model is involved yet.

## The Pair

Both cases run the same scripted Pipeline, in a job with the same name, and end with this error:

```text
ERROR: No artifacts found that match the file pattern "reports/*.xml". Configuration error?
```

| Case | What went wrong | Fix |
| --- | --- | --- |
| `runner-missing` | The test runner isn't installed, so no report is written. | Use a runner that exists. |
| `pattern-wrong` | The tests pass, but the reports are in `out/`. | Archive `out/*.xml`. |

Their consoles differ in one line, above the error: `xunit-runner: not found` in one and `Test suite finished` in the other.

The Pipeline archives the reports in a `finally` block. There, the archiving error replaces the error of the test step. With `post { always { ... } }` in a Declarative Pipeline the pair would not work: `archiveArtifacts` doesn't report missing files when the build has already failed, so the two builds would end with different errors.

## Run the Check

You need Docker and Python 3.12 or later. From the root of the repository:

```bash
make run-incident-check
```

This builds a Jenkins image with a pinned core and pinned plugins. Then it tries both fixes on both cases, each time on a new controller:

1. Build the case and check that it fails with the error above.
2. Apply one fix and build it again.
3. Remove the controller.

The check fails if the right fix doesn't recover the build, if the wrong fix does, or if the wrong fix makes the build fail for another reason. It also fails if the two cases stop looking alike.

For `pattern-wrong`, the runner fix changes nothing, because its runner already works. That run shows that building again isn't enough to recover.

## Files

The files are in [`chatbot-core/tests/eval/incidents/`](../../../chatbot-core/tests/eval/incidents):

- `Jenkinsfile`: the Pipeline of both cases, with placeholders
- `cases.json`: the settings of each case, and the fix that recovers it
- `recovery_check.py`: the check
- `jenkins/`: the image, with the only files that Docker copies into Jenkins

`cases.json` holds the answers. It stays on the host, and no case name reaches Jenkins.
