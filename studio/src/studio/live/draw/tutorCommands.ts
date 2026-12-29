type Activity = "quiz" | "tap" | "connect" | "edge" | "teach";
type Action = Activity | "back" | "forward" | "lesson" | "close";

// Match entire utterances, preserving Indic combining marks on both sides.
function normalize(text: string) {
  return text
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, " ")
    .trim();
}

const commands = new Map<string, Action>();
function register(action: Action, ...groups: string[]) {
  for (const group of groups)
    for (const phrase of group.split("|"))
      commands.set(normalize(phrase), action);
}

register(
  "quiz",
  "test me|quiz me|quiz me on this|test me on this|quick quiz|start a quiz|start quiz|try a quiz|give me a quiz|ask me a question|return to quiz|back to quiz|back to the quiz",
  "मेरा टेस्ट लो|मुझसे सवाल पूछो|क्विज़ शुरू करो|আমাকে প্রশ্ন করো|मला प्रश्न विचारा|என்னிடம் கேள்வி கேளுங்கள்|నన్ను ప్రశ్న అడుగు",
  "મને પ્રશ્ન પૂછો|ನನಗೆ ಪ್ರಶ್ನೆ ಕೇಳಿ|എന്നോട് ചോദ്യം ചോദിക്കൂ|ਮੈਨੂੰ ਸਵਾਲ ਪੁੱਛੋ|ମୋତେ ପ୍ରଶ୍ନ ପଚାର",
);
register(
  "tap",
  "tap quiz|start tap quiz|tap the drawing|tap the answer|find the drawing|point it out|identify the drawing",
  "चित्र पहचानो|ছবি চেনো|चित्र ओळखा|படத்தைக் கண்டுபிடி|బొమ్మను గుర్తించు|ચિત્ર ઓળખો|ಚಿತ್ರ ಗುರುತಿಸಿ|ചിത്രം കണ്ടെത്തൂ|ਤਸਵੀਰ ਪਛਾਣੋ|ଚିତ୍ର ଚିହ୍ନଟ କର",
);
register(
  "connect",
  "match labels|match the labels|connect labels|connect the labels|place the labels|label the drawing|label quiz",
  "लेबल मिलाओ|লেবেল মেলাও|लेबले जुळवा|பெயர்களைப் பொருத்து|పేర్లు జత చేయి|નામ જોડો|ಹೆಸರುಗಳನ್ನು ಹೊಂದಿಸಿ|പേരുകൾ ചേർക്കൂ|ਨਾਮ ਮਿਲਾਓ|ନାମ ମେଳ କର",
);
register(
  "edge",
  "find an edge|spot an edge|find the edge|spot the edge|edge quiz",
  "किनारा ढूँढो|কিনারা খুঁজে বের করো|कड शोधा|விளிம்பைக் கண்டுபிடி|అంచును కనుక్కో|કિનારી શોધો|ಅಂಚನ್ನು ಹುಡುಕಿ|അരിക് കണ്ടെത്തൂ|ਕਿਨਾਰਾ ਲੱਭੋ|ଧାର ଖୋଜ",
);
register(
  "teach",
  "teach back|start teach back|let me teach it back|let me explain|let me explain it|let me explain it back|explain back",
  "मुझे समझाने दो|আমাকে বোঝাতে দাও|मला समजावून सांगू द्या|நான் விளக்குகிறேன்|నేను వివరిస్తాను|મને સમજાવવા દો|ನಾನು ವಿವರಿಸುತ್ತೇನೆ|ഞാൻ വിശദീകരിക്കാം|ਮੈਨੂੰ ਸਮਝਾਉਣ ਦਿਓ|ମୋତେ ବୁଝାଇବାକୁ ଦିଅ",
);
register(
  "back",
  "previous drawing|last drawing|show previous drawing|show the previous drawing|show me the previous drawing|go back to previous drawing|go back to the previous drawing",
  "पिछला चित्र दिखाओ|আগের ছবি দেখাও|मागचे चित्र दाखवा|முந்தைய படத்தைக் காட்டு|మునుపటి బొమ్మ చూపించు|પાછલું ચિત્ર બતાવો|ಹಿಂದಿನ ಚಿತ್ರ ತೋರಿಸಿ|മുമ്പത്തെ ചിത്രം കാണിക്കൂ|ਪਿਛਲੀ ਤਸਵੀਰ ਦਿਖਾਓ|ପୂର୍ବ ଚିତ୍ର ଦେଖାଅ",
);
register(
  "forward",
  "next drawing|show next drawing|show the next drawing|show me the next drawing|go to next drawing|go to the next drawing|go forward to the next drawing",
  "अगला चित्र दिखाओ|পরের ছবি দেখাও|पुढचे चित्र दाखवा|அடுத்த படத்தைக் காட்டு|తర్వాతి బొమ్మ చూపించు|આગલું ચિત્ર બતાવો|ಮುಂದಿನ ಚಿತ್ರ ತೋರಿಸಿ|അടുത്ത ചിത്രം കാണിക്കൂ|ਅਗਲੀ ਤਸਵੀਰ ਦਿਖਾਓ|ପର ଚିତ୍ର ଦେଖାଅ",
);
register(
  "lesson",
  "lesson frame|show lesson frame|show the lesson frame|show me the lesson frame|show paused frame|show the paused frame|back to the lesson frame",
  "पाठ का चित्र दिखाओ|পাঠের ছবি দেখাও|धड्यातले चित्र दाखवा|பாடத்தின் படத்தைக் காட்டு|పాఠంలోని బొమ్మ చూపించు|પાઠનું ચિત્ર બતાવો|ಪಾಠದ ಚಿತ್ರ ತೋರಿಸಿ|പാഠത്തിലെ ചിത്രം കാണിക്കൂ|ਪਾਠ ਦੀ ਤਸਵੀਰ ਦਿਖਾਓ|ପାଠର ଚିତ୍ର ଦେଖାଅ",
);
register(
  "close",
  "close quiz|close the quiz|stop quiz|end quiz|exit quiz|close practice|close activity|close teach back|back to the board|back to board",
  "क्विज़ बंद करो|কুইজ বন্ধ করো|क्विझ बंद करा|வினாடி வினாவை நிறுத்து|క్విజ్ ఆపు|ક્વિઝ બંધ કરો|ಕ್ವಿಜ್ ನಿಲ್ಲಿಸಿ|ക്വിസ് നിർത്തൂ|ਕਵਿਜ਼ ਬੰਦ ਕਰੋ|କୁଇଜ୍ ବନ୍ଦ କର",
);

