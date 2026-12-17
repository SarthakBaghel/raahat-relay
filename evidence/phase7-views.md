# Phase 7 role views

The coordinator can review the exact allocation alongside both read-only comparisons. The volunteer can create a group and request departure after acceptance. The caretaker manages a site offer separately from individual referral actions. The role invitation controls the API scope. Public directory records come from the pinned private S3 object and remain separate from staged offers.

The app polls while visible and refreshes after a receipt, conflict, return to the page or reconnection. It blocks stale actions and keeps an unknown command available for retry using its original body and key. The volunteer sees a staged destination instruction only after the current board confirms departure. During an outage or manual review the instruction is hidden.

## Reproduce

Run the local API tests and the TypeScript/Vite build. Set `VITE_API_URL` before building the package for Amplify.

```sh
python3.13 -B -m unittest discover -s tests -v
npm --prefix frontend run build
```

For the hosted check, supply the deployed Amplify origin, API URL and DynamoDB table name. The seeder creates short-lived invitations in a local file. Run the browser test immediately after seeding so it can observe the short-lived offer before and after expiry. The browser test is terminal-driven and produces redacted results and local screenshots. Keep the invitation file and browser profile private.

```sh
raahat_trial_dir="$(mktemp -d)"
python3.13 -B -m scripts.seed_phase7 \
  --table "$raahat_table" --origin "$raahat_origin" \
  --output "$raahat_trial_dir/invites.local.json"
node scripts/phase7_browser.mjs "$raahat_chrome" \
  "$raahat_trial_dir/invites.local.json" "$raahat_api" "$raahat_trial_dir"
```

The browser check compares segments and totals with the live API, changes methods and cases, exercises both mobile-width roles, and verifies an actual stale approval. It simulates a dropped successful response in the browser so the AWS replay can demonstrate the same command and one recorded departure. The desktop browser emulates a 360 px viewport. Physical phone and mobile-data rehearsals are covered separately by Phase 8.
