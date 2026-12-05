import { initializeApp } from "firebase/app";
import { getAuth, onIdTokenChanged, signInAnonymously } from "firebase/auth";
const env = import.meta.env;
const firebaseConfig = {
    apiKey: env.VITE_FIREBASE_API_KEY,
    authDomain: env.VITE_FIREBASE_AUTH_DOMAIN,
    projectId: env.VITE_FIREBASE_PROJECT_ID,
    appId: env.VITE_FIREBASE_APP_ID,
};
/** Without these values the app runs signed out, for a backend started with AUTH_REQUIRED=false. */
export const hasFirebaseConfig = Object.values(firebaseConfig).every(Boolean);
let idToken = null;
let signingIn = null;
/** Signs in anonymously, once. ID tokens expire after an hour; the listener keeps `idToken` current as the SDK refreshes it. */
export function initializeFirebase() {
    signingIn ??= signIn();
    return signingIn;
}
async function signIn() {
    if (!hasFirebaseConfig)
        return;
    const auth = getAuth(initializeApp(firebaseConfig));
    onIdTokenChanged(auth, async (user) => {
        idToken = user ? await user.getIdToken() : null;
    });
    const { user } = await signInAnonymously(auth);
    idToken = await user.getIdToken();
}
export function getToken() {
    return idToken;
}
