export type VoiceCommand = "pause" | "resume" | "replay" | "slower" | "faster";
type Action = VoiceCommand | "end" | "video";

// Keep combining marks in Indic scripts. Strip punctuation for comparisons
// only, so the tutor receives the original transcript.
function clean(text: string) {
  return text
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, " ")
    .trim();
}

// Only a complete utterance is a local control. "Why did it stop?" must
// still reach the teacher. Keep common code-switched controls available too.
const shortcuts = new Map<string, Action>();
function register(action: Action, phrases: string) {
  for (const word of phrases.split("|")) shortcuts.set(clean(word), action);
}
register(
  "end",
  "stop listening|stop voice|end voice|end session|end conversation|turn off the mic|turn off the microphone|turn off mic|mute mic|mute the mic|mute my mic|mute the microphone|mute my microphone|disconnect|माइक बंद करो|सुनना बंद करो|মাইক বন্ধ করো|माइक बंद कर|மைக்கை அணைக்கவும்|మైక్ ఆపు|માઇક બંધ કરો|ಮೈಕ್ ಆಫ್ ಮಾಡಿ|മൈക്ക് ഓഫ് ചെയ്യൂ|ਮਾਈਕ ਬੰਦ ਕਰੋ|ମାଇକ୍ ବନ୍ଦ କର",
);
// Always require an explicit target. "Continue" alone resumes the drawing.
for (const action of [
  "continue",
  "resume",
  "play",
  "return to",
  "go back to",
  "back to",
]) {
  for (const target of ["video", "lesson"]) {
    register(
      "video",
      `${action} ${target}|${action} the ${target}|${action} my ${target}`,
    );
  }
}
register(
  "video",
  "वीडियो चलाओ|वीडियो जारी रखो|वीडियो पर वापस जाओ|वीडियो आगे चलाओ|वीडियो चलाइए|वीडियो फिर से चलाओ|वीडियो रिज्यूम करो|वीडियो चालू करो|व्हिडिओ चालू करा|व्हिडिओ पुढे चालवा|ভিডিও চালাও|ভিডিওতে ফিরে যাও|வீடியோவைத் தொடரவும்|வீடியோவை தொடரவும்|வீடியோவை இயக்கு|వీడియో కొనసాగించు|వీడియోకి తిరిగి వెళ్ళు|વિડિયો ચાલુ રાખો|વીડિયો ચાલુ રાખો|ವೀಡಿಯೊ ಮುಂದುವರಿಸಿ|ವಿಡಿಯೋ ಮುಂದುವರಿಸಿ|വീഡിയോ തുടരൂ|വീഡിയോ തുടരുക|ਵੀਡੀਓ ਚਲਾਓ|ਵੀਡੀਓ ਜਾਰੀ ਰੱਖੋ|ଭିଡିଓ ଚଲାଅ|ଭିଡିଓ ଚାଲୁ ରଖ",
);
register(
  "pause",
  "pause|stop|hold on|wait|quiet|time out|stop talking|stop speaking|रुको|रुकिए|रुक जाओ|थामो|থামো|থামুন|थांब|थांबा|நிறுத்து|ఆపు|રોકો|ನಿಲ್ಲಿಸು|നിർത്തൂ|ਰੁਕੋ|ରୁହ",
);
register(
  "resume",
  "go on|resume|continue|keep going|carry on|आगे बढ़ो|जारी रखो|जारी रखें|চালিয়ে যাও|पुढे चालू ठेवा|தொடரவும்|కొనసాగించు|ચાલુ રાખો|ಮುಂದುವರಿಸಿ|തുടരൂ|ਜਾਰੀ ਰੱਖੋ|ଚାଲୁ ରଖ",
);
register(
  "replay",
  "repeat|repeat that|repeat it|replay|say that again|say it again|play that again|play it again|read that again|दोहराओ|फिर से बताओ|दोबारा बोलो|আবার বলো|पुन्हा सांगा|மீண்டும் சொல்லுங்கள்|మళ్ళీ చెప్పు|ફરી કહો|ಮತ್ತೆ ಹೇಳಿ|വീണ്ടും പറയൂ|ਦੁਬਾਰਾ ਦੱਸੋ|ପୁଣି କୁହ",
);
register(
  "slower",
  "slower|slow down|speak slower|speak more slowly|धीरे बोलो|धीरे बोलिए|ধীরে বলো|हळू बोला|மெதுவாக பேசுங்கள்|నెమ్మదిగా చెప్పు|ધીમે બોલો|ನಿಧಾನವಾಗಿ ಹೇಳಿ|പതുക്കെ പറയൂ|ਹੌਲੀ ਬੋਲੋ|ଧୀରେ କୁହ",
);
register(
  "faster",
  "faster|speed up|speak faster|तेज बोलो|तेज़ बोलो|तेज़ बोलिए|দ্রুত বলো|वेगाने बोला|வேகமாக பேசுங்கள்|వేగంగా చెప్పు|ઝડપથી બોલો|ಬೇಗ ಹೇಳಿ|വേഗത്തിൽ പറയൂ|ਤੇਜ਼ ਬੋਲੋ|ଶୀଘ୍ର କୁହ",
);

