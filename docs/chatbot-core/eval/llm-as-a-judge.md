# LLM-as-a-Judge Evaluation Pipeline

## 1. What It Is

### Overview

The LLM-as-a-Judge evaluation pipeline is a GitHub Actions workflow that checks Jenkins chatbot answers using DeepEval. It uses a fixed golden dataset, retrieves Jenkins context for each question, generates answers with a local Ollama model, and scores them with a separate local Ollama judge model.

The main workflow is defined in [`.github/workflows/eval.yml`](../../../.github/workflows/eval.yml). The reusable retrieval-cache workflow is defined in [`.github/workflows/build-retrieval-cache.yml`](../../../.github/workflows/build-retrieval-cache.yml), and the pull request reporting workflow is defined in [`.github/workflows/eval-comment.yml`](../../../.github/workflows/eval-comment.yml).

### Why It Is Useful

Unit and integration tests validate deterministic behavior, but they do not directly measure whether generated answers are relevant and grounded in retrieved context.

It is most useful for catching answer-quality regressions that normal tests miss, especially when a change affects retrieval, prompts, model settings, or the data pipeline.

### When to Run It

Run it for pull requests that can change chatbot answers, especially:

- retrieval logic
- data collection, chunking, embeddings, or vector storage
- chatbot prompts
- response generation settings
- DeepEval metrics, thresholds, templates, or golden data
- Ollama model setup or evaluation workflow behavior

The workflow runs only when the pull request has the `eval` label.

---

## 2. Evaluation Parameters

### Faithfulness

**What it measures:**

Faithfulness checks whether the generated answer is supported by the retrieved Jenkins context. It compares `actual_output` against `retrieval_context`.

**A low score may indicate:**

- the answer includes details that are not in `retrieval_context`
- the answer mixes facts from unrelated Jenkins sources
- the retrieved context is noisy enough that the judge cannot match claims cleanly

Faithfulness uses the custom `JenkinsFaithfulnessTemplate` in [`chatbot-core/tests/eval/faithfulness_template.py`](../../../chatbot-core/tests/eval/faithfulness_template.py) to give DeepEval Jenkins-specific judging instructions.

### Answer Relevancy

**What it measures:**

Answer Relevancy checks whether the generated answer addresses the input question. It compares `actual_output` against the test case input.

**A low score may indicate:**

- the answer does not directly answer the question
- the answer is too generic or incomplete
- the model focused on the wrong retrieved context

### Contextual Recall

**What it measures:**

Contextual Recall checks whether the retrieved context contains the information needed for the expected answer. It compares `retrieval_context` against `expected_output`.

**A low score may indicate:**

- the relevant Jenkins page, plugin page, or community thread was not retrieved
- the cached vector database is stale or incomplete
- the expected answer needs information that is not present in the retrieved chunks

### Evaluation Threshold

The configured metric threshold is `0.85`, from [`chatbot-core/tests/eval/config.json`](../../../chatbot-core/tests/eval/config.json).

All three metrics use this threshold:

- Faithfulness
- Answer Relevancy
- Contextual Recall

The final quality gate is enforced in [`chatbot-core/tests/eval/runners/aggregate_evaluations.py`](../../../chatbot-core/tests/eval/runners/aggregate_evaluations.py). The workflow fails if any metric average is below `0.85`, or if metric coverage is below `0.9`.

---

## 3. Dataset

### Golden Dataset

The golden dataset is the fixed set of questions used for every evaluation run. It is stored in [`chatbot-core/tests/eval/datasets/golden_dataset.json`](../../../chatbot-core/tests/eval/datasets/golden_dataset.json).

The dataset currently contains 50 Jenkins-related questions. Each entry includes the question, a reference answer, source context, and metadata used to identify and group the evaluation case.

### Graph evaluation snapshot

