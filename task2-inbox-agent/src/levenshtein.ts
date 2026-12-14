/**
 * Compute standard Levenshtein edit distance between two strings.
 */
export function levenshteinDistance(a: string, b: string): number {
  if (a === b) return 0;
  if (a.length === 0) return b.length;
  if (b.length === 0) return a.length;

  // Keep the inner array sized to the shorter string.
  let s1 = a;
  let s2 = b;
  if (s1.length < s2.length) {
    s1 = b;
    s2 = a;
  }

  let prev = new Array<number>(s2.length + 1);
  let curr = new Array<number>(s2.length + 1);

  for (let j = 0; j <= s2.length; j++) {
    prev[j] = j;
  }

  for (let i = 1; i <= s1.length; i++) {
    curr[0] = i;
    const ch1 = s1.charCodeAt(i - 1);
    for (let j = 1; j <= s2.length; j++) {
      const cost = ch1 === s2.charCodeAt(j - 1) ? 0 : 1;
      curr[j] = Math.min(
        prev[j] + 1,      // deletion
        curr[j - 1] + 1,  // insertion
        prev[j - 1] + cost // substitution
      );
    }
    const tmp = prev;
    prev = curr;
    curr = tmp;
  }

  return prev[s2.length];
}

/**
 * Compute normalized Levenshtein edit distance in [0.0, 1.0].
 */
export function normalizedEditDistance(aiDraft: string, finalText: string): number {
  const maxLen = Math.max(aiDraft.length, finalText.length);
  if (maxLen === 0) return 0;
  const dist = levenshteinDistance(aiDraft, finalText);
  return Number((dist / maxLen).toFixed(4));
}
