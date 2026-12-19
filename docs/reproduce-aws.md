# Optional AWS reproduction

Use your own AWS account and a dedicated test stack. The local unit and comparison checks in the [README](../README.md) run without cloud resources. The hosted verification here creates test resources in the account and region you choose. AWS usage may incur charges. [AWS pricing](https://aws.amazon.com/pricing/)

## Build and deploy

Use AWS CLI v2, AWS SAM CLI, Python 3.13, Node 20, jq, Chrome and an AWS profile with permission to deploy the SAM stack and seed synthetic records. Authenticate that profile in your terminal. The example serves the React app at `http://localhost:5173` and uses the AWS API in your account. Use the same exact origin in the API configuration and client.

```sh
umask 077
raahat_profile=your-review-profile
raahat_region=ap-south-1
raahat_stack=raahat-review
raahat_origin=http://localhost:5173
raahat_revision="$(git rev-parse --short=12 HEAD)"
raahat_temp="$(mktemp -d)"

export AWS_PROFILE="$raahat_profile"
export AWS_REGION="$raahat_region"
export AWS_PAGER=''

sam validate --template-file template.yaml --lint --region "$raahat_region"
sam build --template-file template.yaml
sam deploy --template-file .aws-sam/build/template.yaml \
  --stack-name "$raahat_stack" --region "$raahat_region" \
  --resolve-s3 --capabilities CAPABILITY_IAM \
  --parameter-overrides AllowedOrigins="$raahat_origin" BuildRevision="$raahat_revision"

aws cloudformation describe-stacks --stack-name "$raahat_stack" \
  --query 'Stacks[0].Outputs' --output json > "$raahat_temp/outputs.json"
raahat_api="$(jq -er '.[]|select(.OutputKey=="ApiUrl").OutputValue' "$raahat_temp/outputs.json")"
raahat_table="$(jq -er '.[]|select(.OutputKey=="TableName").OutputValue' "$raahat_temp/outputs.json")"
raahat_log_group="$(jq -er '.[]|select(.OutputKey=="LogGroup").OutputValue' "$raahat_temp/outputs.json")"

curl -fsS "$raahat_api/v1/health"
npm --prefix frontend ci
(cd frontend && VITE_API_URL="$raahat_api" exec node node_modules/vite/bin/vite.js --host localhost --port 5173 --strictPort) &
raahat_frontend_pid=$!
```

The health response should show the configured revision. Check that `http://localhost:5173` loads before running the browser trial in the same shell. The deployed reference uses the same frontend as a production build hosted on Amplify. To deploy your own Amplify build, add that app’s exact origin to `AllowedOrigins` and build with `VITE_API_URL` set to your API.

## Rehearse the handoff

Seed a staged trial in the same shell. The private output file contains expiring bearer links in URL fragments. The terminal-driven Chrome script opens each role in an isolated session. Set `chrome_executable` to the installed Chrome binary, for example `/Applications/Google Chrome.app/Contents/MacOS/Google Chrome` on macOS. Keep the private output out of Git and the video.

```sh
python3.13 -B -m scripts.phase12_trials seed \
  --table "$raahat_table" --origin "$raahat_origin" \
  --profile "$raahat_profile" --region "$raahat_region" \
  --output "$raahat_temp/invites.local.json"

node scripts/phase12_browser.mjs "$chrome_executable" \
  "$raahat_temp/invites.local.json" "$raahat_api" "$raahat_temp"
```

Expect a withdrawn first offer, a waiting instruction during the 30-second gap, fresh approval and acceptance at B, and one confirmed arrival for four people. See the [full AWS regression commands](../evidence/phase14-regression.md) for recovery, authorization, expiry, historical receipts and paired writes. Run the paced API checks and active browser polling separately.

## Add fictional directory context

The app can run without a directory snapshot. To demonstrate the source card on your own deployment, upload the wholly fictional [synthetic snapshot](../fixtures/synthetic-directory-snapshot.json) to your test bucket. Save the object version and configure the Lambda to read that exact version through the stack parameters. Both source URLs in that fixture point to example pages.

```sh
raahat_bucket="$(jq -er '.[]|select(.OutputKey=="SnapshotBucket").OutputValue' "$raahat_temp/outputs.json")"
raahat_key=directory/synthetic-winter-hacks-directory-v1.json
raahat_version="$(aws s3api put-object --bucket "$raahat_bucket" --key "$raahat_key" \
  --body fixtures/synthetic-directory-snapshot.json --content-type application/json \
  --query VersionId --output text)"

sam deploy --template-file .aws-sam/build/template.yaml \
  --stack-name "$raahat_stack" --region "$raahat_region" \
  --resolve-s3 --capabilities CAPABILITY_IAM \
  --parameter-overrides AllowedOrigins="$raahat_origin" BuildRevision="$raahat_revision" \
  DirectorySnapshotKey="$raahat_key" DirectorySnapshotVersion="$raahat_version"
```

In the coordinator view, choose fictional record 901. The directory card should show 38 listed, 21 revised, 17 reported on its sample night and current availability unknown. The dated row supplies no places to the planner.

## Clean up your test account

Stop the local server with `kill "$raahat_frontend_pid"` and discard the temporary invitations once you finish. Trial grants expire, and DynamoDB TTL removes old rows asynchronously. Before deleting your disposable SAM stack, remove the snapshot object versions and delete markers you created in its versioned bucket. Delete only your test stack and check CloudFormation for any resources left behind. Clean up any separate Amplify app and optional SAM artifact resources you created for this review.
