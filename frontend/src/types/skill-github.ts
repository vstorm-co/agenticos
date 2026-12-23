/** Skills that follow a public GitHub folder, and the updates it brings them. */

/** Why a repository, or a skill's folder in it, could not be read. */
type GitHubProblem =
  | "not_found"
  | "moved"
  | "branch_missing"
  | "skill_missing"
  | "skill_renamed"
  | "invalid_skill"
  | "unsupported_files"
  | "too_large"
  | "rate_limited"
  | "unavailable";

/** What a listing says of a skill that follows GitHub. */
export interface SkillGitHubStatus {
  repository: string;
  /** An update waits for approval. */
  update_available: boolean;
  /** Why the last check could not read the skill. */
  problem: GitHubProblem | null;
  /** Whoever let updates publish by themselves may no longer publish the skill. */
  auto_publish_paused: boolean;
}

/** The followed skills somebody has something to do about, by name. */
export interface GitHubAttention {
  items: { id: string; name: string; github: SkillGitHubStatus }[];
  /** How many there are; `items` may be the first of them. */
  total: number;
}

/** One folder with a `SKILL.md`, as it would be imported. */
export interface GitHubSkillPreview {
  /** Empty for the repository's root. */
  path: string;
  /** Null when `SKILL.md` could not be read as a skill. */
  name: string | null;
  description: string | null;
  files: { name: string; size_bytes: number }[];
  /** Why it cannot be imported. */
  problem: GitHubProblem | "name_taken" | null;
}

export interface GitHubSkillsPreview {
  repository: string;
  branch: string;
  commit_sha: string;
  skills: GitHubSkillPreview[];
  /** How many folders the repository has; `skills` may be the first of them. */
  total: number;
}

export interface GitHubFileChange {
  name: string;
  change: "added" | "changed" | "removed";
  /** Null when removed. */
  size_bytes: number | null;
  /** Null when added. */
  previous_size_bytes: number | null;
}

/** The update waiting for approval, against what is published now. */
export interface GitHubUpdate {
  commit_sha: string;
  found_at: string;
  files: GitHubFileChange[];
  /** Every change is to a visible `.md` or `.txt` file. */
  text_only: boolean;
}

export interface SkillGitHub {
  repository: string;
  branch: string;
  path: string;
  published_commit_sha: string;
  last_checked_at: string;
  problem: GitHubProblem | null;
  auto_publish: "off" | "on" | "paused";
  can_enable_auto_publish: boolean;
  update: GitHubUpdate | null;
}

export interface GitHubFileDiff {
  name: string;
  /** False for a binary or very large file, whose text is not sent. */
  comparable: boolean;
  before: string | null;
  after: string | null;
}
