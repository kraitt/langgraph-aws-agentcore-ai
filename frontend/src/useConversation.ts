import { useCallback, useEffect, useState } from "react";
import { getConversation } from "./api";
import type { Conversation } from "./conversation";
import { isWorking } from "./conversation";

export const COPILOT_POLL_MS = 1000;

/** A conversation, loaded once and then checked each second while the Copilot works
 * on it, and not while it's idle or waiting for the handler. */
export function useConversation(conversationId?: string) {
  const [loaded, setLoaded] = useState<Conversation>();
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    if (!conversationId) return;
    try {
      setLoaded(await getConversation(conversationId));
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [conversationId]);

  useEffect(() => {
    void load();
  }, [load]);

  // An answer from an earlier conversation's load never shows in this one.
  const conversation =
    loaded?.conversation_id === conversationId ? loaded : undefined;
  const working = isWorking(conversation) || failed;

  useEffect(() => {
    if (!working) return;
    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = () => {
      timer = setTimeout(() => {
        void load().then(() => {
          if (active) tick();
        });
      }, COPILOT_POLL_MS);
    };
    tick();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [working, load]);

  return { conversation, failed, load, show: setLoaded };
}
