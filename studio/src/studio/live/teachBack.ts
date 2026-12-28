export type LessonLine = {
  scene: number;
  atMs: number;
  endMs: number;
  text: string;
};

export type Feedback = {
  strength: string;
  misconception: string;
  omission: string;
  retry: string;
  source: LessonLine;
};

export type TeachBackResult = {
  lessonId: string;
  attempt: number;
  hasMisconception: boolean;
  hasOmission: boolean;
  hasStrength: boolean;
  scene: number;
  atMs: number;
  evidence: string;
};

export function resultFor(
  lessonId: string,
  attempt: number,
  { strength, misconception, omission, source }: Feedback,
): TeachBackResult {
  return {
    lessonId,
    attempt,
    hasMisconception: !!misconception,
    hasOmission: !!omission,
    hasStrength: !!strength,
    scene: source.scene,
    atMs: source.atMs,
    evidence: source.text,
  };
}

// Learners often pause between sentences. Replace partial utterances in place
// and let them check the transcript before requesting an assessment.
export function dictation(initial: string) {
  const utterances = new Map<number, string>();
  return (id: string, text: string) => {
    utterances.set(Number(id), text.trim());
    return [
      initial.trim(),
      ...Array.from(utterances.entries())
        .sort(([a], [b]) => a - b)
        .map(([, value]) => value),
    ]
      .filter(Boolean)
      .join(" ");
  };
}
