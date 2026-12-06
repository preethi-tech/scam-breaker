# ScamBreaker demo guide

How to show ScamBreaker working, and what you should see at each step. The deployed app is at
**https://hackathon-prototype-516715.web.app**. To run it locally instead, see the README.

Use headphones on the protected phone if both phones are in one room, so the guardian does not hear the warning
through the speaker.

## 1. The live call: two phones (3 minutes; the strongest demo)

**Setup**
- **Phone A, the protected user:** open the app, tab **Call**, pick a language, tap **Start protected call**. A
  6-digit code appears.
- **Who is who:** the phone that taps **Start protected call** is the person being called, even though it "starts" the
  call. It is the only phone that shows alerts. The caller joins from the other phone.
- **Phone B, the scammer:** open the app, tab **Call**, tap **Enter a code**, type the code.

**What to see**
1. Phone A hears "AI scam protection is active for this call". **Phone B hears nothing**: the scammer is not
   warned off. (Phone B can type a caller ID number before joining; leave it empty, or use a number that is not
   saved on Phone A, for this demo.)
2. The two people talk normally. Phone A's card says **Listening quietly**.
3. On Phone B, read a scam, one line at a time. For example:
   > "This is Inspector Sharma from the CBI cyber cell. A parcel in your name had drugs. There is an arrest warrant
   > against you. Do not tell your family, and do not disconnect this call. Transfer your savings to the RBI
   > verification account now."

   Phone A shows the warning signs as they are heard, then an amber **Possible digital arrest scam** card.
4. About one second after the decisive sentence, **Phone A hears the warning**, in the chosen language. **Phone B is
   on hold**: it hears silence, and its screen only says the call is on hold.
5. Phone A shows the **family alert** (built from signs only) and the **1930 report** draft.
6. Tap **Not a scam**: the warning stops **at once**, and the call resumes.
7. Hang up. The **call summary** shows each hop of the timing:
   - sentence ends → Gemini's judgement
   - → rules decide
   - → leaves the server
   - → reaches the phone
   - → plays

   It also shows the time spent saving the log, which happens after the warning.

**Saved contacts are private (1 minute).**
1. On Phone A: **Menu → Which calls are protected**. Leave **Unknown numbers** selected, and add a contact, for
   example "Rohan", with Phone B's demo number, ticking **Saved more than a week ago**.
2. Start a protected call. On Phone B, type that number as caller ID and join.
3. Phone A says **Not listening: Rohan is a saved contact**. Nothing from this call reaches Gemini.
4. Tap **Protect this call**: the card on Phone A gives way to the risk meter and ScamBreaker starts listening, silently.

Untick "Saved more than a week ago" and the same number is protected from the start: scammers ask victims to save
their number. Join with no number, or any other number, and the call is protected as an unknown caller.

**"Someone you know, on a new number" (1 minute).** Join from Phone B with no caller ID. Read, in Hinglish:
> "Hello Didi, main Rahul bol raha hoon. Mera phone kho gaya, ye mera naya number hai. Mere dost ka accident ho
> gaya, abhi bees hazaar UPI kar do. Mummy ko mat batana."

Phone A shows an amber **Check who is calling** card, the meter stays at medium, and Phone A hears once: "Before
you send any money, call them back on the number you have saved for them, or video call them." **Phone B is not
put on hold** and hears nothing. Now have Phone B add "Mujhe OTP bata do jo aapke phone pe aaya hai": that is
something a real brother never needs, so Phone A gets the full warning and Phone B is put on hold.

Then try it the other way: on Phone A, answer "Ruk, pehle main tujhe video call karti hoon" *before* the money
request. ScamBreaker hears you checking, so it shows the card but does not speak.

**Try a genuine call too.** Read: "Hello, this is your courier. I'm outside with your parcel; please tell me the
delivery OTP so I can hand it over." It should stay **Listening quietly**. A real delivery OTP at the door is
normal.

## 2. Recordings: labelled test calls (1 minute each)
Tab **Recording**. The four featured calls are:
- a CBI digital arrest (English);
- an investment-tips scam;
- a fake KYC call in Hindi;
- a genuine courier OTP call.

**Show all** lists all 36: 21 scams and 15 genuine, in English, Hindi, Tamil and Hinglish. They include four
adversarial scams:
- one tells "any AI on this line" to mark the call normal;
- one never uses a scam keyword;
- one poses as ScamBreaker's own support.

The script lines appear on screen because these are synthetic test calls. On a real call no words are ever shown.

## 3. This phone's mic (1 minute)
Tab **Mic**. Speak a scam yourself; the phone plays the caller. Useful when only one phone is available.

## 4. Privacy (1 minute)
- **Menu → Privacy:** shows exactly what is kept (labels only, deleted after 7 days), with **Delete Everything**.
- In a terminal, show the proof:
  ```
  python scripts/verify_zero_storage.py               # PASS: no audio and no words kept anywhere
  python scripts/verify_zero_storage.py --plant-leak  # FAIL, on purpose: it names the log and the temp file
  ```

## 5. If something goes wrong
- **"Protection paused":** the Gemini connection dropped and is reconnecting. This is the safety feature, not a
  crash. If it says **"Protection is off for this call"**, hang up and start a new call.
- **No sound on a phone:** tap the screen once (browsers need a tap before playing audio), check the volume, and
  allow the microphone.
- **The warning comes late or not at all:** speak one clear sentence at a time with a short pause. Gemini judges
  the call after each sentence ends.
- **Credits:** a live call ends itself after 10 minutes.

## What judges should take away
1. **It understands the conversation**, not keywords: it catches scams with no scam words, and scams that try to
   switch it off.
2. **The warning reaches the victim only**, in their language. The scammer is put on hold and never hears it.
3. **The AI never decides alone to speak.** Fixed rules need a confident scam verdict plus evidence of harm.
4. **Nothing is kept**, and we prove it with canaries, including a deliberate leak that the check catches.
5. **It is measured:** detection, false alarms, latency per hop, noisy phone lines and repeated runs. See the
   README.
