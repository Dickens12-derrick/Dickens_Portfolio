import { useEffect, useRef, useState } from 'react';
import {
  API_BASE_URL,
  REQUEST_TIMEOUT_MS,
  WAKE_UP_MESSAGE,
  buildAiApiUrl,
  isAiBackendAwake,
  markAiBackendAwake
} from '../utils/aiApi';
import './PortfolioChatWidget.css';

const THREAD_STORAGE_KEY = 'portfolio_assistant_thread_id';

const STARTER_PROMPTS = [
  'What technologies does Derrick work with?',
  "Tell me about Derrick's projects.",
  'How can I contact Derrick?',
  'Help me plan a software project.'
];

const welcomeMessage = {
  id: 'welcome',
  role: 'assistant',
  text: "Hello! Welcome to Derrick's Portfolio Assistant. I'm happy to help you explore his background, skills and projects, or answer ICT and software development questions."
};

const MARKDOWN_TOKEN = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;
const SAFE_URL = /^(https?:\/\/|mailto:|tel:)/i;

function renderInlineMarkdown(text, keyPrefix) {
  const nodes = [];
  let lastIndex = 0;

  for (const match of text.matchAll(MARKDOWN_TOKEN)) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const token = match[0];
    const key = `${keyPrefix}-${match.index}`;

    if (token.startsWith('**')) {
      nodes.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith('*')) {
      nodes.push(<em key={key}>{token.slice(1, -1)}</em>);
    } else if (token.startsWith('`')) {
      nodes.push(<code key={key}>{token.slice(1, -1)}</code>);
    } else {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (link) {
        nodes.push(SAFE_URL.test(link[2].trim())
          ? (
              <a key={key} href={link[2].trim()} target="_blank" rel="noopener noreferrer">
                {link[1]}
              </a>
            )
          : link[1]);
      } else {
        nodes.push(token);
      }
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function renderMarkdown(text) {
  const lines = String(text ?? '').split('\n');
  const blocks = [];
  let paragraph = [];
  let list = null;

  const flushParagraph = () => {
    if (!paragraph.length) return;
    const items = paragraph;
    paragraph = [];
    blocks.push(
      <p key={`p-${blocks.length}`}>
        {items.map((line, index) => (
          <span key={`line-${index}`}>
            {index > 0 && <br />}
            {renderInlineMarkdown(line, `p-${blocks.length}-${index}`)}
          </span>
        ))}
      </p>
    );
  };

  const flushList = () => {
    if (!list) return;
    const { tag, items } = list;
    list = null;
    const children = items.map((item, index) => (
      <li key={`li-${index}`}>{renderInlineMarkdown(item, `l-${blocks.length}-${index}`)}</li>
    ));
    blocks.push(tag === 'ol'
      ? <ol key={`l-${blocks.length}`}>{children}</ol>
      : <ul key={`l-${blocks.length}`}>{children}</ul>);
  };

  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) {
      flushParagraph();
      flushList();
      continue;
    }
    if (line.startsWith('```')) {
      flushParagraph();
      flushList();
      continue;
    }
    const heading = line.match(/^#{1,6}\s+(.+)$/);
    if (heading) {
      flushParagraph();
      flushList();
      blocks.push(
        <p className="portfolio-chat__heading" key={`h-${blocks.length}`}>
          {renderInlineMarkdown(heading[1], `h-${blocks.length}`)}
        </p>
      );
      continue;
    }
    const bullet = line.match(/^[-*+]\s+(.+)$/);
    const numbered = line.match(/^\d+[.)]\s+(.+)$/);
    const listItem = bullet || numbered;
    if (listItem) {
      flushParagraph();
      const tag = bullet ? 'ul' : 'ol';
      if (!list || list.tag !== tag) {
        flushList();
        list = { tag, items: [] };
      }
      list.items.push(listItem[1]);
      continue;
    }
    flushList();
    paragraph.push(line);
  }

  flushParagraph();
  flushList();
  return blocks;
}

