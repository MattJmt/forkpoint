# Follow-up pairs (docs/protocol.md, 2026-12-06)

## all follow-up pairs

| method | n | top-1 | top-3 | top-3 Wilson 95% |
|---|---|---|---|---|
| v1 frozen | 12 | 1/12 (8%) | 3/12 (25%) | 9%–53% |
| v2 (sum + no suppression) | 12 | 1/12 (8%) | 3/12 (25%) | 9%–53% |
| v2a (no suppression only) | 12 | 1/12 (8%) | 3/12 (25%) | 9%–53% |
| plain text diff | 12 | 2/12 (17%) | 4/12 (33%) | 14%–61% |
| Opus 5.5 B2 | 12 | 0/12 (0%) | 4/12 (33%) | 14%–61% |

## content failures only (run ended on `done`)

| method | n | top-1 | top-3 | top-3 Wilson 95% |
|---|---|---|---|---|
| v1 frozen | 6 | 1/6 (17%) | 1/6 (17%) | 3%–56% |
| v2 (sum + no suppression) | 6 | 1/6 (17%) | 1/6 (17%) | 3%–56% |
| v2a (no suppression only) | 6 | 1/6 (17%) | 1/6 (17%) | 3%–56% |
| plain text diff | 6 | 1/6 (17%) | 1/6 (17%) | 3%–56% |
| Opus 5.5 B2 | 6 | 0/6 (0%) | 3/6 (50%) | 19%–81% |

## random pairs only (undrawn tasks)

| method | n | top-1 | top-3 | top-3 Wilson 95% |
|---|---|---|---|---|
| v1 frozen | 6 | 0/6 (0%) | 2/6 (33%) | 10%–70% |
| v2 (sum + no suppression) | 6 | 0/6 (0%) | 2/6 (33%) | 10%–70% |
| v2a (no suppression only) | 6 | 0/6 (0%) | 2/6 (33%) | 10%–70% |
| plain text diff | 6 | 1/6 (17%) | 3/6 (50%) | 19%–81% |
| Opus 5.5 B2 | 6 | 0/6 (0%) | 1/6 (17%) | 3%–56% |

