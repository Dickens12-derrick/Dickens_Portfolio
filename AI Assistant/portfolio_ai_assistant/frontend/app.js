const THREAD_STORAGE_KEY = 'portfolio_assistant_thread_id';
const configuredApiUrl = import.meta.env?.VITE_AI_API_URL
  || document.querySelector('meta[name="assistant-api-url"]')?.content.trim();
const API_BASE_URL = (configuredApiUrl || window.location.origin).replace(/\/+$/, '');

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
const welcomeMessage = "Hi! I'm Derrick's portfolio assistant. Ask me about his studies, skills, projects, or how to get in touch.";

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

function addMessage(role, text, id = '') {
  const message = document.createElement('div');
  message.className = `message message-${role}`;
  if (id) message.dataset.messageId = id;
  message.textContent = text;
  chatMessages.append(message);
  chatMessages.scrollTop = chatMessages.scrollHeight;
  return message;
}

function setAssistantStatus(text) {
  assistantStatus.textContent = text;
}

async function checkAssistantHealth() {
  try {
    const response = await fetch(`${API_BASE_URL}/api/health`);
    if (!response.ok) throw new Error('Assistant health check failed.');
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
    pendingMessage.textContent = data.reply;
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
