# Contributing to CORDIS

CORDIS is intentionally small and evidence-bound. Contributions that make its
behavior clearer, safer to integrate, or easier to verify are especially
valuable.

## Before opening a change

- Search existing issues before filing a new one.
- For a behavior change, describe the observed result, the expected result,
  and a minimal reproduction or test.
- For an architectural proposal, state which later behavior it changes and how
  that change could be verified.

## Development

On Windows, run:

```bat
dev.cmd bootstrap
dev.cmd check
```

Keep changes scoped. New durable state needs a clear owner, an update rule,
and a demonstrated effect on later behavior.

## Pull requests

Please include a concise explanation, tests for behavior changes, and any
compatibility or migration notes. Do not include secrets, private task logs,
or personally identifying memory data in issues, tests, or examples.
