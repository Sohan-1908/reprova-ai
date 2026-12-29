import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import {
  askQuestion,
  deleteConversation,
  getChatSettings,
  getConversation,
  listConversations,
  type Exchange,
} from "./api";

function Answer({
  exchange,
  openChunk,
  onOpen,
}: {
  exchange: Exchange;
  openChunk: string | null;
  onOpen: (chunkId: string, page: number) => void;
}) {
  const { statements, missing, removed } = exchange;
  return (
    <div className="space-y-3 text-sm">
      {exchange.search_query !== exchange.question && (
        <p className="text-xs text-slate-600">Understood as: {exchange.search_query}</p>
      )}
      {statements.map((statement, index) => (
        <div key={index}>
          <p className="whitespace-pre-line leading-relaxed">{statement.text}</p>
          <ul className="mt-1 space-y-1">
            {statement.citations.map((citation, position) => (
              <li key={position}>
                <button
                  type="button"
                  aria-pressed={citation.chunk_id === openChunk}
                  onClick={() => onOpen(citation.chunk_id, citation.page)}
                  className={`w-full break-words rounded border-l-4 px-2 py-1 text-left text-xs ${
                    citation.chunk_id === openChunk
                      ? "border-amber-500 bg-amber-50"
                      : "border-indigo-300 bg-slate-50 hover:bg-slate-100"
                  }`}
                >
                  <span className="block font-semibold text-indigo-700">
                    Page {citation.page}
                    {citation.section && ` · ${citation.section}`}
                  </span>
                  <span className="text-slate-700">“{citation.quote}”</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
      {(statements.length === 0 || missing) && (
        <div className="rounded-md border border-amber-300 bg-amber-50 p-2">
          <p className="font-medium">
            {statements.length === 0
              ? "No answer was found in the closest passages."
              : "Not covered by the passages found:"}
          </p>
          {missing && <p className="mt-1">{missing}</p>}
          {statements.length === 0 && (
            <p className="mt-1 text-xs text-slate-700">
              Only the {exchange.passages.length} best matches were read, so the paper may still
              cover it. Try the paper's own words.
            </p>
          )}
        </div>
      )}
      {removed > 0 && (
        <p className="text-xs text-slate-600">
          {removed === 1 ? "1 statement was" : `${removed} statements were`} left out because the
          quote could not be found in the paper.
        </p>
      )}
    </div>
  );
}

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
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const end = useRef<HTMLDivElement>(null);

  const settings = useQuery({ queryKey: ["chat-settings"], queryFn: getChatSettings });
  const conversations = useQuery({
    queryKey: ["conversations", paperId],
    queryFn: () => listConversations(paperId),
  });
  const history = useQuery({
    queryKey: ["conversation", conversationId],
    queryFn: () => getConversation(conversationId!),
    enabled: conversationId !== null,
  });
  const exchanges = conversationId ? (history.data ?? []) : [];

  const ask = useMutation({
    mutationFn: (question: string) => askQuestion(paperId, question, conversationId),
    onSuccess: (exchange) => {
      client.setQueryData<Exchange[]>(["conversation", exchange.conversation_id], (earlier) => [
        ...(earlier ?? []),
        exchange,
      ]);
      setConversationId(exchange.conversation_id);
      setDraft("");
      return client.invalidateQueries({ queryKey: ["conversations", paperId] });
    },
  });
  const remove = useMutation({
    mutationFn: deleteConversation,
    onSuccess: () => {
      setConversationId(null);
      return client.invalidateQueries({ queryKey: ["conversations", paperId] });
    },
  });

  useEffect(() => {
    if (exchanges.length > 0 || ask.isPending) end.current?.scrollIntoView({ block: "nearest" });
  }, [exchanges.length, ask.isPending]);

  const error = ask.error ?? remove.error ?? history.error ?? conversations.error;
  const send = () => {
    if (draft.trim().length >= 3 && settings.data?.ready && !ask.isPending)
      ask.mutate(draft.trim());
  };

  return (
    <div className="flex h-full min-h-96 flex-col">
      {conversations.data && conversations.data.length > 0 && (
        <div className="flex gap-2 border-b border-slate-200 p-2 text-sm">
          <select
            aria-label="Conversation"
            value={conversationId ?? ""}
            disabled={ask.isPending}
            onChange={(event) => {
              ask.reset();
              setConversationId(event.target.value || null);
            }}
            className="min-w-0 flex-1 rounded border border-slate-300 px-2 py-1"
          >
            <option value="">New conversation</option>
            {conversations.data.map((conversation) => (
              <option key={conversation.id} value={conversation.id}>
                {conversation.title}
              </option>
            ))}
          </select>
          {conversationId && (
            <button
              type="button"
              disabled={ask.isPending || remove.isPending}
              onClick={() => {
                if (window.confirm("Delete this conversation?")) remove.mutate(conversationId);
              }}
              className="text-red-700 hover:underline disabled:opacity-50"
            >
              Delete
            </button>
          )}
        </div>
      )}

      <div aria-live="polite" className="min-h-0 flex-1 space-y-5 overflow-auto p-3">
        {exchanges.length === 0 && !ask.isPending && !history.isFetching && (
          <p className="text-sm text-slate-600">
            Ask something about this paper. Each answer shows the quotes it rests on. The quotes
            are checked against the paper, but check that they support the answer.
          </p>
        )}
        {exchanges.map((exchange) => (
          <article key={exchange.id} className="space-y-2">
            <h3 className="rounded-md bg-slate-100 px-3 py-2 text-sm font-medium">
              {exchange.question}
            </h3>
            <Answer exchange={exchange} openChunk={openChunk} onOpen={onOpen} />
          </article>
        ))}
        {ask.isPending && (
          <div className="space-y-2 text-sm">
            <p className="rounded-md bg-slate-100 px-3 py-2 font-medium">{ask.variables}</p>
            <p className="text-slate-600">Reading the paper and checking quotes…</p>
          </div>
        )}
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error.message}
          </p>
        )}
        <div ref={end} />
      </div>

      <form
        className="border-t border-slate-200 p-3"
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
          disabled={ask.isPending}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              send();
            }
          }}
          placeholder="Which learning rate was used?"
          className="w-full resize-none rounded-md border border-slate-300 px-3 py-2 text-sm"
        />
        <div className="mt-1 flex items-start justify-between gap-3">
          <p className="text-xs text-slate-600">
            {settings.isError && "The chat settings could not be loaded."}
            {settings.data &&
              (settings.data.ready
                ? `Your question and matching passages are sent to ${settings.data.provider}.`
                : "Add REPROVA_GROQ_API_KEY to the .env file and restart to ask questions.")}
          </p>
          <button
            type="submit"
            disabled={!settings.data?.ready || draft.trim().length < 3 || ask.isPending}
            className="rounded-md bg-indigo-700 px-4 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            Ask
          </button>
        </div>
      </form>
    </div>
  );
}
