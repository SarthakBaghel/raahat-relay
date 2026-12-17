# Phase 4 allocation verification

The planner compares nearest-first, largest-first best fit, and Raahat's exact allocation on the same eligible sites, usable capacity and clock. The exact planner tries whole-group assignments for up to six groups and six sites. It preserves existing commitments. When known distance alone cannot compare candidate solutions, the planner prefers assignments with fewer unknown distances before comparing known metres. Missing distances remain visibly unknown.

## Reproduce

Use the local fixture runner and unit tests from the repository root.

```sh
python3.13 -B -m scripts.phase4_cases
python3.13 -B -m unittest discover -s tests -v
```

For a deployed run, use the API URL, table and log group from the SAM stack outputs, the revision reported by health, and a configured frontend origin. The script writes only synthetic trials to the configured stack. On macOS, set `SSL_CERT_FILE=/etc/ssl/cert.pem` if the Python installation lacks usable root certificates.

```sh
raahat_test_dir="$(mktemp -d)"
python3.13 -B -m scripts.phase4_aws_smoke \
  --api "$raahat_api" --origin "$raahat_origin" --table "$raahat_table" \
  --log-group "$raahat_log_group" --revision "$raahat_revision" \
  --profile "$raahat_profile" --region "$raahat_region" \
  --output "$raahat_test_dir/phase4-aws.json"
```

The test covers both batch previews, a fairness warning, an empty plan from a directory-only fixture, and the last-place approval and replay. It verifies an actual 15-place batch approval through one board update and one receipt. The staggered comparisons use controlled clocks and policy-specific copies of each board. Phase 11 contains the larger workload and synchronized AWS benchmark.

## Fixture outcomes

| Fixture | Nearest first | Best fit | Raahat |
| --- | ---: | ---: | ---: |
| Nine people, batch | 5 | 9 | 9 |
| Fifteen people, batch | 12 | 12 | 15 |
| Nine people, two waves | 5 | 9 | 5 |
| Fifteen people, two waves | 12 | 12 | 12 |

Batch counts are proposed placements. In the two-wave cases, the counts include each policy's earlier fixed commitment and its second-wave proposal. The results use synthetic requests. The best-fit win illustrates the effect of a binding earlier decision when future requests are unknown.

The 20-minute fairness fixture identifies the older family left waiting while two newer pairs fit the same four places. The warning explains this trade-off because that exact swap is feasible in the fixture. These outcomes do not measure confirmed arrivals.

## Recorded results

All 33 local tests passed, including 20 independent exhaustive comparisons. In AWS, both batch previews agreed with the local fixtures and left the board untouched. The 15-person approval reserved all four families in one transaction and one event. In the last-place test, the second coordinator received HTTP 409, G4 remained pending, P2 stayed arrived, and the exact retry recovered the first receipt with the board still at version 1. The directory-only preview stayed empty and its approval was rejected. The Phase 2 smoke test also passed on this deployment. [Recorded results and redacted CloudWatch correlation](phase4-allocation-results.json)
