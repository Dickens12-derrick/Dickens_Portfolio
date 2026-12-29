const LOCAL_DEV_API_URL = 'http://localhost:8000';

export const REQUEST_TIMEOUT_MS = 60_000;
export const WAKE_UP_MESSAGE = 'Waking up AI assistant, please wait...';

const LOCAL_HOSTNAMES = new Set(['localhost', '127.0.0.1', '[::1]']);

function isLocalHostname(hostname) {
  return LOCAL_HOSTNAMES.has(hostname.toLowerCase());
}

function isRunningOnLocalHost() {
  if (typeof window === 'undefined') return false;
  return isLocalHostname(window.location.hostname);
}

function normalizeBaseUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== 'string') return '';
  const trimmed = rawUrl.trim();
  if (!trimmed) return '';

  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      return '';
    }
    return trimmed.replace(/\/+$/, '');
  } catch {
    return '';
  }
}

function resolveApiBaseUrl() {
  // Always use same-origin Vercel rewrites on non-localhost deployments
  // so mobile browsers never call *.onrender.com directly.
  if (!isRunningOnLocalHost()) {
    return '';
  }

  const configuredRaw = import.meta.env.VITE_AI_API_URL?.trim() || '';
  const normalizedConfigured = normalizeBaseUrl(configuredRaw);

  if (normalizedConfigured) {
    return normalizedConfigured;
  }

  if (configuredRaw) {
    console.warn(
      `[Portfolio AI] VITE_AI_API_URL ("${configuredRaw}") is invalid. Using ${LOCAL_DEV_API_URL}.`
    );
  }

  return LOCAL_DEV_API_URL;
}

export const API_BASE_URL = resolveApiBaseUrl();

export function buildAiApiUrl(path) {
  const normalizedBase = API_BASE_URL.replace(/\/+$/, '');
  const normalizedPath = String(path ?? '').replace(/^\/+/, '');
  return normalizedPath ? `${normalizedBase}/${normalizedPath}` : normalizedBase;
}

let backendAwake = false;
let prewarmPromise = null;

export function isAiBackendAwake() {
  return backendAwake;
}

export function markAiBackendAwake() {
  backendAwake = true;
}

export function prewarmAiBackend() {
  if (prewarmPromise) return prewarmPromise;

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);

  prewarmPromise = fetch(buildAiApiUrl('/health'), {
    method: 'GET',
    mode: API_BASE_URL ? 'cors' : 'same-origin',
    cache: 'no-store',
    signal: controller.signal
  })
    .then((response) => {
      if (response.ok) {
        backendAwake = true;
        return true;
      }
      return false;
    })
    .catch(() => false)
    .finally(() => {
      clearTimeout(timeoutId);
    });

  return prewarmPromise;
}
