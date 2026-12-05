# ScamBreaker: GCP, Firestore and Firebase setup (do this once, by hand)

Project ID: `hackathon-prototype-516715`
Region used throughout: `asia-south1` (Mumbai) for Firestore and Cloud Run.
Vertex AI Live location is chosen in step 11, because Live availability varies by region.

You run these steps in the VS Code terminal. Claude Code writes the code afterwards.
Never paste a service account key into a chat or commit one to git. This setup uses
Application Default Credentials (ADC) instead, so no key files exist.

---

## 0. Install the tools

| Tool | Check with | Install |
|---|---|---|
| Python 3.11 | `python3 --version` | python.org or `pyenv` |
| Node.js 20+ | `node --version` | nodejs.org |
| Google Cloud CLI | `gcloud --version` | cloud.google.com/sdk/docs/install |
| Firebase CLI | `firebase --version` | `npm install -g firebase-tools` |
| Java 17+ (Firestore emulator only) | `java -version` | any JDK |
| Claude Code | `claude --version` | per Anthropic docs |

## 1. Sign in to Google Cloud

```bash
gcloud auth login
gcloud config set project hackathon-prototype-516715
gcloud auth application-default login
gcloud auth application-default set-quota-project hackathon-prototype-516715
gcloud config list          # confirm the project line
```

`gcloud auth login` is for the CLI. `application-default login` creates the ADC that your
Python code (ADK, Firestore) uses locally. You need both.

## 2. Check billing and set a budget alert (protects your $100 credits)

1. Console → Billing → confirm the project is linked to the account holding the credits.
2. Billing → Budgets & alerts → Create budget: scope this project, amount $100, alerts at 50%, 80%, 100%.
   A budget only emails you; it does not stop spending. Check the console daily.

## 3. Enable the APIs

```bash
gcloud services enable \
  aiplatform.googleapis.com run.googleapis.com firestore.googleapis.com \
  firebase.googleapis.com firebasehosting.googleapis.com \
  cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com texttospeech.googleapis.com \
  identitytoolkit.googleapis.com
```

## 4. Create the Firestore database (Native mode)

```bash
gcloud firestore databases create \
  --database="(default)" --location=asia-south1 --type=firestore-native
```

The location cannot be changed later. If this says the database already exists, that is fine.

## 5. Add Firebase to the existing GCP project

1. Open https://console.firebase.google.com → **Add project**.
2. Choose **hackathon-prototype-516715** from the dropdown of existing Google Cloud projects. Do not create a new one.
3. Accept the terms. Turn Google Analytics off (not needed).
4. Confirm: Project settings shows the same project ID.

## 6. Log in to the Firebase CLI and link the repo

```bash
firebase login
firebase projects:list                      # your project must appear
cd scambreaker                              # the repo root
firebase use hackathon-prototype-516715
```

If `firebase use` asks for an alias, call it `default`. This writes `.firebaserc`.
Claude Code will create `firebase.json` itself (Hosting + Firestore config). If you prefer to
do it by hand: `firebase init firestore hosting`, then pick the existing project, use
`infra/firestore.rules` and `infra/firestore.indexes.json`, public directory `web/dist`,
single-page app **Yes**, and **No** to GitHub deploys.

## 7. Register the web app and copy its config

1. Firebase console → Project settings (gear) → **Your apps** → **Web** (`</>`) → nickname `scambreaker-web` → Register. Skip Hosting setup in the wizard.
2. Copy the `firebaseConfig` values into `web/.env.local` (this file is git-ignored):

```
VITE_FIREBASE_API_KEY=...
VITE_FIREBASE_AUTH_DOMAIN=hackathon-prototype-516715.firebaseapp.com
VITE_FIREBASE_PROJECT_ID=hackathon-prototype-516715
VITE_FIREBASE_APP_ID=...
VITE_API_BASE=http://localhost:8080
```

These web config values are not secrets, but keep them out of the repo anyway.

## 8. Turn on anonymous sign-in

Firebase console → Build → Authentication → **Get started** → Sign-in method → **Anonymous** → Enable → Save.
The app signs each demo user in anonymously, and the backend checks that token.

## 9. Set Firestore TTL policies (automatic deletion)

