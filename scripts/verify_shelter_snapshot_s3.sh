#!/bin/zsh
set -euo pipefail

if (( $# != 2 )); then
  printf 'Usage: zsh scripts/verify_shelter_snapshot_s3.sh SNAPSHOT_JSON EVIDENCE_DIRECTORY\n' >&2
  exit 2
fi
umask 077
raahat_snapshot="$1"
raahat_work="$2"
mkdir -p "$raahat_work"
: "${AWS_PROFILE:=raahat-relay}"
: "${AWS_REGION:=ap-south-1}"
: "${RAAHAT_STACK_NAME:=raahat-demo}"
export AWS_PROFILE AWS_REGION AWS_CLI_AUTO_PROMPT=off AWS_PAGER=''
raahat_bucket="$(aws cloudformation describe-stacks --stack-name "$RAAHAT_STACK_NAME" --query "Stacks[0].Outputs[?OutputKey=='SnapshotBucket'].OutputValue | [0]" --output text)"
[[ "$raahat_bucket" == ${RAAHAT_STACK_NAME}-snapshots-* ]]
raahat_id="$(jq -er .snapshotId "$raahat_snapshot")"
raahat_key="directory/$raahat_id.json"
if [[ "$raahat_id" != dusib-jama-masjid-2026-12-16-* ]]; then
  printf 'This verification script expects the reviewed 16 December Phase 3 snapshot.\n' >&2
  exit 2
fi
jq -e '.schemaVersion == 1 and .classification == "PUBLIC_DIRECTORY_CONTEXT" and (.shelters | length == 6)' \
  "$raahat_snapshot" > /dev/null
raahat_sha="$(shasum -a 256 "$raahat_snapshot" | cut -d ' ' -f 1)"
raahat_checksum="$(openssl dgst -sha256 -binary "$raahat_snapshot" | openssl base64 -A)"
aws s3api get-public-access-block --bucket "$raahat_bucket" --output json > "$raahat_work/public-access.json"
aws s3api get-bucket-versioning --bucket "$raahat_bucket" --output json > "$raahat_work/versioning.json"
aws s3api get-bucket-policy-status --bucket "$raahat_bucket" --output json > "$raahat_work/policy-status.json" 2> "$raahat_work/policy-error.txt" || {
  rg -q '\(NoSuchBucketPolicy\)' "$raahat_work/policy-error.txt"
  printf '{"PolicyStatus": {"IsPublic": false}}\n' > "$raahat_work/policy-status.json"
}
jq -e '.PublicAccessBlockConfiguration | .BlockPublicAcls and .IgnorePublicAcls and .BlockPublicPolicy and .RestrictPublicBuckets' "$raahat_work/public-access.json" > /dev/null
jq -e '.Status == "Enabled"' "$raahat_work/versioning.json" > /dev/null
jq -e '.PolicyStatus.IsPublic == false' "$raahat_work/policy-status.json" > /dev/null
if ! aws s3api put-object --bucket "$raahat_bucket" --key "$raahat_key" --body "$raahat_snapshot" \
  --content-type application/json --if-none-match '*' --checksum-algorithm SHA256 \
  --checksum-sha256 "$raahat_checksum" --metadata "sha256=$raahat_sha" --output json \
  > "$raahat_work/put.json" 2> "$raahat_work/put-error.txt"; then
  if ! rg -q '\(PreconditionFailed\)' "$raahat_work/put-error.txt"; then
    cat "$raahat_work/put-error.txt" >&2
    exit 1
  fi
  aws s3api head-object --bucket "$raahat_bucket" --key "$raahat_key" --checksum-mode ENABLED \
  --output json > "$raahat_work/put.json"
fi
raahat_version="$(jq -er '.VersionId | select(type == "string" and . != "" and . != "null")' "$raahat_work/put.json")"
aws s3api get-object --bucket "$raahat_bucket" --key "$raahat_key" --version-id "$raahat_version" \
  --checksum-mode ENABLED "$raahat_work/readback.json" --output json > "$raahat_work/readback-meta.json"
cmp "$raahat_snapshot" "$raahat_work/readback.json"
jq -e --arg version "$raahat_version" --arg sha "$raahat_sha" --arg checksum "$raahat_checksum" \
  '.VersionId == $version and .Metadata.sha256 == $sha and .ChecksumSHA256 == $checksum and .ServerSideEncryption == "AES256"' \
  "$raahat_work/readback-meta.json" > /dev/null
if aws s3api head-object --bucket "$raahat_bucket" --key "$raahat_key" --version-id "$raahat_version" \
  --no-sign-request --output json > "$raahat_work/anonymous.json" 2> "$raahat_work/anonymous-error.txt"; then
  printf 'Unexpected anonymous object access.\n' >&2
  exit 1
fi
rg -q '\(403\)|Forbidden|AccessDenied' "$raahat_work/anonymous-error.txt"
jq -e '
  .classification == "PUBLIC_DIRECTORY_CONTEXT"
  and (.shelters | length) == 6
  and ([.shelters[] | select(.directoryCode == "99" and .occupancyCode == "099")] | length) == 1
  and ([.shelters[] | select(.directoryCode == "113" and .listedCapacity == 50 and .revisedCapacity == 20
    and .observation.date == "2026-12-16" and .observation.shift == "NIGHT" and .observation.occupancy == 26)] | length) == 1
  and ([.shelters[] | select(.currentAvailability != "UNKNOWN" or has("offerId") or has("offeredTotal"))] | length) == 0
  and ([.shelters[] | select(.directoryCode == "540" and .observation.occupancy == null)] | length) == 1
' "$raahat_work/readback.json" > /dev/null
jq -n --arg key "$raahat_key" --arg version "$raahat_version" --arg sha256 "$raahat_sha" \
  --arg region "$AWS_REGION" --arg checked_at "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" \
  '{key:$key, versionId:$version, sha256:$sha256, region:$region, readBackMatched:true, publicAccessBlocked:true,
    anonymousReadDenied:true, serverSideEncryption:"AES256", checkedAtUtc:$checked_at}' > "$raahat_work/aws-verification.json"
jq '{key,sha256,region,readBackMatched,publicAccessBlocked,anonymousReadDenied,serverSideEncryption,checkedAtUtc}' "$raahat_work/aws-verification.json"