export function tutorAction(text: string): Action | undefined {
  const command = normalize(text)
    .replace(/^(?:(?:hey|okay|ok) )?(?:chalk(?: ai)?|pip) /, "")
    .replace(/^(?:can|could|would) you /, "")
    .replace(/^(?:please|okay|ok) | please$/g, "");
  return commands.get(command);
}

const english = {
  heading: "What would you like me to clarify?",
  hint: "Tap a detail, type a question, or ask by voice.",
  input: "Ask about the drawing…",
  practice: "Try it on the board",
};

const translations: Record<string, typeof english> = {
  hi: {
    heading: "मैं क्या समझाऊँ?",
    hint: "चित्र में किसी हिस्से पर टैप करें, सवाल लिखें या बोलकर पूछें।",
    input: "चित्र के बारे में पूछें…",
    practice: "बोर्ड पर आज़माएँ",
  },
  bn: {
    heading: "কোন অংশটা বুঝিয়ে দেব?",
    hint: "ছবির কোনো অংশে ট্যাপ করুন, প্রশ্ন লিখুন বা মুখে বলুন।",
    input: "ছবি নিয়ে প্রশ্ন করুন…",
    practice: "বোর্ডে চেষ্টা করুন",
  },
  mr: {
    heading: "कोणता भाग समजावून सांगू?",
    hint: "चित्रातील एखाद्या भागावर टॅप करा, प्रश्न लिहा किंवा बोलून विचारा.",
    input: "चित्राबद्दल विचारा…",
    practice: "फळ्यावर करून पाहा",
  },
  ta: {
    heading: "எந்தப் பகுதியை விளக்க வேண்டும்?",
    hint: "படத்தில் ஒரு பகுதியைத் தொடுங்கள், கேள்வியை எழுதுங்கள் அல்லது பேசிக் கேளுங்கள்.",
    input: "படத்தைப் பற்றிக் கேளுங்கள்…",
    practice: "பலகையில் முயன்று பாருங்கள்",
  },
  te: {
    heading: "ఏ భాగాన్ని వివరించాలి?",
    hint: "చిత్రంలో ఒక భాగాన్ని తాకండి, ప్రశ్న రాయండి లేదా మాట్లాడి అడగండి.",
    input: "చిత్రం గురించి అడగండి…",
    practice: "బోర్డుపై ప్రయత్నించండి",
  },
  gu: {
    heading: "કયો ભાગ સમજાવું?",
    hint: "ચિત્રના કોઈ ભાગ પર ટૅપ કરો, પ્રશ્ન લખો અથવા બોલીને પૂછો.",
    input: "ચિત્ર વિશે પૂછો…",
    practice: "બોર્ડ પર અજમાવો",
  },
  kn: {
    heading: "ಯಾವ ಭಾಗವನ್ನು ವಿವರಿಸಲಿ?",
    hint: "ಚಿತ್ರದ ಒಂದು ಭಾಗವನ್ನು ಸ್ಪರ್ಶಿಸಿ, ಪ್ರಶ್ನೆ ಬರೆಯಿರಿ ಅಥವಾ ಮಾತನಾಡಿ ಕೇಳಿ.",
    input: "ಚಿತ್ರದ ಬಗ್ಗೆ ಕೇಳಿ…",
    practice: "ಬೋರ್ಡ್ ಮೇಲೆ ಪ್ರಯತ್ನಿಸಿ",
  },
  ml: {
    heading: "ഏത് ഭാഗമാണ് വിശദീകരിക്കേണ്ടത്?",
    hint: "ചിത്രത്തിലെ ഒരു ഭാഗത്ത് തൊടുക, ചോദ്യം എഴുതുക അല്ലെങ്കിൽ നേരിട്ട് ചോദിക്കുക.",
    input: "ചിത്രത്തെക്കുറിച്ച് ചോദിക്കൂ…",
    practice: "ബോർഡിൽ ശ്രമിക്കൂ",
  },
  pa: {
    heading: "ਮੈਂ ਕਿਹੜਾ ਹਿੱਸਾ ਸਮਝਾਵਾਂ?",
    hint: "ਤਸਵੀਰ ਦੇ ਕਿਸੇ ਹਿੱਸੇ ਉੱਤੇ ਟੈਪ ਕਰੋ, ਸਵਾਲ ਲਿਖੋ ਜਾਂ ਬੋਲ ਕੇ ਪੁੱਛੋ।",
    input: "ਤਸਵੀਰ ਬਾਰੇ ਪੁੱਛੋ…",
    practice: "ਬੋਰਡ ਉੱਤੇ ਅਜ਼ਮਾਓ",
  },
  od: {
    heading: "କେଉଁ ଅଂଶ ବୁଝାଇବି?",
    hint: "ଚିତ୍ରର କୌଣସି ଅଂଶରେ ଟ୍ୟାପ୍ କରନ୍ତୁ, ପ୍ରଶ୍ନ ଲେଖନ୍ତୁ କିମ୍ବା କହି ପଚାରନ୍ତୁ।",
    input: "ଚିତ୍ର ବିଷୟରେ ପଚାରନ୍ତୁ…",
    practice: "ବୋର୍ଡରେ ଚେଷ୍ଟା କରନ୍ତୁ",
  },
};

export function tutorCopy(language: string) {
  const code = language.toLowerCase().split(/[-_]/)[0];
  return translations[code === "or" ? "od" : code] ?? english;
}