Graph reference answers use the bundled Update Center snapshot generated on
2027-01-02 at 15:11:24 UTC. Its source URL and SHA-256 are recorded in
[`graphrag_snapshot.json`](../../../chatbot-core/tests/eval/fixtures/graphrag_snapshot.json).
The full JSON is stored compressed so dataset authors and cache builds can use
the same dependency metadata without fetching a newer version.

From `chatbot-core`, restore the snapshot and build the graph after the collection,
preprocessing and chunking stages have produced the plugin lookup and chunks.

```bash
python tests/eval/runners/prepare_graph_snapshot.py
python -m rag.graph.build_graph_artifacts --plugin-names-path data/graph/plugin_names.json --update-center-path data/raw/update-center.actual.json
```

The snapshot preparation command also writes `data/graph/plugin_names.json` from
the snapshot's plugin IDs and dependency targets. The evaluation graph builder
uses this lookup with `--plugin-names-path data/graph/plugin_names.json`.
The retrieval job selects it through `GRAPH_PLUGIN_NAMES_PATH`. Ordinary chat
keeps using `data/raw/plugin_names.json`, which can include documented plugins
that no longer appear in the Update Center.

The cache includes the graph, both plugin lookups, plugin chunks and pinned snapshot
alongside the vector indexes. Its manifest records their checksums. Verification
after restore rejects missing or mixed graph files and checks that the graph
lookup contains exactly the snapshot plugin IDs and dependency targets.
Vector-only caches use a different artifact name and are not reused.

Keep the existing 50 questions unchanged. Append graph questions with
`additional_metadata.category` set to `graphrag`. In the workflow,
`question_count` remains the baseline prefix length. The shard planner includes
the appended graph cases with `--include-graphrag`, and retrieval generation,
response validation and shard merging use that same selected count.
With 20 or 30 appended questions, the matrix has 7 or 8 shards of 10. The first
five shards retain their original offsets, and up to eight shards can run in
parallel. An untagged appended case fails planning rather than being omitted.

When refreshing the snapshot, rebuild the cache and recheck every graph reference
answer against the replacement metadata. The retrieval checks must identify graph
cases using the golden dataset IDs or retain their category in the response
artifact, which currently does not carry that metadata.

| Field                            | Usage                                                                                                                                                                   |
| -------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `input`                          | Jenkins-related question sent to the response model.                                                                                                                    |
| `expected_output`                | Reference answer containing the information expected in a correct response.                                                                                             |
| `context`                        | Source excerpts used while creating the dataset. This field is retained for reference and provenance. It is not used as the retrieved context during an evaluation run. |
| `additional_metadata.id`         | Stable case identifier, such as `q-001`, used to track the question across generated responses, shards, and reports.                                                    |
| `additional_metadata.category`   | Topic category used to organize related evaluation cases.                                                                                                               |
| `additional_metadata.source_doc` | Processed source file from which the dataset context was collected.                                                                                                     |

The questions are organized into the following categories:

| Category               | What it covers                                                                                    |
| ---------------------- | ------------------------------------------------------------------------------------------------- |
| `plugin_ecosystem`     | Jenkins plugin features, installation, configuration, dependencies, and plugin-specific behavior. |
| `configuration_errors` | Jenkins, agent, network, credential, and plugin configuration problems.                           |
| `jenkins_core`         | Jenkins core concepts, administration, user interface, security, and general platform behavior.   |
| `pipeline_syntax`      | Declarative and Scripted Pipeline syntax, Pipeline steps, and Jenkinsfile usage.                  |
| `build_failure`        | Build, agent, container, dependency, and job failures with troubleshooting-oriented answers.      |

Categories are used only to organize and analyze the dataset. All questions contribute to the same overall evaluation metrics. The stable `id` should be used when investigating an individual failed case.

### Plugin-specific retrieval

Set `additional_metadata.plugin_name` to a plugin ID such as `git` to pass it to
`search_plugin_docs`. Omitting the field keeps the default unfiltered search.
The other search tools still receive the original question.

