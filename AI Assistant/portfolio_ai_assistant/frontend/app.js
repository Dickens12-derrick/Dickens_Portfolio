const THREAD_STORAGE_KEY = 'portfolio_assistant_thread_id';
const configuredApiUrl = import.meta.env?.VITE_AI_API_URL
  || document.querySelector('meta[name="assistant-api-url"]')?.content.trim();
const API_BASE_URL = (configuredApiUrl || window.location.origin).replace(/\/+$/, '');
const startupHealthRequest = fetch(`${API_BASE_URL}/api/health`).catch(() => null);

const chatToggle = document.getElementById('chatToggle');
const chatPanel = document.getElementById('chatPanel');
const closeChatButton = document.getElementById('closeChatBtn');
const resetThreadButton = document.getElementById('resetThreadBtn');
const chatForm = document.getElementById('chatForm');
const chatInput = document.getElementById('chatInput');
const sendButton = document.getElementById('sendBtn');
const chatMessages = document.getElementById('chatMessages');
const starterPrompts = document.getElementById('starterPrompts');
const assistantStatus = document.getElementById('assistantStatus');
const welcomeMessage = "Hello! Welcome to Derrick's Portfolio Assistant. I'm happy to help you explore his background, skills and projects, or answer ICT and software development questions.";

function openChat() {
  chatPanel.hidden = false;
  chatToggle.setAttribute('aria-expanded', 'true');
  chatInput.focus();
}

function closeChat() {
  chatPanel.hidden = true;
  chatToggle.setAttribute('aria-expanded', 'false');
  chatToggle.focus();
}

