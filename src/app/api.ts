import { API_BASE_URL } from './api-config';

const SESSION_STORAGE_KEY = 'vajra-ai:session-token';
const TOKEN_FRAGMENT_KEY = 'access_token';

export function usesRemoteApi(): boolean {
  return API_BASE_URL !== '__VAJRA_API_BASE_URL__' && Boolean(API_BASE_URL);
}

export function apiUrl(path: string): string {
  const baseUrl = usesRemoteApi() ? API_BASE_URL : '';
  return `${baseUrl.replace(/\/$/, '')}${path}`;
}

export function consumeOAuthToken(): void {
  const fragment = new URLSearchParams(window.location.hash.slice(1));
  const token = fragment.get(TOKEN_FRAGMENT_KEY);
  if (token) {
    window.sessionStorage.setItem(SESSION_STORAGE_KEY, token);
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
  }
}

export function clearSessionToken(): void {
  window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
}

export function hasSessionToken(): boolean {
  return Boolean(window.sessionStorage.getItem(SESSION_STORAGE_KEY));
}

export function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = window.sessionStorage.getItem(SESSION_STORAGE_KEY);
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  return fetch(apiUrl(path), { ...init, headers }).then((response) => {
    if (
      response.status === 401 &&
      path !== '/api/health' &&
      usesRemoteApi()
    ) {
      clearSessionToken();
      window.location.assign(apiUrl('/auth/login'));
    }
    return response;
  });
}