export default function PortfolioChatWidget() {
  const [isOpen, setIsOpen] = useState(false);
  const [messages, setMessages] = useState([welcomeMessage]);
  const [draft, setDraft] = useState('');
  const [isSending, setIsSending] = useState(false);
  const inputRef = useRef(null);
  const messagesRef = useRef(null);
  const toggleRef = useRef(null);

  const closeChat = () => {
    setIsOpen(false);
    toggleRef.current?.focus();
  };

  useEffect(() => {
    if (isOpen) inputRef.current?.focus();
  }, [isOpen]);

  useEffect(() => {
    if (messagesRef.current) {
      messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
    }
  }, [messages]);

  useEffect(() => {
    if (!isOpen) return undefined;
    const closeOnEscape = (event) => {
      if (event.key === 'Escape') closeChat();
    };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [isOpen]);

  const resetThread = () => {
    localStorage.removeItem(THREAD_STORAGE_KEY);
    setMessages([welcomeMessage]);
    setDraft('');
  };

  const sendMessage = async (message) => {
    const trimmedMessage = message.trim();
    if (!trimmedMessage || isSending) return;

    const responseId = `assistant-${Date.now()}`;
    const initialStatus = isAiBackendAwake() ? 'Thinking...' : WAKE_UP_MESSAGE;
    setMessages((current) => [
      ...current,
      { id: `user-${Date.now()}`, role: 'user', text: trimmedMessage },
      { id: responseId, role: 'assistant', text: initialStatus }
    ]);
    setDraft('');
    setIsOpen(true);
    setIsSending(true);

    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
    const wakeUpTimerId = isAiBackendAwake()
      ? setTimeout(() => {
          setMessages((current) => current.map((item) => (
            item.id === responseId && item.text === 'Thinking...'
              ? { ...item, text: WAKE_UP_MESSAGE }
              : item
          )));
        }, 4000)
      : null;

    try {
      if (!API_BASE_URL) {
        throw new Error('VITE_AI_API_URL is not configured for this deployment.');
      }

      const response = await fetch(buildAiApiUrl('/api/chat'), {
        method: 'POST',
        mode: 'cors',
        headers: { 'Content-Type': 'application/json' },
        signal: controller.signal,
        body: JSON.stringify({
          message: trimmedMessage,
          thread_id: localStorage.getItem(THREAD_STORAGE_KEY)
        })
      });
      markAiBackendAwake();
      const data = await response.json().catch(() => null);

      if (!data || typeof data !== 'object') {
        throw new Error('The assistant API returned an invalid response.');
      }
      if (!response.ok) {
        throw new Error(data.detail || 'The assistant API could not process your message.');
      }
      if (typeof data.reply !== 'string' || typeof data.thread_id !== 'string') {
        throw new Error('The assistant API response was missing a reply or conversation ID.');
      }

      localStorage.setItem(THREAD_STORAGE_KEY, data.thread_id);
      setMessages((current) => current.map((item) => (
        item.id === responseId
          ? {
              ...item,
              text: data.reply,
              badge: data.action_taken === 'inquiry_saved'
                ? 'Contact inquiry saved for Derrick'
                : undefined
            }
          : item
      )));
    } catch (error) {
      let friendlyMessage;
      if (error instanceof DOMException && error.name === 'AbortError') {
        friendlyMessage = 'The AI assistant took too long to wake up (timed out after 60 seconds). Please try again in a moment.';
      } else if (error instanceof TypeError) {
        friendlyMessage = 'Unable to connect to the AI assistant right now. The server may still be waking up or your network connection was interrupted. Please try again in a moment.';
      } else {
        const detail = error instanceof Error ? error.message : 'An unexpected error occurred.';
        friendlyMessage = `I couldn't reach the portfolio assistant: ${detail}`;
      }
      setMessages((current) => current.map((item) => (
        item.id === responseId
          ? { ...item, text: friendlyMessage }
          : item
      )));
    } finally {
      clearTimeout(timeoutId);
      if (wakeUpTimerId) clearTimeout(wakeUpTimerId);
      setIsSending(false);
      inputRef.current?.focus();
    }
  };

  const handleSubmit = (event) => {
    event.preventDefault();
    sendMessage(draft);
  };

  return (
    <div className="portfolio-chat">
      <section
        className="portfolio-chat__panel"
        id="portfolio-chat-panel"
        role="dialog"
        aria-modal="false"
        aria-labelledby="portfolio-chat-title"
        hidden={!isOpen}
      >
        <header className="portfolio-chat__header">
          <div>
            <h2 id="portfolio-chat-title">Derrick's Portfolio Assistant</h2>
            <p>Ask about his skills, studies, and projects</p>
          </div>
          <div className="portfolio-chat__actions">
            <button
              type="button"
              title="Start a new conversation"
              aria-label="Start a new conversation"
              disabled={isSending}
              onClick={resetThread}
            >
              ↻
            </button>
            <button
              type="button"
              title="Close chat"
              aria-label="Close chat"
              onClick={closeChat}
            >
              ×
            </button>
          </div>
        </header>

        <div className="portfolio-chat__messages" ref={messagesRef} aria-live="polite">
          {messages.map((message) => (
            <div
              className={`portfolio-chat__message portfolio-chat__message--${message.role}`}
              key={message.id}
            >
              {message.role === 'assistant'
                ? <div className="portfolio-chat__markdown">{renderMarkdown(message.text)}</div>
                : message.text}
              {message.badge && (
                <span className="portfolio-chat__badge">{message.badge}</span>
              )}
            </div>
          ))}
        </div>

        {messages.length === 1 && (
          <div className="portfolio-chat__prompts" aria-label="Suggested questions">
            {STARTER_PROMPTS.map((prompt) => (
              <button
                type="button"
                key={prompt}
                disabled={isSending}
                onClick={() => sendMessage(prompt)}
              >
                {prompt}
              </button>
            ))}
          </div>
        )}

        <form className="portfolio-chat__form" onSubmit={handleSubmit} aria-busy={isSending}>
          <input
            ref={inputRef}
            type="text"
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="Ask a question about Derrick..."
            aria-label="Your message"
            autoComplete="off"
            maxLength={2000}
            required
            disabled={isSending}
          />
          <button type="submit" disabled={isSending || !draft.trim()}>
            {isSending ? 'Sending...' : 'Send'}
          </button>
        </form>
      </section>

      <button
        ref={toggleRef}
        className="portfolio-chat__toggle"
        type="button"
        aria-expanded={isOpen}
        aria-controls="portfolio-chat-panel"
        aria-haspopup="dialog"
        aria-label={isOpen ? 'Close portfolio assistant' : "Open Derrick's portfolio assistant"}
        onClick={() => setIsOpen((open) => !open)}
      >
        <span aria-hidden="true">{isOpen ? '×' : '💬'}</span>
        {isOpen ? 'Close chat' : "Ask Derrick's AI"}
      </button>
    </div>
  );
}
