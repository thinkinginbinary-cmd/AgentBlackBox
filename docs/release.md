# Release procedure

Build the wheel and source archive in a clean checkout with `python -m build`, then run `python -m twine check dist/*`. Install the wheel in an empty virtual environment. Run the quickstart, CLI help, Studio launch and benchmarks from outside the checkout. Exercise both Studio pane dividers with pointer and keyboard input using the Chromium interaction test. Check the archive contents, license metadata and SHA-256 digests.

After CI passes on the merged commit and the Studio review is approved, attach the validated archives and checksums to the GitHub prerelease. Use the exact validated commit as the tag target and use the release-candidate changelog for notes.

```sh
gh release create v0.6.0rc1 --target COMMIT --prerelease \
  --title 'AgentBlackBox v0.6.0rc1' --notes-file docs/releases/v0.6.0rc1.md \
  dist/*.whl dist/*.tar.gz dist/SHA256SUMS
```

## Package index

The distribution name `agentblackbox` is already registered on PyPI by a separate project. Select a distinct distribution name or obtain documented ownership before configuring publishing. Keep the import package stable if the distribution name changes.

Once a name is approved, use PyPI Trusted Publishing with a dedicated GitHub environment and required reviewer. Build and smoke-test distributions in a separate job with read-only repository permissions. A manually dispatched release job can download those artifacts and request `id-token: write` only in the protected publishing job. Restrict dispatch to a reviewed version tag with a matching GitHub release. Publication needs separate approval.
