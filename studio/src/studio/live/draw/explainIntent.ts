// Called only on a submitted message or a final voice utterance. A learner
// may pause between sentences without asking for feedback on half an answer.
export function explainIntent(text: string) {
  const command = text
    .normalize("NFKC")
    .toLowerCase()
    .replace(/[^\p{L}\p{M}\p{N}]+/gu, " ")
    .trim();
  if (
    /^(?:skip|cancel|close|exit|stop teach back|skip this|छोड़ो|बंद करो)$/.test(
      command,
    )
  )
    return "close";
  if (
    /^(?:finish(?: explaining)?|done|i(?: m| am) done|check (?:it|my (?:answer|explanation))|that s all|हो गया|जाँचो|जवाब जांचो|হয়ে গেছে|झालं|முடிந்தது|అయిపోయింది|થઈ ગયું|ಆಯಿತು|കഴിഞ്ഞു|ਹੋ ਗਿਆ|ସରିଗଲା)$/.test(
      command,
    )
  )
    return "check";
  if (/^(?:try again|start over|clear my answer|फिर से कोशिश)$/.test(command))
    return "restart";
  if (
    /^(?:show me|show me how|explain it|i(?: m| am) stuck|समझाओ)$/.test(command)
  )
    return "explain";
  return "answer";
}
