import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import {
  askQuestion,
  deleteConversation,
  DEMO,
  getChatSettings,
  getConversation,
  listConversations,
  getAgentRun,
  isWorking,
  listOpenQuestions,
} from "./api";
import { Answer } from "./Answer";
import { Steps } from "./Steps";
import { primary } from "./ui";

export function Chat({
  paperId,
  openChunk,
  onOpen,
}: {
  paperId: string;
  openChunk: string | null;
  onOpen: (chunkId: string, page: number) => void;
}) {
  const client = useQueryClient();
  const [chosenId, setConversationId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const end = useRef<HTMLDivElement>(null);

  const settings = useQuery({ queryKey: ["chat-settings"], queryFn: getChatSettings });
  const conversations = useQuery({
    queryKey: ["conversations", paperId],
    queryFn: () => listConversations(paperId),
  });
  // Nobody can ask in the online demo, so it opens on a recorded answer.
  const conversationId = chosenId ?? (DEMO ? (conversations.data?.at(-1)?.id ?? null) : null);
  const history = useQuery({
    queryKey: ["conversation", conversationId],
    queryFn: () => getConversation(conversationId!),
    enabled: conversationId !== null,
  });
  const exchanges = conversationId ? (history.data ?? []) : [];

  // A question is answered in the background. After a reload, the page picks it up again.
  const open = useQuery({
    queryKey: ["open-questions", paperId],
    queryFn: () => listOpenQuestions(paperId),
    staleTime: Infinity,
  });
  const [sentId, setSentId] = useState<string | null>(null);
  const workId = sentId ?? open.data?.[0]?.id ?? null;
  const work = useQuery({
    queryKey: ["agent-run", workId],
    queryFn: () => getAgentRun(workId!),
    enabled: workId !== null,
    refetchInterval: ({ state }) => (state.data && !isWorking(state.data) ? false : 1000),
  });
  const ask = useMutation({
    mutationFn: (question: string) => askQuestion(paperId, question, conversationId),
    onSuccess: (sent) => {
      client.setQueryData(["agent-run", sent.id], sent);
      setSentId(sent.id);
    },
  });
  const current = work.data;
  const pending = ask.isPending || (!!current && isWorking(current));
  const answered = current?.status === "done" ? (current.result?.conversation_id ?? null) : null;
  useEffect(() => {
    if (!answered) return;
    void client.invalidateQueries({ queryKey: ["conversation", answered] });
    void client.invalidateQueries({ queryKey: ["conversations", paperId] });
    client.setQueryData(["open-questions", paperId], []);
    setConversationId(answered);
    setSentId(null);
    setDraft("");
  }, [answered, client, paperId]);

  const remove = useMutation({
    mutationFn: deleteConversation,
    onSuccess: () => {
      setConversationId(null);
      return client.invalidateQueries({ queryKey: ["conversations", paperId] });
    },
  });

  useEffect(() => {
    if (exchanges.length > 0 || pending) end.current?.scrollIntoView({ block: "nearest" });
  }, [exchanges.length, pending]);

  const failed = current?.status === "failed" ? new Error(current.error ?? "It failed.") : null;
  const error = ask.error ?? work.error ?? failed ?? remove.error ?? history.error ?? conversations.error;
  const send = () => {
    if (draft.trim().length >= 3 && settings.data?.ready && !pending)
    {
      setSentId(null);
      ask.mutate(draft.trim());
    }
  };

  return (
    <div className="flex h-full min-h-96 flex-col">
      {conversations.data && conversations.data.length > 0 && (
        <div className="flex gap-2 border-b border-line p-2 text-sm">
          <select
            aria-label="Conversation"
            value={conversationId ?? ""}
            disabled={pending}
            onChange={(event) => {
              ask.reset();
              setSentId(null);
              setConversationId(event.target.value || null);
            }}
            className="min-w-0 flex-1 rounded border border-line px-2 py-1"
          >
            {!DEMO && <option value="">New conversation</option>}
            {conversations.data.map((conversation) => (
              <option key={conversation.id} value={conversation.id}>
                {conversation.title}
              </option>
            ))}
          </select>
          {conversationId && !DEMO && (
            <button
              type="button"
              disabled={pending || remove.isPending}
              onClick={() => {
                if (window.confirm("Delete this conversation?")) remove.mutate(conversationId);
              }}
              className="text-bad hover:underline disabled:opacity-50"
            >
              Delete
            </button>
          )}
        </div>
      )}

      <div aria-live="polite" className="min-h-0 flex-1 space-y-5 overflow-auto p-3">
        {exchanges.length === 0 && !pending && !history.isFetching && (
          <p className="text-sm text-muted">
            Ask something about this paper. The research agent decides what to read, and each answer
            shows the quotes it rests on. The quotes are checked against the paper, but check that
            they support the answer.
          </p>
        )}
        {exchanges.map((exchange) => (
          <article key={exchange.id} className="space-y-2">
            <h3 className="rounded-md bg-inset px-3 py-2 text-sm font-medium">
              {exchange.question}
            </h3>
            <Answer exchange={exchange} openChunk={openChunk} onOpen={onOpen} />
          </article>
        ))}
        {pending && (
          <div className="space-y-2 text-sm">
            <p className="rounded-md bg-inset px-3 py-2 font-medium">
              {current?.goal ?? ask.variables}
            </p>
            <Steps steps={current?.steps ?? []} live />
          </div>
        )}
        {error && (
          <p role="alert" className="text-sm text-bad">
            {error.message}
          </p>
        )}
        <div ref={end} />
      </div>

      {DEMO ? (
        <p className="border-t border-line p-3 text-sm text-muted">
          These are recorded answers. Run Reprova on your computer to ask your own questions.
        </p>
      ) : (
        <form
          className="border-t border-line p-3"
          onSubmit={(event) => {
            event.preventDefault();
            send();
          }}
        >
          <textarea
            aria-label="Question"
            rows={2}
            maxLength={1000}
            value={draft}
            disabled={pending}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                send();
              }
            }}
            placeholder="Which learning rate was used?"
            className="w-full resize-none rounded-md border border-line px-3 py-2 text-sm"
          />
          <div className="mt-1 flex items-start justify-between gap-3">
            <p className="text-xs text-muted">
              {settings.isError && "The chat settings could not be loaded."}
              {settings.data &&
                (settings.data.ready
                  ? `Your question and matching passages are sent to ${settings.data.provider}.`
                  : "Add REPROVA_GROQ_API_KEY to the .env file and restart to ask questions.")}
            </p>
            <button
              type="submit"
              disabled={!settings.data?.ready || draft.trim().length < 3 || pending}
              className={`${primary} text-sm`}
            >
              Ask
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
