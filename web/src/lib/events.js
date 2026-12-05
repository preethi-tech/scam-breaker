// First byte of every binary frame; the rest is 16-bit little-endian mono PCM.
export const FRAME_CALLER = 1; // 16 kHz caller audio
export const FRAME_WHISPER = 2; // 24 kHz model audio, user only
export const FRAME_NOTICE = 3; // 16 kHz "protection is active" notice
export const FRAME_USER = 4; // 16 kHz protected user's voice, sent to the caller's device in a live call
/** What a detected cue means for the user. Built from the cue type only: no words from the call are shown. */
export const CUE_INFO = {
    AUTHORITY_CLAIM: {
        label: "Claims to be an official",
        advice: "Police, government offices and banks never settle a case or ask for money over a call.",
    },
    THREAT: {
        label: "Threatened you",
        advice: "No one can arrest you, block your account or leak anything to force a payment by phone. Hang up.",
    },
    SECRECY_DEMAND: {
        label: "Asked you to keep it secret",
        advice: "Scammers keep you alone. Tell your family now.",
    },
    DONT_HANG_UP: {
        label: "Told you not to hang up",
        advice: "You can always hang up and call back on an official number.",
    },
    URGENCY: {
        label: "Rushing you",
        advice: "A real offer or official will give you time. Pressure to act in minutes is a warning sign.",
    },
    LURE: {
        label: "Offered a prize or easy money",
        advice: "Guaranteed returns, lotteries you never entered and paid task jobs are scams.",
    },
    MONEY_MOVEMENT: {
        label: "Asked you to send money",
        advice: "Never pay a fee, tax or deposit to receive money, and never move money during a call.",
    },
    CREDENTIAL_REQUEST: {
        label: "Asked for an OTP, PIN or card details",
        advice: "No bank or company ever asks for your OTP, PIN or CVV. You never need a PIN to receive money.",
    },
    REMOTE_ACCESS: {
        label: "Asked you to install an app or open a link",
        advice: "Never install an app, share your screen or open a link because a caller asked.",
    },
};
export const cueLabel = (cue) => CUE_INFO[cue]?.label ?? cue;
export function levelFor(score) {
    return score >= 75 ? "high" : score >= 40 ? "medium" : "low";
}
