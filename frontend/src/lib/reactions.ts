import type { ReactionGroup } from "@/types/chat";

/**
 * What a message can be reacted with - `REACTION_EMOJI` on the server, in the
 * same order. The first six are the row offered on every message; the rest wait
 * behind "more". The server refuses anything else, so the two lists move together.
 */
export const QUICK_REACTIONS = ["👍", "❤️", "😂", "🎉", "😮", "👎"] as const;
export const MORE_REACTIONS = [
  "🙏",
  "👀",
  "✅",
  "🔥",
  "💯",
  "🤔",
  "😕",
  "😢",
  "🙌",
  "👏",
  "🚀",
  "💡",
  "⭐",
  "😅",
  "🤝",
  "👌",
  "❓",
  "❗",
] as const;

/** How many reactors a group names - the server's `PEOPLE_SHOWN`. */
const PEOPLE_SHOWN = 10;

/**
 * A message's groups with the reader's emoji toggled, as the server will answer.
 *
 * Drawn at once rather than after the round trip: a reaction that waits for the
 * network reads as a click that missed. The server's answer replaces it.
 */
export function toggledGroups(
  groups: readonly ReactionGroup[],
  emoji: string,
  me: string,
): ReactionGroup[] {
  const existing = groups.find((group) => group.emoji === emoji);
  if (existing === undefined) {
    return [...groups, { emoji, count: 1, mine: true, people: [me] }];
  }
  if (existing.mine) {
    return groups.flatMap((group) =>
      group.emoji !== emoji
        ? [group]
        : group.count <= 1
          ? []
          : [
              {
                ...group,
                count: group.count - 1,
                mine: false,
                people: group.people.filter((name) => name !== me),
              },
            ],
    );
  }
  return groups.map((group) =>
    group.emoji !== emoji
      ? group
      : {
          ...group,
          count: group.count + 1,
          mine: true,
          people: [...group.people, me].slice(0, PEOPLE_SHOWN),
        },
  );
}
