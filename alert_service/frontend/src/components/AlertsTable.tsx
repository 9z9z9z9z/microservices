import type { Alert } from '../api/alerts';
import StatusBadge from './StatusBadge';

interface AlertsTableProps {
  alerts: Alert[];
  loading: boolean;
  acknowledgingId: string | null;
  deletingId: string | null;
  onAcknowledge: (alertId: string) => Promise<void>;
  onDelete: (alertId: string) => Promise<void>;
}

function displayId(id: string): string {
  return id.length > 18 ? `${id.slice(0, 8)}…${id.slice(-5)}` : id;
}

export default function AlertsTable({
  alerts,
  loading,
  acknowledgingId,
  deletingId,
  onAcknowledge,
  onDelete,
}: AlertsTableProps) {
  if (loading && alerts.length === 0) {
    return <div className="table-message"><span className="spinner" /> Загружаем оповещения…</div>;
  }

  if (alerts.length === 0) {
    return (
      <div className="empty-state">
        <span className="empty-state__icon" aria-hidden="true">✓</span>
        <h3>Оповещений не найдено</h3>
        <p>Попробуй изменить фильтр или создай новое оповещение.</p>
      </div>
    );
  }

  return (
    <div className="table-wrap">
      <table className="alerts-table">
        <thead>
          <tr>
            <th>Оповещение</th>
            <th>Оборудование</th>
            <th>Серьёзность</th>
            <th>Статус</th>
            <th className="actions-heading">Действия</th>
          </tr>
        </thead>
        <tbody>
          {alerts.map((alert) => {
            const isAcknowledging = acknowledgingId === alert.id;
            const isDeleting = deletingId === alert.id;
            const isAcknowledged = alert.status === 'acknowledged';

            return (
              <tr key={alert.id}>
                <td>
                  <div className="alert-description">{alert.description}</div>
                  <div className="alert-id" title={alert.id}>{displayId(alert.id)}</div>
                </td>
                <td><span className="equipment-code">{alert.alert_code}</span></td>
                <td><StatusBadge value={alert.severity} /></td>
                <td><StatusBadge value={alert.status} /></td>
                <td className="actions-cell">
                  <div className="actions-buttons">
                    <button
                      className={`button ${isAcknowledged ? 'button--done' : 'button--secondary'}`}
                      type="button"
                      disabled={isAcknowledged || isAcknowledging || isDeleting}
                      onClick={() => void onAcknowledge(alert.id)}
                      aria-label={`Подтвердить оповещение ${alert.description}`}
                    >
                      {isAcknowledging ? 'Подтверждение…' : isAcknowledged ? '✓ Готово' : 'Подтвердить'}
                    </button>
                    <button
                      className="button button--danger"
                      type="button"
                      disabled={isDeleting || isAcknowledging}
                      onClick={() => void onDelete(alert.id)}
                      aria-label={`Удалить оповещение ${alert.description}`}
                    >
                      {isDeleting ? 'Удаление…' : 'Удалить'}
                    </button>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
