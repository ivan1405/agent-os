# agentos-ci

Selects the CI jobs a pull request needs from its changed paths; pushes to `main` and
`integration` run everything. The rules are in
[`src/agentos_ci/affected.py`](src/agentos_ci/affected.py).

```sh
git diff --name-only --no-renames origin/integration... | uv run --project infrastructure/ci agentos-ci affected
uv run --project infrastructure/ci agentos-ci affected --all
```

It prints the `python` and `system` matrices and the `compose` and `frontend` flags, and in
GitHub Actions also writes them to the step outputs and a table of why each path selected what
to the job summary. The `CI result` job fails if any selected job failed; it is the only check
branch protection needs to require.
