import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  acknowledgeAlert,
  ApiError,
  createAlert,
  deleteAlert,
  getAlerts,
  type Alert,
  type AlertCreatePayload,
  type AlertStatus,
} from './api/alerts';
import AlertsTable from './components/AlertsTable';
import CreateAlertForm from './components/CreateAlertForm';

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 0) return error.message;
    if (error.status === 409) return `Конфликт: ${error.message}`;
    if (error.status === 422) return `Проверь введённые данные: ${error.message}`;
    if (error.status === 404) return `Не найдено: ${error.message}`;
    return error.message;
  }
  if (error instanceof Error) return error.message;
  return 'Произошла неизвестная ошибка.';
}

type StatusFilter = 'all' | AlertStatus;
type Theme = 'light' | 'dark';

const THEME_STORAGE_KEY = 'maintenance-monitor-theme';

function getInitialTheme(): Theme {
  try {
    return window.localStorage.getItem(THEME_STORAGE_KEY) === 'dark' ? 'dark' : 'light';
  } catch {
    // localStorage may be disabled by the browser; the page still works without it.
    return 'light';
  }
}

export default function App() {
  const [theme, setTheme] = useState<Theme>(getInitialTheme);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [acknowledgingId, setAcknowledgingId] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const loadAlerts = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getAlerts();
      setAlerts(data);
    } catch (loadError) {
      setError(errorMessage(loadError));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadAlerts();
  }, [loadAlerts]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;

    const themeColor = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]');
    if (themeColor) {
      themeColor.content = theme === 'dark' ? '#0b0811' : '#101827';
    }

    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Theme switching remains available even when browser storage is disabled.
    }
  }, [theme]);

  const filteredAlerts = useMemo(() => {
    const normalizedQuery = query.trim().toLocaleLowerCase();
    return alerts.filter((alert) => {
      const matchesStatus = statusFilter === 'all' || alert.status === statusFilter;
      const matchesQuery =
        normalizedQuery.length === 0 ||
        alert.alert_code.toLocaleLowerCase().includes(normalizedQuery) ||
        alert.description.toLocaleLowerCase().includes(normalizedQuery) ||
        alert.id.toLocaleLowerCase().includes(normalizedQuery);
      return matchesStatus && matchesQuery;
    });
  }, [alerts, query, statusFilter]);

  const openCount = alerts.filter((alert) => alert.status === 'open').length;
  const acknowledgedCount = alerts.filter((alert) => alert.status === 'acknowledged').length;
  const criticalCount = alerts.filter(
    (alert) => alert.severity === 'critical' && alert.status === 'open',
  ).length;

  async function handleCreate(payload: AlertCreatePayload): Promise<boolean> {
    setError(null);
    try {
      const created = await createAlert(payload);
      setAlerts((current) => [created, ...current]);
      return true;
    } catch (createError) {
      setError(errorMessage(createError));
      return false;
    }
  }

  async function handleAcknowledge(alertId: string): Promise<void> {
    setError(null);
    setAcknowledgingId(alertId);
    try {
      const updated = await acknowledgeAlert(alertId);
      setAlerts((current) => current.map((alert) => (alert.id === updated.id ? updated : alert)));
    } catch (acknowledgeError) {
      setError(errorMessage(acknowledgeError));
    } finally {
      setAcknowledgingId(null);
    }
  }

  async function handleDelete(alertId: string): Promise<void> {
    const alertToDelete = alerts.find((alert) => alert.id === alertId);
    if (!alertToDelete) return;

    const confirmed = window.confirm(
      `Удалить оповещение «${alertToDelete.description}» для ${alertToDelete.alert_code}? Это действие нельзя отменить.`,
    );
    if (!confirmed) return;

    setError(null);
    setDeletingId(alertId);
    try {
      await deleteAlert(alertId);
      setAlerts((current) => current.filter((alert) => alert.id !== alertId));
    } catch (deleteError) {
      setError(errorMessage(deleteError));
    } finally {
      setDeletingId(null);
    }
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#top" aria-label="Maintenance Monitor — на главную">
          <span className="brand-mark" aria-hidden="true">M</span>
          <span className="brand-copy">
            <strong>MAINTENANCE</strong>
            <span>MONITORING SYSTEM</span>
          </span>
        </a>

        <div className="sidebar-section-label">РАБОЧАЯ ОБЛАСТЬ</div>
        <a className="nav-item nav-item--active" href="#alerts">
          <span className="nav-icon" aria-hidden="true">▦</span>
          Оповещения
          <span className="nav-count">{alerts.length}</span>
        </a>
        <div className="sidebar-bottom">
          <span className="connection-dot" />
          <div>
            <strong>Панель мониторинга</strong>
            <span>Демонстрационный режим</span>
          </div>
        </div>

        <button
          className="theme-toggle"
          type="button"
          aria-pressed={theme === 'dark'}
          aria-label={theme === 'dark' ? 'Переключить на светлую тему' : 'Переключить на тёмную тему'}
          onClick={() => setTheme((current) => (current === 'dark' ? 'light' : 'dark'))}
        >
          <span className="theme-toggle__icon" aria-hidden="true">{theme === 'dark' ? '☼' : '☾'}</span>
          <span>{theme === 'dark' ? 'Светлая тема' : 'Тёмная тема'}</span>
          <span className={`theme-toggle__switch${theme === 'dark' ? ' theme-toggle__switch--on' : ''}`} aria-hidden="true">
            <span />
          </span>
        </button>
      </aside>

      <main className="main-content" id="top">
        <header className="topbar">
          <div className="breadcrumbs">Рабочая область <span>/</span> Оповещения</div>
          <div className="topbar-right">
            <span className="live-indicator"><span /> API-интерфейс</span>
            <span className="avatar" aria-label="Пользователь">DM</span>
          </div>
        </header>

        <div className="page-content">
          <section className="page-heading">
            <div>
              <p className="eyebrow">ЦЕНТР ОПЕРАТИВНОГО МОНИТОРИНГА</p>
              <h1>Оповещения об обслуживании</h1>
              <p className="page-subtitle">Следи за событиями оборудования и подтверждай обработанные тревоги.</p>
            </div>
            <button className="button button--secondary refresh-button" onClick={() => void loadAlerts()} disabled={loading}>
              <span aria-hidden="true">↻</span> {loading ? 'Обновление…' : 'Обновить'}
            </button>
          </section>

          {error && (
            <div className="error-banner" role="alert">
              <span className="error-banner__icon" aria-hidden="true">!</span>
              <div>
                <strong>Не удалось выполнить действие</strong>
                <p>{error}</p>
              </div>
              <button type="button" className="error-dismiss" onClick={() => setError(null)} aria-label="Закрыть сообщение">×</button>
            </div>
          )}

          <section className="metrics-grid" aria-label="Сводка оповещений">
            <article className="metric-card metric-card--total">
              <div className="metric-topline"><span>Всего оповещений</span><span className="metric-icon">▦</span></div>
              <div className="metric-value">{alerts.length}</div>
              <div className="metric-footnote">Все записи в системе</div>
            </article>
            <article className="metric-card metric-card--open">
              <div className="metric-topline"><span>Открытые</span><span className="metric-icon">◷</span></div>
              <div className="metric-value">{openCount}</div>
              <div className="metric-footnote">Ожидают подтверждения</div>
            </article>
            <article className="metric-card metric-card--critical">
              <div className="metric-topline"><span>Критические</span><span className="metric-icon">!</span></div>
              <div className="metric-value">{criticalCount}</div>
              <div className="metric-footnote">Открытые критические тревоги</div>
            </article>
            <article className="metric-card metric-card--done">
              <div className="metric-topline"><span>Подтверждённые</span><span className="metric-icon">✓</span></div>
              <div className="metric-value">{acknowledgedCount}</div>
              <div className="metric-footnote">Уже обработаны</div>
            </article>
          </section>

          <section className="workspace-grid">
            <section className="panel alerts-panel" id="alerts">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">ЖУРНАЛ СОБЫТИЙ</p>
                  <h2>Список оповещений <span className="heading-count">{filteredAlerts.length}</span></h2>
                </div>
                <span className="data-label"><span /> Данные API</span>
              </div>

              <div className="toolbar">
                <label className="search-box">
                  <span aria-hidden="true">⌕</span>
                  <input
                    type="search"
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    placeholder="Поиск по коду, описанию или ID"
                    aria-label="Поиск оповещений"
                  />
                </label>
                <label className="filter-select-label">
                  <span className="sr-only">Фильтр по статусу</span>
                  <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as StatusFilter)}>
                    <option value="all">Все статусы</option>
                    <option value="open">Открытые</option>
                    <option value="acknowledged">Подтверждённые</option>
                  </select>
                </label>
              </div>

              <AlertsTable
                alerts={filteredAlerts}
                loading={loading}
                acknowledgingId={acknowledgingId}
                deletingId={deletingId}
                onAcknowledge={handleAcknowledge}
                onDelete={handleDelete}
              />
              <div className="panel-footer">
                <span>Показано: <strong>{filteredAlerts.length}</strong> из <strong>{alerts.length}</strong></span>
                <span>Статусы синхронизируются с backend</span>
              </div>
            </section>

            <CreateAlertForm onCreate={handleCreate} />
          </section>

          <footer className="page-footer">
            <span>Maintenance Monitor <span className="footer-separator">·</span> Демонстрационный интерфейс</span>
            <span>Frontend подключается к FastAPI через <code>/api</code></span>
          </footer>
        </div>
      </main>
    </div>
  );
}
