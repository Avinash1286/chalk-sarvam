import type { Cue } from "./moment";

const questions: Record<string, (topic: string) => string> = {
  "en-IN": (t) =>
    `How would you explain ${t || "what’s happening here"} in your own words?`,
  "hi-IN": (t) => `आप ${t || "इस बात"} को अपने शब्दों में कैसे समझाएँगे?`,
  "bn-IN": (t) => `তুমি ${t || "এই বিষয়টা"} নিজের ভাষায় কীভাবে বোঝাবে?`,
  "mr-IN": (t) => `तुम्ही ${t || "हा भाग"} तुमच्या शब्दांत कसा समजावून सांगाल?`,
  "ta-IN": (t) =>
    `${t ? t + " பற்றி" : "இதை"} உங்கள் சொந்த வார்த்தைகளில் எப்படி விளக்குவீர்கள்?`,
  "te-IN": (t) => `${t ? t + " గురించి" : "ఈ విషయాన్ని"} మీ సొంత మాటల్లో ఎలా వివరిస్తారు?`,
  "gu-IN": (t) => `તમે ${t || "આ વાત"} તમારા શબ્દોમાં કેવી રીતે સમજાવશો?`,
  "kn-IN": (t) => `${t ? t + " ಬಗ್ಗೆ" : "ಈ ವಿಷಯವನ್ನು"} ನಿಮ್ಮ ಮಾತುಗಳಲ್ಲಿ ಹೇಗೆ ವಿವರಿಸುತ್ತೀರಿ?`,
  "ml-IN": (t) => `${t || "ഈ ആശയം"} നിങ്ങളുടെ സ്വന്തം വാക്കുകളിൽ എങ്ങനെ വിശദീകരിക്കും?`,
  "pa-IN": (t) => `ਤੁਸੀਂ ${t || "ਇਹ ਗੱਲ"} ਆਪਣੇ ਸ਼ਬਦਾਂ ਵਿੱਚ ਕਿਵੇਂ ਸਮਝਾਓਗੇ?`,
  "od-IN": (t) => `ଆପଣ ${t || "ଏହି କଥାଟିକୁ"} ନିଜ ଭାଷାରେ କିପରି ବୁଝାଇବେ?`,
};

// Name the visible concept without quoting the narration that explains it.
export function teachPrompt(cue: Cue): string {
  const ask = questions[cue.language] ?? questions["en-IN"];
  for (const raw of [cue.heading, cue.title]) {
    const text = raw.replace(/\s+/gu, " ").trim();
    const topic = text.replace(/[\s.?!。？！।॥…:;]+$/u, "");
    if (
      !/[\p{L}\p{N}]/u.test(topic) ||
      topic === "Saved lesson" ||
      /[?？]/u.test(topic)
    )
      continue;
    if (
      cue.language === "en-IN" &&
      /^(how|why|what|where|when) (do|does|did|is|are|was|were|can|could|would|will)\b/i.test(
        topic,
      )
    )
      return topic + "?";
    if (/[?？]/u.test(text)) {
      // A lesson may keep its original English title after localization.
      if (cue.language !== "en-IN" && !/[\u0900-\u0d7f]/u.test(topic)) continue;
      return topic + "?";
    }
    return ask(`“${topic}”`);
  }
  return ask("");
}
