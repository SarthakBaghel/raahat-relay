# Raahat Relay

Raahat Relay is a winter shelter coordination simulation for WeMakeDevs × AWS Winter Hacks. It follows a fictional family while its shelter options change. All invitations are private and every Phase 1 case is synthetic.

Phase 1 ships a responsive board with coordinator and volunteer reads, a public health endpoint, short-lived role-scoped invitations and HTTP request tracing. The backend runs on API Gateway, Lambda and DynamoDB. Amplify Hosting serves the static frontend. The private S3 snapshot bucket is reserved for the later source data.

## Local checks

From the repository root, run the route, expiry and invitation scope tests.

```sh
python3.13 -m unittest discover -s tests -v
sam validate --template-file template.yaml --region ap-south-1
sam build --template-file template.yaml
npm --prefix frontend ci
npm --prefix frontend run build
```

Supply the backend origin as `VITE_API_URL` for a deployed build. The Amplify and local origins must match the API's `AllowedOrigins` parameter exactly.

## Testing a deployed stack

Run `python3.13 scripts/seed_phase1.py --help` for fixture options. The seeder creates two isolated runs for role and cross-run checks. Save the generated file outside the repository. The file contains temporary invitation links. Use `python3.13 scripts/phase1_smoke.py --help` to exercise health, CORS, scope isolation and repeat board reads. Match its request IDs to the Lambda log group. Review the phone layout with a private volunteer invite. If a macOS Python installation lacks a default CA bundle, run the smoke checks with `SSL_CERT_FILE=/etc/ssl/cert.pem`.

The current entry contains no real placement data. No application endpoint can write or reserve capacity in Phase 1.
