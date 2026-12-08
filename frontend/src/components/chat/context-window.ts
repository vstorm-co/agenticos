/** The picked profile's window, limited by any explicit compaction override. */
export function contextWindowDenominator(
  profileWindow: number | null,
  compactionWindow: number | null,
): number | null {
  if (profileWindow === null || compactionWindow === null) {
    return profileWindow;
  }
  return Math.min(profileWindow, compactionWindow);
}
