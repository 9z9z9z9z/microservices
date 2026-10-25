export type AlertSeverity = 'warning' | 'critical';
export type AlertStatus = 'open' | 'acknowledged';

export interface Alert {
  id: string;
  alert_code: string;
  description: string;
  severity: AlertSeverity;
  status: AlertStatus;
}

export interface AlertCreatePayload {
  alert_code: string;
  description: string;
  severity: AlertSeverity;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

const API_BASE = '/api';

async function readErrorMessage(response: Response): Promise<string> {
  const body: unknown = await response.json().catch(() => null);

  if (typeof body === 'object' && body !== null && 'detail' in body) {
    const detail = body.detail;

    if (typeof detail === 'string') {
      return detail;
    }

    if (Array.isArray(detail)) {
      const messages = detail.map((item: unknown) => {
        if (typeof item === 'object' && item !== null && 'msg' in item) {
          return String(item.msg);
        }
        return String(item);
      });
      return messages.join('; ');
    }
  }

  return `Ошибка HTTP ${response.status}`;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
    });
  } catch {
    throw new ApiError(
      'Не удалось связаться с API. Проверь, запущены ли контейнеры Docker Compose.',
      0,
    );
  }

  if (!response.ok) {
    throw new ApiError(await readErrorMessage(response), response.status);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export async function getAlerts(): Promise<Alert[]> {
  try {
    return await request<Alert[]>('/alerts');
  } catch (error) {
    // В текущем backend пустой список возвращает 404 с detail="Alerts not found".
    // Для интерфейса это трактуем как пустой список, а не как критическую ошибку.
    if (
      error instanceof ApiError &&
      error.status === 404 &&
      error.message === 'Alerts not found'
    ) {
      return [];
    }
    throw error;
  }
}

export function createAlert(payload: AlertCreatePayload): Promise<Alert> {
  return request<Alert>('/alerts', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function acknowledgeAlert(alertId: string): Promise<Alert> {
  return request<Alert>(`/alerts/${encodeURIComponent(alertId)}/acknowledge`, {
    method: 'POST',
  });
}

export function deleteAlert(alertId: string): Promise<void> {
  return request<void>(`/alerts/delete_alert/${encodeURIComponent(alertId)}`, {
    method: 'POST',
  });
}
