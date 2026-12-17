---
name: workflow-generate-steps
description: Leaf guide for chaining workflow nodes into a valid `steps` list and generating compliant IDs.
---

# Generate Workflow Steps

Use this guide to construct the final `steps` list.

## Chaining rules
- `steps` must be a list of API-shaped node objects connected via `transitions` for `GATEWAY` nodes or `targetStepId` for `STEP` nodes. Use camelCase keys throughout: `id`, `label`, `stepExecutionMode`, `tasks`, and `targetStepId`. Valid step execution modes are `SERIAL` and `PARALLEL`.
- Read the selected action-node leaves before constructing node payloads.

## ID generation
- Step `id` format: `node_${type}_${idFragment}`
- Task `id` format: `${step_id}_action_${uuid_with_underscores}`
- Generate new IDs every time; never reuse example IDs.

## Helper dependency
- Use the workflow-id utility when you need the official ID-generation helper.
