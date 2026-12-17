---
name: workflow-action-gateway-node
description: Leaf guide for building an exclusive gateway node with exactly two transitions.
---

# Gateway Node Template

Build a `GATEWAY` node for conditional branching.

## Required GATEWAY fields
- `id`: `node_condition_<6 lowercase hex chars>`
- `type`: `GATEWAY`
- `label`: string
- `gatewayType`: `EXCLUSIVE`
- `transitions`: exactly two transition objects

## Transition object fields
- `targetStepId`: next node id or `end`
- `condition`: one `${...}` expression for the `true` branch; `null` for the `false` branch
- `label`: exactly `true` or `false`

Example for a Time Off event whose `conditionFields` includes `days`:
`{"id":"node_condition_a1b2c3","type":"GATEWAY","label":"More than five days?","gatewayType":"EXCLUSIVE","transitions":[{"targetStepId":"node_step_d4e5f6","condition":"${days > 5}","label":"true"},{"targetStepId":"node_step_123abc","condition":null,"label":"false"}]}`
Generate fresh IDs and make both targets refer to actual steps in the same `steps` list.

## Notes
- Use only exact field keys and supported operators from the selected event's `workflow_options.events[].conditionFields`. Do not prefix a key with `request.` or invent a field. If the requested condition has no matching field, ask the user to configure it in the editor instead of inventing an expression.
- A conditional workflow starts with the gateway. Each branch must lead through its requested steps to another real step or `end`.
- For more than two conditions, chain multiple gateway steps.