The separate [retrieval cases](../../../chatbot-core/tests/eval/datasets/plugin_retrieval.json)
cover Git, Git Client, and an unfiltered control. The integration test disables
the GraphRAG shortcut and supplies fixed FAISS and BM25 candidates. It checks
the order of the plugin chunks returned by the production search tool. These
cases run independently of the 50 scored questions and require no Ollama judge.

Run from `chatbot-core` with the backend dependencies installed.

```bash
python -m pytest -v tests/integration/test_plugin_retrieval_eval.py
```

To inspect results with local indexes, run the retrieval stage on the same inputs.

```bash
python tests/eval/runners/generate_responses.py --retrieval-only \
  --golden-dataset tests/eval/datasets/plugin_retrieval.json \
  --responses artifacts/plugin-retrieval/responses.json
```

### Generated Response Schema

During the workflow, [`generate_responses.py`](../../../chatbot-core/tests/eval/runners/generate_responses.py) creates a `responses.json` file.

The file is generated during evaluation and is not committed to the repository. GitHub Actions passes it between workflow jobs as an artifact for validation, DeepEval scoring, shard merging, and report generation.

Each entry connects a golden dataset question with the context retrieved during that evaluation run and the answer generated by the response model.

| Field               | Usage                                                                                                                           |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `id`                | Stable question ID used to match the generated response with the golden dataset and shard reports.                              |
| `input`             | User question copied from the golden dataset.                                                                                   |
| `retrieval_context` | Context retrieved during the current evaluation run from Jenkins documentation, plugin documentation, or community discussions. |
| `actual_output`     | Answer generated by the response model using the retrieved context.                                                             |

The evaluator and dashboard look up `expected_output` in the golden dataset by case ID. The evaluation metrics use these fields as follows:

| Metric            | Fields used                               |
| ----------------- | ----------------------------------------- |
| Faithfulness      | `actual_output` and `retrieval_context`   |
| Answer Relevancy  | `input` and `actual_output`               |
| Contextual Recall | `expected_output` and `retrieval_context` |

Example:

```json
[
  {
    "id": "q-001",
    "input": "How can I trigger another Jenkins job from a Pipeline?",
    "retrieval_context": [
      "[Result of the search tool search_plugin_docs]:\nThe Pipeline: Build Step plugin provides the build step for triggering another job."
    ],
    "actual_output": "Use the Pipeline build step to trigger the downstream Jenkins job."
  }
]
```

---

## 4. How It Runs

### Workflow

```mermaid
flowchart TD
    A[Get retrieval cache] --> B{Cache available?}
    B -->|No| C[Build vector database]
    B -->|Yes| D[Fill retrieval context]
    C --> D
    D --> E[Build shard matrix]
    E --> F[Generate responses]
    F --> G[Run DeepEval on each shard]
    G --> H[Aggregate evaluation results]
    H --> I{Thresholds met?}
    I -->|Yes| J[Pass workflow]
    I -->|No| K[Fail workflow]
    J --> L[Publish summary and PR comment]
    K --> L
```

### Current Configuration

| Configuration | Current Value |
| --- | --- |
| Response generation model | `qwen3:4b-instruct` |
| Evaluation judge model | `gemma3:4b-it-qat` |
| Dataset file | [`chatbot-core/tests/eval/datasets/golden_dataset.json`](../../../chatbot-core/tests/eval/datasets/golden_dataset.json) |
| Number of evaluation cases | `50` plus appended GraphRAG questions |
| Matrix shards | `5` baseline shards, plus one per `10` appended questions |

Other parameters, such as thresholds, context windows, retry settings, timeouts, and Ollama runtime options, are configured in [`chatbot-core/tests/eval/config.json`](../../../chatbot-core/tests/eval/config.json) and [`.github/workflows/eval.yml`](../../../.github/workflows/eval.yml).

---

## 5. Code Structure

### GitHub Workflows

