const TOKEN_STORAGE_KEY = 'tiss_validator_access_token';

export function getStoredToken(): string | null {
  return sessionStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) {
    sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    sessionStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export async function apiRequest<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});

  if (token && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (
    options.body &&
    !(options.body instanceof FormData) &&
    !headers.has('Content-Type')
  ) {
    headers.set('Content-Type', 'application/json');
  }

  const response = await fetch(path, {
    ...options,
    headers,
  });

  if (response.status === 401 && !path.includes('/api/auth/login')) {
    setStoredToken(null);
    window.dispatchEvent(new CustomEvent('tiss:unauthorized'));
  }

  if (!response.ok) {
    let detail = `Erro HTTP ${response.status}`;
    try {
      const errJson = await response.json();
      if (typeof errJson?.detail === 'string') {
        detail = errJson.detail;
      } else if (Array.isArray(errJson?.detail)) {
        detail = errJson.detail.map((e: { msg?: string }) => e.msg).join('; ');
      }
    } catch {
      // keep fallback status text
    }
    throw new ApiError(response.status, detail);
  }

  return response.json() as Promise<T>;
}

export async function apiDownloadBlob(
  path: string,
  fallbackFilename: string,
  options: RequestInit = {}
): Promise<void> {
  const token = getStoredToken();
  const headers = new Headers(options.headers || {});
  if (token) {
    headers.set('Authorization', `Bearer ${token}`);
  }
  if (options.body && !(options.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  const response = await fetch(path, { ...options, headers });
  if (!response.ok) {
    let detail = `Falha no download (HTTP ${response.status})`;
    try {
      const errJson = await response.json();
      if (typeof errJson?.detail === 'string') detail = errJson.detail;
    } catch {
      // ignore
    }
    throw new ApiError(response.status, detail);
  }

  const disposition = response.headers.get('Content-Disposition');
  let filename = fallbackFilename;
  if (disposition) {
    const match = disposition.match(/filename="?([^";]+)"?/i);
    if (match?.[1]) {
      filename = match[1];
    }
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
