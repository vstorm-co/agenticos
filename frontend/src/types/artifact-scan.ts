/** What a pattern found in text that agents load points at. */
export type ArtifactThreat =
  "injection" | "role_override" | "exfiltration" | "html_comment" | "invisible_unicode" | "custom";

/** One stretch of a skill's or a context file's text that matched an attack pattern. */
export interface ArtifactFinding {
  /** A field (`description`, `content`) or a file path within a skill (`SKILL.md`). */
  location: string;
  threat: ArtifactThreat;
  pattern: string;
  /** The matched text, at most 80 characters, invisible characters as `U+XXXX`. */
  excerpt: string;
}

/**
 * A pattern match for whoever may edit or apply the source, never a verdict:
 * it blocks nothing, and text with no finding is not thereby safe.
 */
export interface ArtifactScan {
  findings: ArtifactFinding[];
  /** False when the source was longer than the scan reads, or the scan stopped at its findings cap. */
  complete: boolean;
}