| File | Responsibility |
| --- | --- |
| [`.github/workflows/eval.yml`](../../../.github/workflows/eval.yml) | Main label-gated evaluation workflow. It fills context, generates answers, runs DeepEval, merges results, and uploads artifacts. |
| [`.github/workflows/build-retrieval-cache.yml`](../../../.github/workflows/build-retrieval-cache.yml) | Reusable workflow that builds and uploads the retrieval vector database artifact. |
| [`.github/workflows/eval-comment.yml`](../../../.github/workflows/eval-comment.yml) | Follow-up workflow that posts or updates the pull request comment after the evaluation workflow finishes. |

### Evaluation Files

| File | Responsibility |
| --- | --- |
| [`chatbot-core/tests/eval/config.json`](../../../chatbot-core/tests/eval/config.json) | Configuration for model names, shard size, thresholds, timeouts, retries, and generation parameters. |
| [`chatbot-core/tests/eval/datasets/golden_dataset.json`](../../../chatbot-core/tests/eval/datasets/golden_dataset.json) | Golden evaluation dataset containing the questions and expected answers. |
| [`chatbot-core/tests/eval/metrics.py`](../../../chatbot-core/tests/eval/metrics.py) | Builds the DeepEval metrics and initializes the Ollama judge model. |
| [`chatbot-core/tests/eval/faithfulness_template.py`](../../../chatbot-core/tests/eval/faithfulness_template.py) | Custom Faithfulness template with Jenkins-specific judging instructions. |

### Runner Scripts

| File | Responsibility |
| --- | --- |
| [`chatbot-core/tests/eval/runners/get_retrieval_cache_run.py`](../../../chatbot-core/tests/eval/runners/get_retrieval_cache_run.py) | Finds an existing successful retrieval-cache artifact. |
| [`chatbot-core/tests/eval/runners/verify_retrieval_cache.py`](../../../chatbot-core/tests/eval/runners/verify_retrieval_cache.py) | Checks that each source has a loadable index with matching metadata. |
| [`chatbot-core/tests/eval/runners/build_shard_matrix.py`](../../../chatbot-core/tests/eval/runners/build_shard_matrix.py) | Splits the dataset into GitHub Actions matrix shards. |
| [`chatbot-core/tests/eval/runners/generate_responses.py`](../../../chatbot-core/tests/eval/runners/generate_responses.py) | Fills `retrieval_context` and generates chatbot answers for each shard. |
| [`chatbot-core/tests/eval/runners/validate_responses.py`](../../../chatbot-core/tests/eval/runners/validate_responses.py) | Validates response files before later pipeline stages use them. |
| [`chatbot-core/tests/eval/runners/run_evaluation.py`](../../../chatbot-core/tests/eval/runners/run_evaluation.py) | Converts generated responses into DeepEval test cases and runs the metric evaluation. |
| [`chatbot-core/tests/eval/runners/merge_shards.py`](../../../chatbot-core/tests/eval/runners/merge_shards.py) | Merges shard response files into one combined response file. |
| [`chatbot-core/tests/eval/runners/aggregate_evaluations.py`](../../../chatbot-core/tests/eval/runners/aggregate_evaluations.py) | Aggregates shard metric summaries and enforces coverage and threshold gates. |
| [`chatbot-core/tests/eval/runners/generate_dashboard.py`](../../../chatbot-core/tests/eval/runners/generate_dashboard.py) | Builds a standalone HTML dashboard from the combined results and golden dataset. |
| [`chatbot-core/tests/eval/runners/comment_evaluation_report.py`](../../../chatbot-core/tests/eval/runners/comment_evaluation_report.py) | Creates or updates the pull request comment. |
| [`chatbot-core/tests/eval/scripts/start_ollama_service.sh`](../../../chatbot-core/tests/eval/scripts/start_ollama_service.sh) | Starts Ollama in CI and writes server logs for debugging. |

### Execution Flow Between Files

