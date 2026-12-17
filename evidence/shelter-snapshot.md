# Phase 3 shelter snapshot

The snapshot contains six manually reviewed Jama Masjid area shelter records. Both published capacities and the dated night observation are kept as separate fields. The snapshot uses a shared approximate neighbourhood point because individual shelter entrances were unverified. The position is for context only. [Landmark reference](https://en.wikipedia.org/wiki/Jama_Masjid,_Delhi)

- Snapshot ID `dusib-jama-masjid-2026-12-16-765c0e925ee2`
- Snapshot SHA-256 `b4604f3f8be8e67991ee8d341ff2830267be861fae84781881274e124038e07b`
- Directory retrieved at `2026-12-17T17:18:41Z` with source SHA-256 `67b4f1ee2305a4b935a3203877afc2f93e0650aeb68595bc4e68e792ab56fa7f`. [DUSIB directory](https://delhishelterboard.in/occupancy-report/index-ag2.php)
- Occupancy report retrieved at `2026-12-17T17:18:47Z` with source SHA-256 `3f00b60064d3f563f3f4465165d5ab8252cf0085cb53518e74d7e8c0dc5a93e4`. [DUSIB dated report](https://delhishelterboard.in/occupancy-report/index-dt.php)

Shelter 113 had listed capacity 50, revised capacity 20, and reported occupancy 26 on the night of 16 December 2026. Current availability remains unknown. Shelter 540's observation for the same shift was missing. Code 99 joined to 099. Shelter 99 is marked Women, which the prototype excludes from automatic matching. Site 101 has General purpose and Male in its name, so it also stays outside automatic matching pending a category review.

The local checks preserved zero separately from missing observations, rejected duplicate normalized codes and checked the report date and shift. The directory-only fixture previewed no placements. Its approval returned 409 without writing a hold or receipt. Carry that fixture into Phase 4.

The dataset contains public directory context. Simulated offers and identities are separate. No operator validation. Authority to hold places, operational adoption and live availability remain unverified. [DUSIB Winter Action Plan](https://delhishelterboard.in/main/wp-content/uploads/2026/11/D-636-Winter-Action-Plan-2026-27.pdf)

## Reproduce the import

Save the two source pages and record each retrieval time. Use the exact capture to reproduce the recorded checksums. New captures may produce a new snapshot. The importer rejects a changed category, missing date or ambiguous join so the input can be reviewed again.

```sh
python3.13 -B scripts/prepare_shelter_snapshot.py \
  --directory "$raahat_directory_html" --occupancy "$raahat_occupancy_html" \
  --directory-retrieved-at "$raahat_directory_time" \
  --occupancy-retrieved-at "$raahat_occupancy_time" \
  --observation-date 2026-12-16 --output "$raahat_snapshot"
python3.13 -B -m unittest discover -s tests -v
```

## S3 verification

The private bucket in Mumbai stored six rows at `directory/dusib-jama-masjid-2026-12-16-765c0e925ee2.json`. The verification retrieved the exact version returned by S3. The downloaded bytes, SHA-256 and object version matched. S3 reported AES-256 server-side encryption. All four bucket public-access blocks were enabled and an unsigned request was denied. The local descriptor retains the version ID for later phases. [Redacted AWS verification](shelter-snapshot-s3.json)

The verification command checks the bucket and conditionally creates the object. If the key already exists, it verifies that object's version and compares the bytes.

```sh
zsh scripts/verify_shelter_snapshot_s3.sh "$raahat_snapshot" "$(mktemp -d)"
```
