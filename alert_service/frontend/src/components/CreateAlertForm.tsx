import { useState, type FormEvent } from 'react';
import type { AlertCreatePayload } from '../api/alerts';

interface CreateAlertFormProps {
  onCreate: (payload: AlertCreatePayload) => Promise<boolean>;
}

export default function CreateAlertForm({ onCreate }: CreateAlertFormProps) {
  const [alertCode, setAlertCode] = useState('');
  const [description, setDescription] = useState('');
  const [severity, setSeverity] = useState<AlertCreatePayload['severity']>('warning');
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);

    try {
      const created = await onCreate({
        alert_code: alertCode.trim(),
        description: description.trim(),
        severity,
      });

      if (created) {
        setAlertCode('');
        setDescription('');
        setSeverity('warning');
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="create-form" onSubmit={handleSubmit}>
      <div className="form-heading">
        <div>
          <p className="eyebrow">Новое событие</p>
          <h2>Создать оповещение</h2>
        </div>
        <span className="form-icon" aria-hidden="true">＋</span>
      </div>

      <label className="field">
        <span>Код оборудования</span>
        <input
          autoComplete="off"
          value={alertCode}
          onChange={(event) => setAlertCode(event.target.value)}
          placeholder="Например, press-07"
          minLength={1}
          maxLength={100}
          required
        />
      </label>

      <label className="field">
        <span>Описание</span>
        <input
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          placeholder="Например, TEMP_HIGH"
          minLength={2}
          maxLength={40}
          required
        />
        <span className="field-hint">От 2 до 40 символов</span>
      </label>

      <label className="field">
        <span>Уровень серьёзности</span>
        <select
          value={severity}
          onChange={(event) => setSeverity(event.target.value as AlertCreatePayload['severity'])}
        >
          <option value="warning">Предупреждение</option>
          <option value="critical">Критическая</option>
        </select>
      </label>

      <button className="button button--primary button--full" type="submit" disabled={submitting}>
        {submitting ? 'Создание…' : '＋ Создать оповещение'}
      </button>
      <p className="form-note">Новое оповещение будет создано со статусом «Открыта».</p>
    </form>
  );
}
