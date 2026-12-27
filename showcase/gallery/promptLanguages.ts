// These localize the public question box only. Lesson availability comes
// from the approved media catalog, never from the private generation API.
export const prompts = {
  English: ["en", "English", "What would you like to understand?"],
  Hindi: ["hi", "हिन्दी", "आप क्या समझना चाहेंगे?"],
  Bengali: ["bn", "বাংলা", "আপনি কী বুঝতে চান?"],
  Marathi: ["mr", "मराठी", "तुम्हाला काय समजून घ्यायचे आहे?"],
  Tamil: ["ta", "தமிழ்", "நீங்கள் எதைப் புரிந்துகொள்ள விரும்புகிறீர்கள்?"],
  Telugu: ["te", "తెలుగు", "మీరు ఏ విషయం అర్థం చేసుకోవాలనుకుంటున్నారు?"],
  Nepali: ["ne", "नेपाली", "तपाईं के बुझ्न चाहनुहुन्छ?"],
  Assamese: ["as", "অসমীয়া", "আপুনি কি বুজিব বিচাৰে?"],
  Gujarati: ["gu", "ગુજરાતી", "તમે શું સમજવા માંગો છો?"],
  Kannada: ["kn", "ಕನ್ನಡ", "ನೀವು ಏನನ್ನು ಅರ್ಥಮಾಡಿಕೊಳ್ಳಲು ಬಯಸುತ್ತೀರಿ?"],
  Malayalam: ["ml", "മലയാളം", "നിങ്ങൾ എന്താണ് മനസ്സിലാക്കാൻ ആഗ്രഹിക്കുന്നത്?"],
  Odia: ["or", "ଓଡ଼ିଆ", "ଆପଣ କ’ଣ ବୁଝିବାକୁ ଚାହୁଁଛନ୍ତି?"],
  Punjabi: ["pa", "ਪੰਜਾਬੀ", "ਤੁਸੀਂ ਕੀ ਸਮਝਣਾ ਚਾਹੁੰਦੇ ਹੋ?"],
  Urdu: ["ur", "اردو", "آپ کیا سمجھنا چاہتے ہیں؟"],
} as const;

export type PromptLanguage = keyof typeof prompts;
export const promptLanguages = Object.keys(prompts) as PromptLanguage[];
