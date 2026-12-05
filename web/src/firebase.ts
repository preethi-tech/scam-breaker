import { initializeApp } from "firebase/app";
import { Auth, getAuth, signInAnonymously } from "firebase/auth";

const firebaseConfig = {
  apiKey: import.meta.env.VITE_FIREBASE_API_KEY,
  authDomain: import.meta.env.VITE_FIREBASE_AUTH_DOMAIN,
  projectId: import.meta.env.VITE_FIREBASE_PROJECT_ID,
  storageBucket: import.meta.env.VITE_FIREBASE_STORAGE_BUCKET,
  messagingSenderId: import.meta.env.VITE_FIREBASE_MESSAGING_SENDER_ID,
  appId: import.meta.env.VITE_FIREBASE_APP_ID,
};

export const hasFirebaseConfig = Object.values(firebaseConfig).every((v) => v && v !== "");
let auth: Auth | null = null;
let idToken: string | null = null;

export async function initializeFirebase(): Promise<string | null> {
  if (!hasFirebaseConfig) return null;

  try {
    const app = initializeApp(firebaseConfig);
    auth = getAuth(app);
    const result = await signInAnonymously(auth);
    const token = await result.user.getIdToken();
    idToken = token;
    return token;
  } catch (error) {
    console.error("Firebase sign-in failed:", error);
    return null;
  }
}

export function getToken(): string | null {
  return idToken;
}

export async function refreshToken(): Promise<string | null> {
  if (!auth || !auth.currentUser) return null;
  try {
    const token = await auth.currentUser.getIdToken(true);
    idToken = token;
    return token;
  } catch (error) {
    console.error("Token refresh failed:", error);
    return null;
  }
}
