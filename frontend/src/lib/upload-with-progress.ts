import { ApiError, apiClient, UploadNetworkError } from "./api-client";

/** The API client replays this exact form once after a successful session refresh. */
export async function postWithProgress(
  path: string,
  body: FormData,
  {
    organizationId,
    onPercent,
    failed,
  }: { organizationId: string | null; onPercent: (percent: number | null) => void; failed: string },
): Promise<unknown> {
  try {
    return await apiClient.upload<unknown>(path, body, {
      organizationId,
      onProgress: (fraction) => onPercent(Math.min(100, Math.round(fraction * 100))),
      onIndeterminate: () => onPercent(null),
    });
  } catch (error) {
    if (error instanceof UploadNetworkError) throw new ApiError(0, failed);
    throw error;
  }
}
