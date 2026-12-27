import type { Notes } from "./Notes";
import type { AnalysisStatus, Concept, DocumentText } from "./NoteConcepts";

export type Study = {
  document: string;
  mode: "overview" | "teach" | "revision" | "deep";
  concepts: string[];
  first?: number;
  last?: number;
};
export type StudyNotes = Notes & {
  status: AnalysisStatus;
  concepts: Concept[];
  selection: Study;
};
export const defaultQuestion = "Explain the key ideas in my notes";
export const modes: Record<Study["mode"], string> = {
  overview: "Quick overview",
  teach: "Teach me",
  revision: "Exam revision",
  deep: "Deep dive",
};

export function attachNotes(
  detail: DocumentText,
  item: Notes,
  current: StudyNotes | null,
): StudyNotes {
  return {
    ...item,
    title: detail.title,
    pages: detail.pages.length,
    status: detail.status,
    concepts: detail.concepts ?? [],
    selection:
      current?.id === item.id
        ? current.selection
        : { document: item.id, mode: "overview", concepts: [] },
  };
}

// A refresh with a pending submission keeps the exact original payload in
// sessionStorage. Only IDs and options live there, never the PDF or its contents.
export function restoreNotes(selection?: Study): StudyNotes | null {
  return selection
    ? {
        id: selection.document,
        title: "Attached study notes",
        pages: 0,
        createdAt: 0,
        status: "idle",
        concepts: [],
        selection,
      }
    : null;
}

export function inRange(item: StudyNotes, concept: Concept) {
  const { first = 1, last = item.pages } = item.selection;
  return concept.pages.some((p) => p >= first && p <= last);
}

export function prepareStudy(item: StudyNotes): {
  study?: Study;
  issue?: string;
} {
  if (item.status !== "ready" || !item.concepts.length) return {};
  const { first = 1, last = item.pages, concepts } = item.selection;
  if (
    !Number.isInteger(first) ||
    !Number.isInteger(last) ||
    first < 1 ||
    last > item.pages ||
    first > last
  )
    return { issue: "Choose a valid range from page 1 to " + item.pages + "." };
  const choices = item.concepts.filter((c) => inRange(item, c));
  if (!choices.length)
    return { issue: "No key concepts on these pages. Expand the range." };
  const chosen = new Set(concepts);
  const ids = choices.filter((c) => chosen.has(c.id)).map((c) => c.id);
  if (ids.length !== concepts.length)
    return {
      issue: "Uncheck concepts outside the page range or expand the range.",
    };
  if (ids.length > 28)
    return { issue: "Choose up to 28 concepts for one lesson." };
  const study: Study = {
    document: item.id,
    mode: item.selection.mode,
    concepts: ids,
  };
  if (item.selection.first !== undefined || item.selection.last !== undefined)
    Object.assign(study, { first, last });
  return { study };
}
