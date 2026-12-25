/**
 * API client for skills that follow a public GitHub folder.
 *
 * Importing and publishing both name the commit the person looked at, so a branch that
 * moved in the meantime is refused rather than taken unread.
 */

import { apiClient } from "./api-client";
import type {
  GitHubAttention,
  GitHubFileDiff,
  GitHubSkillsPreview,
  SkillGitHub,
} from "@/types/skill-github";

export function previewGitHubSkills(
  repository: string,
  branch: string | null,
): Promise<GitHubSkillsPreview> {
  return apiClient.post<GitHubSkillsPreview>("/skills/github/preview", { repository, branch });
}

export function importGitHubSkills(
  from: Pick<GitHubSkillsPreview, "repository" | "branch" | "commit_sha">,
  paths: string[],
): Promise<{ skills: { id: string; name: string }[] }> {
  return apiClient.post("/skills/github/import", {
    repository: from.repository,
    branch: from.branch,
    commit_sha: from.commit_sha,
    paths,
  });
}

export function listGitHubAttention(): Promise<GitHubAttention> {
  return apiClient.get<GitHubAttention>("/skills/github/attention");
}

export function getSkillGitHub(skillId: string): Promise<SkillGitHub> {
  return apiClient.get<SkillGitHub>(`/skills/${skillId}/github`);
}

export function getGitHubFileDiff(
  skillId: string,
  commitSha: string,
  name: string,
): Promise<GitHubFileDiff> {
  const query = new URLSearchParams({ name, commit_sha: commitSha });
  return apiClient.get<GitHubFileDiff>(`/skills/${skillId}/github/update/file?${query}`);
}

export function checkSkillGitHub(skillId: string): Promise<SkillGitHub> {
  return apiClient.post<SkillGitHub>(`/skills/${skillId}/github/check`);
}

export function publishSkillGitHub(skillId: string, commitSha: string): Promise<SkillGitHub> {
  return apiClient.post<SkillGitHub>(`/skills/${skillId}/github/publish`, {
    commit_sha: commitSha,
  });
}

export function setSkillGitHubAutoPublish(skillId: string, enabled: boolean): Promise<SkillGitHub> {
  return apiClient.put<SkillGitHub>(`/skills/${skillId}/github/auto-publish`, { enabled });
}

export function unlinkSkillGitHub(skillId: string): Promise<void> {
  return apiClient.delete<void>(`/skills/${skillId}/github`);
}

/** A folder or a file on github.com, as one commit has it. */
export function gitHubAddress(
  kind: "tree" | "blob",
  repository: string,
  commitSha: string,
  path: string,
): string {
  const at = path === "" ? "" : `/${path.split("/").map(encodeURIComponent).join("/")}`;
  return `https://github.com/${repository}/${kind}/${commitSha}${at}`;
}