function commandText(value: string) {
  return value
    .replace(/^(?:(?:hey|okay|ok) )?(?:chalk(?: ai)?|pip)(?: |$)/, "")
    .replace(/^(?:can|could|would) you(?: |$)/, "")
    .replace(/^(?:please|okay|ok)(?: |$)| please$/g, "");
}

export function isVideoCommand(text: string) {
  return shortcuts.get(commandText(clean(text))) === "video";
}

function isEcho(words: string, caption: string) {
  if (
    !caption ||
    !words.includes(" ") ||
    /^(option|answer) [abcd]$/.test(words)
  )
    return false;
  if ((" " + caption + " ").includes(" " + words + " ")) return true;
  const parts = words.split(" ");
  if (parts.length < 5) return false;
  const source = caption.split(" ");
  const pairs = parts
    .slice(1)
    .filter((word, i) =>
      source.some((v, j) => v === parts[i] && source[j + 1] === word),
    );
  return pairs.length / (parts.length - 1) > 0.75;
}

export type VoiceCallbacks = {
  busy: boolean;
  onInterrupt: () => void;
  onQuestion: (text: string) => void;
  onCommand: (action: VoiceCommand) => void;
  onResumeVideo?: () => void;
  onNotice: (text: string) => void;
};

// One gate per microphone session. Saaras can revise a partial many times.
// The transport filters repeated final IDs; this also catches the same
// utterance committed twice with different IDs.
export function makeTurnGate(
  latest: () => VoiceCallbacks,
  show: (text: string) => void,
  end: () => void,
  clock = () => performance.now(),
) {
  let speaking = "";
  let previous = "";
  let echoUntil = 0;
  let last = "";
  let when = -Infinity;
  let interrupted = "";
  let ended = false;

  function setSpeaking(text: string) {
    if (speaking) {
      previous = speaking;
      echoUntil = clock() + 500;
    }
    speaking = clean(text);
  }

  function receive(text: string, final: boolean, id: string) {
    if (ended) return;
    const raw = text.trim();
    const value = clean(raw);
    const phrase = commandText(value);
    const action = shortcuts.get(phrase);
    const now = clock();
    const alreadyInterrupted = interrupted === id;
    if (final) {
      show("");
      interrupted = "";
    }
    if (
      !value ||
      /^(?:um+|uh+|hm+|mm+|erm|ah+|uh huh|mm hmm)$/.test(value) ||
      /^\[(?:music|noise|silence|laughter|background noise)\]$/i.test(raw)
    )
      return;
    const callbacks = latest();
    if (value === last && now - when < 900) return;
    const echoed =
      isEcho(value, speaking) || (now < echoUntil && isEcho(value, previous));
    // A teacher can say “resume the video” while describing the button.
    // A command addressed explicitly to Chalk is still available.
    if (echoed && (!action || action === "video")) return;
    // "Hey Chalk, slow …" may still become a speed command. A premature
    // interruption would throw away the very answer we want to slow down.
    if (!final && [...shortcuts.keys()].some((s) => s.startsWith(phrase)))
      return show(raw);
    if (final && action && (action !== "video" || callbacks.onResumeVideo)) {
      last = value;
      when = now;
      if (action === "end" || action === "video") {
        ended = true;
        end();
        if (action === "video") {
          if (callbacks.busy && !alreadyInterrupted) callbacks.onInterrupt();
          callbacks.onResumeVideo?.();
        }
      } else callbacks.onCommand(action);
      return;
    }
    if (!alreadyInterrupted) {
      if (!final && speaking && !value.includes(" ")) return;
      if (callbacks.busy) {
        interrupted = final ? "" : id;
        callbacks.onInterrupt();
      }
    }
    if (!final) return show(raw);
    last = value;
    when = now;
    if (raw.length > 600)
      return callbacks.onNotice(
        "That question was too long. Try a shorter one.",
      );
    callbacks.onQuestion(raw);
  }

  return { setSpeaking, receive };
}