```bash
gcloud firestore fields ttls update expireAt --collection-group=sessions  --enable-ttl --async
gcloud firestore fields ttls update expireAt --collection-group=cue_logs  --enable-ttl --async
gcloud firestore fields ttls update expireAt --collection-group=alerts    --enable-ttl --async
gcloud firestore fields ttls list
```

Things to know:
- Only one TTL field per collection group, so every document carries a field named `expireAt`.
- TTL does not delete subcollections, so keep these collections top-level (the build prompt does).
- Deletion is not immediate; Google's docs say data is typically deleted within about 24 hours of expiry. The
  "Delete Everything" button therefore deletes explicitly and does not rely on TTL.
- The policy can take 10+ minutes to become active.

## 10. Service accounts and roles

```bash
PROJECT=hackathon-prototype-516715
gcloud iam service-accounts create scambreaker-run --display-name="ScamBreaker Cloud Run"
SA=scambreaker-run@$PROJECT.iam.gserviceaccount.com
gcloud projects add-iam-policy-binding $PROJECT --member="serviceAccount:$SA" --role="roles/aiplatform.user"
gcloud projects add-iam-policy-binding $PROJECT --member="serviceAccount:$SA" --role="roles/datastore.user"
```

The Cloud Run service runs as this account, so it needs no key file. Your own login (ADC) is used locally.
Your user needs `roles/run.admin`, `roles/cloudbuild.builds.editor`, `roles/iam.serviceAccountUser`
and `roles/artifactregistry.writer` (project owners already have these).

## 11. Pick the Vertex AI location for Gemini Live

Live availability differs by region. Test before building:

```bash
export GOOGLE_GENAI_USE_VERTEXAI=TRUE
export GOOGLE_CLOUD_PROJECT=hackathon-prototype-516715
export GOOGLE_CLOUD_LOCATION=us-central1     # try this first; try asia-south1 if you want Mumbai
export GEMINI_LIVE_MODEL=gemini-3.8-live
```

Claude Code's first milestone writes `scripts/check_gcp.py`, which tests ADC, Firestore read/write/delete
and a Live API connection with a text turn. Record the location that works in `.env` and
use it everywhere. If the Live connection fails in every region, check that the model name is current in the
Vertex AI model garden and that your project has access.

## 12. Firestore emulator (for tests with no cloud cost)

```bash
firebase setup:emulators:firestore
firebase emulators:start --only firestore     # port 8081 in firebase.json
export FIRESTORE_EMULATOR_HOST=localhost:8081
```

## 13. Start Claude Code

1. Put the starter files from `scambreaker-starter.zip` into the repo, and `ScamBreaker_Claude_Code_Build_Prompt.md` at the repo root.
2. `git init` and make a first commit. Add `.gitignore` with `.env`, `web/.env.local`, `*.pcm`, `*.wav`, `node_modules`, `.venv`, `__pycache__`.
3. In VS Code, open the terminal in the repo root and run `claude`.
4. Press Shift+Tab to enter plan mode, then send: *"Read ScamBreaker_Claude_Code_Build_Prompt.md in full. Do not code yet. Reply with a milestone plan and any questions."*
5. Approve the plan, then build one milestone at a time. Commit after each green test run.

## 14. Deploy (after the build is working locally)

```bash
gcloud builds submit --config infra/cloudbuild.yaml
firebase deploy --only firestore:rules,firestore:indexes
cd web && npm run build && cd ..
firebase deploy --only hosting
```

Firebase Hosting does not proxy WebSockets, as far as I know, so the web app connects straight to the
Cloud Run `wss://` URL. Put that URL in `VITE_API_BASE` before building the web app.
For demo day set Cloud Run `--min-instances=1` to avoid a cold start, then set it back to 0 after.

## Sources
- Firestore TTL: https://firebase.google.com/docs/firestore/ttl
- `gcloud firestore fields ttls update`: https://docs.cloud.google.com/sdk/gcloud/reference/firestore/fields/ttls/update
- Firebase CLI: https://firebase.google.com/docs/cli
- Firebase Hosting quickstart: https://firebase.google.com/docs/hosting/quickstart
- ADK bidi-streaming guide: https://adk.dev/streaming/dev-guide/part1
