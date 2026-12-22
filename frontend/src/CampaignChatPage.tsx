import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import { Link, useParams } from "react-router-dom";

import { api, ApiError } from "./api";
import {
  LOG_EXPORT_LIMIT,
  buildLogText,
  errorMessage,
  logFileName,
  mergeMessages,
  summaryIsEmpty,
} from "./campaignChatFormat";
import {
  CombatCard,
  HpBar,
  MemorySection,
  RollCard,
} from "./CampaignChatWidgets";
import type {
  Campaign,
  CampaignMessage,
  CharacterOptions,
  CharacterSummary,
  MessageRequest,
} from "./types";

export function CampaignChatPage() {
  const { campaignId = "" } = useParams();
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [character, setCharacter] = useState<CharacterSummary | null>(null);
  const [options, setOptions] = useState<CharacterOptions | null>(null);
  const [messages, setMessages] = useState<CampaignMessage[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [content, setContent] = useState("");
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const [inspirationNotice, setInspirationNotice] = useState<string | null>(
    null,
  );
  const [savingLog, setSavingLog] = useState(false);
  const [lastAttempt, setLastAttempt] = useState<MessageRequest | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const mountedRef = useRef(true);
  const pollTokenRef = useRef(0);
  const loadTokenRef = useRef(0);
  const campaignIdRef = useRef(campaignId);
  const initialSummaryPollRef = useRef(false);

  const refreshSummary = useCallback(
    async (previous: string) => {
      const token = ++pollTokenRef.current;
      for (let attempt = 0; attempt < 8; attempt += 1) {
        await new Promise<void>((resolve) =>
          window.setTimeout(() => resolve(), 2500),
        );
        if (!mountedRef.current || pollTokenRef.current !== token) {
          return;
        }
        try {
          const fresh = await api.campaign(campaignId);
          if (!mountedRef.current || pollTokenRef.current !== token) {
            return;
          }
          setCampaign(fresh);
          if (JSON.stringify(fresh.summary) !== previous) {
            return;
          }
        } catch {
          return;
        }
      }
    },
    [campaignId],
  );

  const load = useCallback(async () => {
    if (!campaignId) {
      setLoading(false);
      setCampaign(null);
      return;
    }
    const token = ++loadTokenRef.current;
    pollTokenRef.current += 1;
    setLoading(true);
    setError(null);
    setMessages([]);
    setCampaign(null);
    setCharacter(null);
    setSending(false);
    setSendError(null);
    setInspirationNotice(null);
    setLastAttempt(null);
    try {
      const [nextCampaign, nextMessages, nextOptions, characters] =
        await Promise.all([
          api.campaign(campaignId),
          api.messages(campaignId),
          api.characterOptions(),
          api.characters(),
        ]);
      if (!mountedRef.current || loadTokenRef.current !== token) {
        return;
      }
      setCampaign(nextCampaign);
      setMessages(nextMessages);
      setOptions(nextOptions);
      setCharacter(
        characters.find((item) => item.id === nextCampaign.character_id) ??
          null,
      );
    } catch (loadError) {
      if (!mountedRef.current || loadTokenRef.current !== token) {
        return;
      }
      setError(errorMessage(loadError));
    } finally {
      if (mountedRef.current && loadTokenRef.current === token) {
        setLoading(false);
      }
    }
  }, [campaignId]);

  useEffect(() => {
    campaignIdRef.current = campaignId;
    mountedRef.current = true;
    void load();
    return () => {
      mountedRef.current = false;
    };
  }, [load, campaignId]);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length]);

  useEffect(() => {
    initialSummaryPollRef.current = false;
  }, [campaignId]);

  const hasOnlyIntro = messages.length === 1 && messages[0].role === "assistant";

  useEffect(() => {
    if (initialSummaryPollRef.current) {
      return;
    }
    if (!campaign || !hasOnlyIntro || !summaryIsEmpty(campaign.summary)) {
      return;
    }
    initialSummaryPollRef.current = true;
    void refreshSummary(JSON.stringify(campaign.summary));
  }, [campaign, hasOnlyIntro, refreshSummary]);

  const maxMessageLength = options?.limits.max_message_length;

  async function send(request: MessageRequest) {
    const requestCampaignId = campaignId;
    const isCurrent = () =>
      mountedRef.current && campaignIdRef.current === requestCampaignId;
    setSending(true);
    setSendError(null);
    setInspirationNotice(null);
    try {
      const exchange = await api.sendMessage(requestCampaignId, request);
      if (!isCurrent()) {
        return;
      }
      setMessages((previous) =>
        mergeMessages(previous, [
          exchange.user_message,
          exchange.assistant_message,
        ]),
      );
      const current = await api.campaign(requestCampaignId);
      if (!isCurrent()) {
        return;
      }
      setCampaign(current);
      setContent("");
      setLastAttempt(null);
      try {
        const fresh = await api.character(current.character_id);
        if (!isCurrent()) {
          return;
        }
        setCharacter(fresh);
        if (exchange.inspiration_awarded) {
          setInspirationNotice(
            fresh.inspiration
              ? "Мастер выдал вдохновение. Флаг уже выставлен на листе персонажа."
              : "Вдохновение было выдано за этот ход, но флаг сейчас не поднят.",
          );
        }
      } catch {
        if (isCurrent() && exchange.inspiration_awarded) {
          setInspirationNotice(
            "Мастер выдал вдохновение, но лист не удалось перечитать.",
          );
        }
      }
      if (exchange.memory_update_scheduled) {
        void refreshSummary(JSON.stringify(current.summary));
      }
    } catch (sendFailure) {
      if (!isCurrent()) {
        return;
      }
      const retryable =
        !(sendFailure instanceof ApiError) || sendFailure.status >= 500;
      setLastAttempt(retryable ? request : null);
      setSendError(errorMessage(sendFailure));
      if (
        sendFailure instanceof ApiError &&
        (sendFailure.status === 503 || sendFailure.status === 504)
      ) {
        try {
          setMessages(await api.messages(requestCampaignId));
        } catch {
          setSendError(
            "Сообщение сохранено, но историю не удалось перезагрузить.",
          );
        }
      }
    } finally {
      if (isCurrent()) {
        setSending(false);
      }
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = content.trim();
    if (!text || sending) {
      return;
    }
    if (lastAttempt && lastAttempt.content === text) {
      await send(lastAttempt);
      return;
    }
    await send({
      content: text,
      client_message_id: crypto.randomUUID(),
    });
  }

  function handleComposerKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  async function handleSaveLog() {
    if (!campaign || savingLog) {
      return;
    }
    setSavingLog(true);
    try {
      let logMessages = messages;
      let notice: string | null = null;
      try {
        logMessages = await api.messages(campaignId, LOG_EXPORT_LIMIT);
        if (logMessages.length >= LOG_EXPORT_LIMIT) {
          notice =
            `Внимание: в выгрузку вошли последние ${LOG_EXPORT_LIMIT} ` +
            "сообщений; более старые недоступны через API.";
        }
      } catch {
        logMessages = messages;
        notice =
          "Внимание: полную историю загрузить не удалось; в выгрузку вошли " +
          "только сообщения, уже открытые в кампании.";
      }
      const text = buildLogText(campaign, character, logMessages, notice);
      const blob = new Blob(["\ufeff", text], {
        type: "text/plain;charset=utf-8",
      });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = logFileName(campaign.name);
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } finally {
      setSavingLog(false);
    }
  }

  if (loading) {
    return <p className="muted">Открываем кампанию...</p>;
  }

  if (!campaign) {
    return (
      <div className="page">
        <p className="alert error">{error ?? "Кампания не найдена"}</p>
        <Link className="button ghost" to="/campaigns">
          Вернуться к кампаниям
        </Link>
      </div>
    );
  }

  return (
    <div className="page chat-page">
      <header className="page-header">
        <div>
          <p className="eyebrow">Кампания</p>
          <h2>{campaign.name}</h2>
          <p className="muted">
            {character
              ? `${character.name} · ${character.species} · ${character.character_class} · ${character.current_hp}/${character.max_hp} HP${character.temp_hp > 0 ? ` (+${character.temp_hp})` : ""}`
              : "Персонаж не найден"}
          </p>
          {character && <HpBar character={character} />}
        </div>
        <div className="button-row">
          <button
            className="button ghost"
            type="button"
            onClick={() => void handleSaveLog()}
            disabled={messages.length === 0 || savingLog}
            title="Скачать историю кампании в формате .txt"
          >
            {savingLog ? "Сохраняем..." : "Сохранить лог"}
          </button>
          <Link className="button ghost" to="/campaigns">
            К кампаниям
          </Link>
        </div>
      </header>

      {error && <p className="alert error">{error}</p>}
      {inspirationNotice && (
        <p className="alert inspiration-notice">{inspirationNotice}</p>
      )}

      <div className="chat-layout">
        <section className="card chat-card">
          <div className="messages" aria-live="polite">
            {messages.length === 0 && (
              <div className="empty chat-empty">
                <p>Мастер ждёт вашего действия.</p>
                <p className="muted small">
                  Опишите, что делает персонаж. Если нужна проверка, мастер
                  бросит d20 на сервере и применит модификатор.
                </p>
              </div>
            )}

            {messages.map((message) => (
              <article
                key={message.id}
                className={`message ${message.role}`}
              >
                <div className="message-role">
                  {message.role === "user" ? "Вы" : "Мастер"}
                </div>
                <p className="message-text">{message.content}</p>
                {message.roll && <RollCard roll={message.roll} />}
                {message.combat && <CombatCard combat={message.combat} />}
                {message.sources.length > 0 && (
                  <details className="sources">
                    <summary>
                      Источники SRD ({message.sources.length})
                    </summary>
                    <ul>
                      {message.sources.map((source) => (
                        <li key={source.id}>
                          <strong>{source.title}</strong>
                          <p className="muted small">
                            {source.section} · {source.source} ·{" "}
                            {source.license}
                          </p>
                          <p className="small">{source.excerpt}</p>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </article>
            ))}
            <div ref={endRef} />
          </div>

          <form className="composer" onSubmit={handleSubmit}>
            <textarea
              value={content}
              onChange={(event) => setContent(event.target.value)}
              onKeyDown={handleComposerKeyDown}
              maxLength={maxMessageLength}
              rows={3}
              aria-label="Действие персонажа"
              placeholder="Что делает ваш персонаж?"
              disabled={sending || maxMessageLength === undefined}
              required
            />

            <div className="composer-controls">
              <span className="muted small">
                Проверки, атаки, урон, отдых и спасброски от смерти считает
                сервер по намерению персонажа.
              </span>
              <button
                className="button primary"
                type="submit"
                disabled={sending || !content.trim()}
              >
                {sending ? "Мастер думает..." : "Отправить"}
              </button>
            </div>

            {sendError && (
              <div className="alert error send-error">
                <span>{sendError}</span>
                {lastAttempt && (
                  <button
                    className="button ghost"
                    type="button"
                    onClick={() => void send(lastAttempt)}
                    disabled={sending}
                  >
                    Повторить
                  </button>
                )}
              </div>
            )}
          </form>
        </section>

        <aside className="card memory-card">
          <h3>Память кампании</h3>
          <p className="muted small">
            Резюме обновляется после вступления и каждого ответа и не заменяет
            историю.
          </p>
          <MemorySection title="Факты" values={campaign.summary.facts} />
          <MemorySection title="Цели" values={campaign.summary.goals} />
          <MemorySection title="NPC" values={campaign.summary.npcs} />
          <MemorySection
            title="Локации"
            values={campaign.summary.locations}
          />
          <MemorySection
            title="Незавершённые события"
            values={campaign.summary.open_threads}
          />
          {campaign.premise && (
            <section className="memory-section">
              <h4>Пожелание к кампании</h4>
              <p className="small">{campaign.premise}</p>
            </section>
          )}
        </aside>
      </div>
    </div>
  );
}
