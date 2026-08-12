# Testcase Generation Fan-Out Design

**Goal:** generate dozens of executable testcase records from one requirement analysis without hitting Dify output truncation or malformed JSON failures.

## Why the Current Shape Breaks

The current testcase workflow tries to make one LLM response carry the full final payload. That works for a handful of cases, but it breaks down once the model must emit many long cases, design steps, references, and strategy details in one shot.

The failure mode is predictable:

- the response becomes too long for the Dify text channel
- the tail of the JSON is truncated
- the Code node receives an unterminated string or incomplete object
- backend validation fails and the service falls back to local synthetic cases

The fix is not a stronger parser. The fix is to stop asking one node to do all the work.

## Recommended Architecture

Use a plan -> shard -> generate -> normalize -> merge pipeline.

```mermaid
flowchart LR
  A["Requirement analysis pack"] --> B["Source Pack Builder (Code)"]
  B --> C["Coverage Planner LLM"]
  C --> D["Batch Spec Builder (Code)"]
  D --> E["Iteration / Fan-out"]
  E --> F["Batch Case Generator LLM"]
  F --> G["Batch Normalizer (Code)"]
  G --> H["Variable Aggregator"]
  H --> I["Final Merger / Deduper (Code)"]
  I --> J["Output"]
```

This is the same pattern large systems use for long report generation:

- create one compact shared plan
- shard work into small independent batches
- keep each batch response small and typed
- merge results in a deterministic final step

## Node Responsibilities

### 1. Source Pack Builder

Inputs:

- requirement summary
- scope
- business goals
- user flows
- functional requirements
- non-functional requirements
- risks
- open questions
- references
- skill markdown
- optional context

Responsibilities:

- compact the raw requirement data into a smaller `analysis_pack`
- clip or summarize repeated text
- keep only the fields the generation phase actually needs
- separate shared facts from batch-specific facts

Output:

- `analysis_pack`
- `shared_context`
- `source_labels`

### 2. Coverage Planner LLM

Responsibilities:

- decide how many cases to produce
- split coverage across happy path, negative, boundary, and other relevant families
- decide batch count and batch size
- produce a durable strategy object
- identify gaps as open questions instead of inventing product facts

Recommended defaults:

- target total cases: 30
- batch size: 3 to 5 cases
- batch count: 6 to 10 batches, depending on breadth

Planner output should be structured and small:

- `strategy`
- `coverage_notes`
- `coverage_plan`
- `batch_specs`

The planner should not generate final cases.

### 3. Batch Spec Builder

Responsibilities:

- convert the coverage plan into concrete batch items
- assign each batch a family, target case count, and focus slice
- attach only the source evidence relevant to that batch
- assign stable batch ids

Each batch spec should carry:

- `batch_id`
- `family`
- `target_case_count`
- `focus`
- `required_tags`
- `reference_labels`
- `case_id_prefix`

### 4. Iteration / Fan-out

Use `Iteration` for the main fan-out path.

Each iteration item represents one small batch. The iteration should be logically independent so that a failed batch does not poison the entire workflow.

`Loop` is optional and should only be used for controlled retry of a single failed batch.

### 5. Batch Case Generator LLM

This node generates only one batch at a time.

Responsibilities:

- read the batch spec
- generate `3 to 5` cases for that batch
- stay within the family and coverage slice assigned by the planner
- keep every case concise and executable
- return typed JSON, not prose

Batch output should be small and predictable:

- `cases`
- `batch_notes`

The batch generator should not re-emit the full global strategy.

### 6. Batch Normalizer

Responsibilities:

- enforce the final case shape expected by the backend
- normalize field names
- fill safe defaults
- dedupe tags
- clip overlong identifiers
- convert single values into arrays where needed
- repair light schema drift without fabricating facts

The normalizer is also the place to keep the output contract stable if the LLM produces minor formatting noise.

### 7. Variable Aggregator

Responsibilities:

- collect normalized batch outputs
- flatten all batch `cases`
- concatenate batch notes
- keep the planner strategy as the canonical strategy

### 8. Final Merger / Deduper

Responsibilities:

- dedupe cases by `case_id`
- if duplicate ids appear, keep the first stable version and record a note
- ensure the final payload only contains:
  - `strategy`
  - `coverage_notes`
  - `cases`
- validate the merged shape before Output

The final merged payload must stay within the current backend contract.

## Final Output Contract

The external workflow output must remain unchanged:

- `strategy`
- `coverage_notes`
- `cases`

Internals such as `coverage_plan`, `batch_specs`, and per-batch notes are implementation details only.

The final `strategy` object must still satisfy the current backend schema:

- `summary`
- `coverage_goals`
- `scenario_families`
- `boundary_focus`
- `negative_focus`
- `assumptions`
- `risks`
- `open_questions`
- `references`

The final `cases` array must remain backend-compatible:

- `case_id`
- `module`
- `scenario`
- `precondition`
- `steps`
- `expected`
- `priority`
- `automation_type`
- `tags`
- `source`
- `references`

## Batch Sizing Rules

- Do not ask one LLM node to produce more than one batch.
- Keep each batch small enough that the JSON fits comfortably in the Dify output channel.
- Prefer 3 to 5 cases per batch.
- If total demand is 30 cases, generate 6 to 10 batches instead of one giant response.
- If a batch needs more than 5 cases, split it again.

## Retry and Failure Policy

- Planner failure: fail the workflow.
- Batch generation failure: retry that batch once with a tighter prompt and smaller batch size.
- If the retry still fails, regenerate only that batch rather than restarting the whole workflow.
- Final merge failure: fail the workflow; do not silently fall back to synthetic cases inside Dify.

The goal is to return a valid final JSON object every time the workflow reaches the Output node.

## Prompting Rules

- Use structured output at every LLM boundary where Dify supports it.
- Avoid passing a giant `text` blob between nodes.
- Keep the shared requirement pack compact and stable.
- Ask for concrete, executable cases, not abstract checklists.
- Keep `risks` as objects and `references` as objects, not strings.
- Keep `source` fixed to `requirement-session`.

## Test Strategy

Smoke tests should cover:

- a small document that produces 4-6 cases
- a large document that produces 20-40 cases
- a batch retry path
- a dedupe path
- a malformed batch response path

Success criteria:

- Dify run ends in `succeeded`
- final output is valid JSON
- backend validation accepts the payload
- generated cases persist into PostgreSQL
- no fallback synthetic cases are used when Dify is healthy

## Scope Boundary

This design keeps the persisted testcase contract stable.

It does not try to solve richer presentation fields in the database yet. If the UI later needs extra columns like designer, portal, channel, or language, that should be a separate schema expansion, not a reason to keep a monolithic generation step.