const MARKDOWN_TOKEN = /(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;
const SAFE_URL = /^(https?:\/\/|mailto:|tel:)/i;

function appendInlineMarkdown(parent, text) {
  const value = String(text ?? '');
  let lastIndex = 0;

  for (const match of value.matchAll(MARKDOWN_TOKEN)) {
    if (match.index > lastIndex) {
      parent.append(document.createTextNode(value.slice(lastIndex, match.index)));
    }
    const token = match[0];
    let node = null;

    if (token.startsWith('**')) {
      node = document.createElement('strong');
      node.textContent = token.slice(2, -2);
    } else if (token.startsWith('*')) {
      node = document.createElement('em');
      node.textContent = token.slice(1, -1);
    } else if (token.startsWith('`')) {
      node = document.createElement('code');
      node.textContent = token.slice(1, -1);
    } else {
      const link = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (link) {
        if (SAFE_URL.test(link[2].trim())) {
          node = document.createElement('a');
          node.href = link[2].trim();
          node.target = '_blank';
          node.rel = 'noopener noreferrer';
          node.textContent = link[1];
        } else {
          node = document.createTextNode(link[1]);
        }
      }
    }

    parent.append(node || document.createTextNode(token));
    lastIndex = match.index + token.length;
  }

  if (lastIndex < value.length) {
    parent.append(document.createTextNode(value.slice(lastIndex)));
  }
}

function renderMarkdownInto(element, text) {
  element.replaceChildren();
  const lines = String(text ?? '').split('\n');
  let paragraph = [];
  let list = null;

  const flushParagraph = () => {
    if (!paragraph.length) return;
    const block = document.createElement('p');
    paragraph.forEach((line, index) => {
      if (index > 0) block.append(document.createElement('br'));
      appendInlineMarkdown(block, line);
    });
    element.append(block);
    paragraph = [];
  };

  const flushList = () => {
    if (!list) return;
    const block = document.createElement(list.tag);
    for (const item of list.items) {
      const li = document.createElement('li');
      appendInlineMarkdown(li, item);
      block.append(li);
    }
    element.append(block);
    list = null;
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
      const block = document.createElement('p');
      block.className = 'message-heading';
      appendInlineMarkdown(block, heading[1]);
      element.append(block);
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
}

function addMessage(role, text, id = '') {
  const message = document.createElement('div');
  message.className = `message message-${role}`;
  if (id) message.dataset.messageId = id;
  renderMarkdownInto(message, text);
  chatMessages.append(message);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  return message;
}

function setAssistantStatus(text) {
  assistantStatus.textContent = text;
}

async function checkAssistantHealth() {
  try {
    const response = await startupHealthRequest;
    if (!response?.ok) throw new Error('Assistant health check failed.');
    const data = await response.json();
    setAssistantStatus(
      data.configured
        ? 'Assistant ready · Portfolio information'
        : 'Assistant setup is incomplete'
    );
  } catch {
    setAssistantStatus('Assistant API unavailable');
  }
}

async function sendMessage(messageText) {
  const message = messageText.trim();
  if (!message || sendButton.disabled) return;

  openChat();
  starterPrompts.hidden = true;
  addMessage('user', message);
  const responseId = `assistant-${Date.now()}-${Math.random().toString(16).slice(2)}`;
  const pendingMessage = addMessage('assistant', 'Thinking…', responseId);
  chatInput.value = '';
  sendButton.disabled = true;
  sendButton.textContent = 'Sending…';

  try {
    const response = await fetch(`${API_BASE_URL}/api/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message,
        thread_id: localStorage.getItem(THREAD_STORAGE_KEY)
      })
    });
    const data = await response.json().catch(() => null);

    if (!response.ok) {
      const detail = typeof data?.detail === 'string' ? data.detail : 'The assistant could not process your message.';
      throw new Error(detail);
    }
    if (typeof data?.reply !== 'string' || typeof data?.thread_id !== 'string') {
      throw new Error('The assistant returned an invalid response.');
    }

    localStorage.setItem(THREAD_STORAGE_KEY, data.thread_id);
    renderMarkdownInto(pendingMessage, data.reply);
  } catch (error) {
    pendingMessage.textContent = `I couldn't reach the portfolio assistant: ${
      error instanceof Error ? error.message : 'An unexpected error occurred.'
    } Check that the API is available and the assistant API URL is configured.`;
  } finally {
    sendButton.disabled = false;
    sendButton.textContent = 'Send';
    chatInput.focus();
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }
}

document.querySelectorAll('[data-open-chat]').forEach((button) => {
  button.addEventListener('click', openChat);
});

chatToggle.addEventListener('click', () => {
  if (chatPanel.hidden) openChat();
  else closeChat();
});

closeChatButton.addEventListener('click', closeChat);

resetThreadButton.addEventListener('click', () => {
  if (sendButton.disabled) return;
  localStorage.removeItem(THREAD_STORAGE_KEY);
  chatMessages.replaceChildren();
  addMessage('assistant', welcomeMessage);
  starterPrompts.hidden = false;
  chatInput.focus();
});

chatForm.addEventListener('submit', (event) => {
  event.preventDefault();
  sendMessage(chatInput.value);
});

document.querySelectorAll('[data-prompt]').forEach((button) => {
  button.addEventListener('click', () => sendMessage(button.dataset.prompt || ''));
});

document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && !chatPanel.hidden) closeChat();
});

const themeToggle = document.getElementById('themeToggle');
const savedTheme = localStorage.getItem('theme');
if (savedTheme === 'light' || savedTheme === 'dark') {
  document.documentElement.dataset.theme = savedTheme;
}

function updateThemeButton() {
  const isDark = document.documentElement.dataset.theme !== 'light';
  themeToggle.textContent = isDark ? '☀' : '☾';
  themeToggle.setAttribute('aria-label', isDark ? 'Switch to light theme' : 'Switch to dark theme');
}

themeToggle.addEventListener('click', () => {
  const nextTheme = document.documentElement.dataset.theme === 'light' ? 'dark' : 'light';
  document.documentElement.dataset.theme = nextTheme;
  localStorage.setItem('theme', nextTheme);
  updateThemeButton();
});

document.getElementById('currentYear').textContent = new Date().getFullYear();
updateThemeButton();
checkAssistantHealth();
