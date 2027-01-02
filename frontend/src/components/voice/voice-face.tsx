import { AgentAvatar } from "@/components/agents/agent-avatar";
import type { VoiceViewState } from "@/lib/voice/call-reducer";
import type { Agent } from "@/types/agents";

const BARS = 5;

/**
 * Who is on the other end, large, where a call has no words yet to look at.
 *
 * It leans towards the caller while they speak and a wave runs under it while
 * it answers, so whose turn it is reads without a label; the call bar still
 * says it in words, which is why this is hidden from a screen reader.
 */
export function VoiceFace({ agent, view }: { agent: Agent; view: VoiceViewState }) {
  const speaking = view === "agent";
  return (
    <div
      aria-hidden
      data-testid="voice-face"
      data-turn={speaking ? "agent" : view === "user" ? "caller" : undefined}
      className="voice-face mx-auto flex w-fit flex-col items-center gap-4 py-8"
    >
      <AgentAvatar
        agentId={agent.id}
        slug={agent.slug}
        hasAvatar={agent.has_avatar}
        colorSlot={agent.avatar_color}
        alive
        className="size-28"
      />
      <span className="voice-face-wave text-muted-foreground">
        {Array.from({ length: BARS }, (_, index) => (
          <i key={index} />
        ))}
      </span>
    </div>
  );
}
