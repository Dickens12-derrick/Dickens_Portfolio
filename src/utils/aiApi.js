const PRODUCTION_API_URL = 'https://dickens-portfolio.onrender.com';
const LOCAL_DEV_API_URL = 'http://127.0.0.1:8000';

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

function isLocalApiUrl(url) {
  try {
    return isLocalHostname(new URL(url).hostname);
  } catch {
    return false;
  }
}

function resolveApiBaseUrl() {
  const configuredRaw = import.meta.env.VITE_AI_API_URL?.trim() || '';
  const normalizedConfigured = normalizeBaseUrl(configuredRaw);
  const runningLocally = isRunningOnLocalHost();

  if (!runningLocally) {
    if (!configuredRaw) {
      console.warn(
        `[Portfolio AI] VITE_AI_API_URL is not set for this deployment. Falling back to ${PRODUCTION_API_URL}.`
      );
      return PRODUCTION_API_URL;
    }

    if (!normalizedConfigured) {
      console.warn(
        `[Portfolio AI] VITE_AI_API_URL ("${configuredRaw}") is invalid. Falling back to ${PRODUCTION_API_URL}.`
      );
      return PRODUCTION_API_URL;
    }

    if (isLocalApiUrl(normalizedConfigured)) {
      console.warn(
        `[Portfolio AI] Ignoring local VITE_AI_API_URL ("${normalizedConfigured}") on a non-localhost domain. Falling back to ${PRODUCTION_API_URL}.`
      );
      return PRODUCTION_API_URL;
    }

    return normalizedConfigured;
  }

  if (normalizedConfigured) {
    return normalizedConfigured;
  }

  if (configuredRaw) {
    console.warn(
      `[Portfolio AI] VITE_AI_API_URL ("${configuredRaw}") is invalid. Using default API URL.`
    );
  }

  return import.meta.env.DEV ? LOCAL_DEV_API_URL : PRODUCTION_API_URL;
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
    mode: 'cors',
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
