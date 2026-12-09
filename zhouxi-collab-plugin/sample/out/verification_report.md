# Figure verification report

## Fig1A — control overview
- Source: `ctrl` crop=(4,4,16x16) maker=lin v1
- **Conclusion: VERIFIED** — crop pixels match registered hash; no open annotations

## Fig2B — treated field, upper-left
- Source: `sliceA` crop=(12,8,20x16) maker=lin v1
- **Conclusion: VERIFIED** — crop pixels match registered hash; no open annotations
  - [A23710f5b] zhou (concern, closed): Bright blob at crop edge — is it in the raw slice or a stitching artefact?
    - reply lin: Blob is present in raw slice A at (20,15); crop hash re-verified, no stitching.
    - closed by zhou verdict=confirmed_ok

## Fig2C — treated field, lower-right
- Source: `sliceB` crop=(30,20,20x16) maker=lin v1
- **Conclusion: BLOCKED_BY_REVIEW** — open blocking annotations: ['A508ac78c']
  - [A508ac78c] zhou (blocking, open): Crop looks shifted vs caption 'lower-right quadrant' — please confirm coordinates.

## Fig3A — overlap demo panel
- Source: `sliceA` crop=(14,10,20x16) maker=lin v1
- **Conclusion: VERIFIED** — crop pixels match registered hash; no open annotations
