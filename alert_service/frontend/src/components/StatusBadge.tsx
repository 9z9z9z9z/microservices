import type { AlertSeverity, AlertStatus } from '../api/alerts';

type BadgeValue = AlertSeverity | AlertStatus;

interface StatusBadgeProps {
  value: BadgeValue;
}

const labels: Record<BadgeValue, string> = {
  warning: 'Предупреждение',
  critical: 'Критическая',
  open: 'Открыта',
  acknowledged: 'Подтверждена',
};

export default function StatusBadge({ value }: StatusBadgeProps) {
  return <span className={`badge badge--${value}`}>{labels[value]}</span>;
}