[`.github/workflows/eval.yml`](../../../.github/workflows/eval.yml) is the entry point. It loads [`config.json`](../../../chatbot-core/tests/eval/config.json), restores or builds the retrieval vector cache, fills `retrieval_context`, runs response-generation shards, and calls [`run_evaluation.py`](../../../chatbot-core/tests/eval/runners/run_evaluation.py). After all shards finish, [`aggregate_evaluations.py`](../../../chatbot-core/tests/eval/runners/aggregate_evaluations.py) applies the final score and coverage gates.

---

## 6. Edge Cases Handled

### Dataset Edge Cases

- Missing `retrieval_context` or `actual_output` is rejected by `validate_responses.py`.
- Duplicate response IDs are detected during shard merging.
- Shards with fewer responses than expected fail validation.

### Model Edge Cases

- Ollama startup is checked before model pulls and generation.
- Ollama server logs are saved under each shard artifact.
- Cases with missing or errored metrics are retried with configurable attempts and concurrency.
- For each question and metric, the runner keeps the first numeric score returned without an error. A score below the quality threshold still counts as a completed evaluation.

### Retrieval Edge Cases

- If a retrieval vector cache is unavailable, the workflow builds one during the run.
- Each source's index and metadata must load and have matching sizes. This is checked before a cache is uploaded and again before it is used.
- The run stops before generation if no question retrieves any document content.
- Retrieval-context files are validated before the response-generation matrix starts.

### Evaluation Edge Cases

- Missing metric coverage is checked against `minimum_metric_coverage`.
- Any metric average below `metric_threshold` fails the aggregate job.
- When a gate fails or the judge leaves gaps, the report lists missing scores and up to five of the lowest-scoring questions and answers per metric. Use the case ID to find the full response and retrieved passages in the combined artifact.
- If aggregation cannot produce a report, the summary and comment direct contributors to the workflow and shard logs.
- The commit shown in the PR comment is the pull request head SHA at the time of the run. GitHub Actions still checks out the merge result for evaluation.
- The PR comment includes the full report and a link to the workflow run. If the comment exceeds 60,000 bytes, it includes the first 20 lines and a link to the run with the full report artifact.

### CI Edge Cases

- Workflow concurrency cancels older runs for the same pull request.
- Per-shard artifacts are uploaded with `if: always()` so logs are available after failures.

---

## 7. How to Use It

### Triggering the Evaluation

The evaluation workflow runs when:

- A mentor or maintainer adds the `eval` label to a pull request.
- A contributor updates a pull request that already has the `eval` label.

The retrieval vector cache workflow runs on the 1st and 15th of each month, keeps artifacts for 28 days, and uploads the stable `retrieval-vector-database-json` artifact for eval workflow reuse. The suffix names the metadata format: change it whenever the stored layout changes, so an evaluation never reuses a cache its branch cannot read.

### Contributor Workflow

1. Ask a maintainer to add the `eval` label if the change affects chatbot quality.
2. Review the GitHub Actions summary, pull request comment, and generated response artifacts.
3. Fix regressions and ask for the evaluation to be rerun if required.

### Maintainer Workflow

1. Add the `eval` label when a pull request affects chatbot quality.
2. Review the GitHub Actions summary and pull request comment.
3. Compare Faithfulness, Answer Relevancy, and Contextual Recall against the configured threshold.

### Reading the Results

The evaluation results are available in multiple places:

- GitHub Actions summary: the `merge-responses` job appends `evaluation-report.md` to the workflow summary.
- Pull request comment: [`.github/workflows/eval-comment.yml`](../../../.github/workflows/eval-comment.yml) posts or updates one report comment on the pull request.
- Combined evaluation artifact: `generated-responses-${{ github.run_id }}` contains combined responses and aggregate reports.
- Shard artifacts: `response-shard-*` contains per-shard responses, DeepEval output, summaries, and logs.
- Retrieval artifact: `retrieval-responses-${{ github.run_id }}` contains the 50 scored inputs in `responses.json` and the three plugin retrieval examples in `plugin-retrieval.json`. Only `responses.json` goes to the judge.

