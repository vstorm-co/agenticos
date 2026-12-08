/**
 * How many tokens the usage ring divides by, or `null` when it draws no share.
 *
 * The agent's listed window and a picked model's recorded length are both
 * ceilings. Long conversations compacts against the agent's window, so a ring
 * that ignores it stays near empty while the history is already being
 * summarised. The provider refuses a request past the model's own length, so
 * the model's window still wins when it is the tighter one. With no model
 * picked, the agent's window stands alone. A picked profile that recorded no
 * length draws no share: a percentage against an assumed window is a guess.
 */
export function contextWindowDenominator(
  agentWindow: number | null,
  profilePicked: boolean,
  profileWindow: number | null,
): number | null {
  if (profilePicked) {
    if (agentWindow !== null && profileWindow !== null) {
      return Math.min(agentWindow, profileWindow);
    }
    return profileWindow;
  }
  return agentWindow;
}
