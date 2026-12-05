#!/usr/bin/env bash
# Turn on Firestore TTL for the three collections that hold call data. Documented, not run automatically:
# it changes the cloud project, so run it by hand once (see ScamBreaker_GCP_Firebase_Setup.md, step 9).
#
# Every document in these collections carries expireAt = now + RETENTION_DAYS (default 7).
# TTL deletes expired documents, typically within about 24 hours of expiry, and does not reach subcollections,
# which is why these collections are top-level. "Delete Everything" in the app deletes immediately instead.
set -euo pipefail
PROJECT="${GOOGLE_CLOUD_PROJECT:-hackathon-prototype-516715}"

gcloud firestore fields ttls update expireAt --collection-group=sessions --enable-ttl --async --project="$PROJECT"
gcloud firestore fields ttls update expireAt --collection-group=cue_logs --enable-ttl --async --project="$PROJECT"
gcloud firestore fields ttls update expireAt --collection-group=alerts   --enable-ttl --async --project="$PROJECT"
gcloud firestore fields ttls list --project="$PROJECT"