### Inspect a single run offline

Download and extract the `generated-responses-*` artifact. Open `evaluation-dashboard.html` in a browser with JavaScript enabled. The file includes the run data, styles, and script. It needs no server, network access, or model. A failed quality gate still produces the dashboard when the combined results are available.

The overview always shows the full run's statistics from `evaluation-summary.json`. Click a status count in a metric card to see the matching cases, or search by ID or question. With **All metrics** selected, a case matches if any metric has the selected status. Select a score column to sort it. Numeric scores, including zero, appear before missing results and judge errors in both directions.

Select a case to compare the generated and expected answers, expand the retrieved passages, and inspect judge errors. The arrows move through the filtered results. **Run diagnostics** identifies mismatched IDs and missing records. A missing score means no numeric result was recorded, while an error indicates that the judge reported a problem.

To rebuild the dashboard, put `evaluation-summary.json` and `responses.json` from the same run in `artifacts/combined/`. From the repository root, run

```bash
python3 chatbot-core/tests/eval/runners/generate_dashboard.py \
  --combined-dir artifacts/combined
```

The generator writes `artifacts/combined/evaluation-dashboard.html`. It uses the checked-out golden dataset by default. Pass `--goldens PATH` to use the dataset from a different checkout. Missing files and ambiguous duplicate IDs stop generation with a diagnostic. The HTML contains full answers and retrieved text, so share it with the same care as the original artifacts.

---

## 8. Troubleshooting

### Evaluation Does Not Start

Check whether the pull request has the `eval` label. If the label is already present, check whether a newer run cancelled the older one through workflow concurrency.

### Model Cannot Be Reached

Open the relevant `response-shard-*` artifact and check `ollama-server.log`, `response-model-pull.log`, `judge-model-pull.log`, and `generation.log`. These logs usually show whether Ollama failed to start, a model failed to pull, or the local model crashed during generation or judging.

### Scores Are Unexpectedly Low

Download the `generated-responses-*` artifact and compare the question, `retrieval_context`, and `actual_output` with the matching `expected_output` in `golden_dataset.json`. For shard-level details, inspect `evaluation-summary.json`, `evaluation-report.md`, and `deepeval.log`.

### Workflow Times Out

First check whether the retrieval vector database was rebuilt instead of reused from cache. Then inspect shard logs to find whether time was spent in response generation or DeepEval judging. If the failure looks temporary, prefer GitHub's "Re-run jobs" action. An empty commit also restarts pull request workflows, but it should be used only when the normal rerun option is not enough.

### Results Are Not Posted to the Pull Request

Check whether the GitHub Actions summary exists first. If it does, open the `LLM-as-a-Judge Comment` workflow and confirm that the `llm-as-judge-pr-comment` artifact was uploaded by the main workflow.

---

## 9. Notes and Future Improvements

### Current Limitations

- The workflow is expensive because it runs local response and judge models on GitHub-hosted runners.
- Scores can vary slightly because local LLM generation and judge behavior are not perfectly deterministic.
- The evaluation depends on the quality and coverage of the golden dataset.
- The retrieval vector cache can become stale if retrieval-related code or data changes significantly.
- Detailed regression analysis still requires inspecting artifacts.

### Possible Improvements

- Production-aligned retrieval: use a faster router or lightweight classifier so CI retrieves from the most relevant source instead of gathering context from every retriever.
- Category-specific reporting: report scores separately for plugin docs, Jenkins docs, and Discourse.
- Historical and question-level dashboards: store previous runs and show score trends or recurring weak questions.
- Comment-triggered reruns: allow authorized maintainers to rerun evaluation with a pull request comment such as `/rerun-eval`.
- Benchmarking newer local models: test newer 4B-class local models against the same dataset and compare score quality, runtime, and resource use.
